from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response
from openinference.semconv.trace import OpenInferenceSpanKindValues as Kind
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..agents.router import build_router
from ..connectors.base import RateLimiter
from ..db.models import ChatMessage, connect
from ..providers.llm import chat_model
from ..rag.store import default_store
from ..settings import settings
from ..tools.mcp_client import load_tools, mcp_client
from ..tracing import finish_turn, setup_tracing, span, trace_id, turn_span


class ChatIn(BaseModel):
    session_id: str = Field(max_length=64)
    message: str = Field(min_length=1, max_length=4000)


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = settings()
    async with AsyncExitStack() as stack:
        with span("startup", Kind.CHAIN):  # one trace for startup, MCP handshake included
            # One MCP session for the app's lifetime, shared by the tool route and the agent.
            mcp = await stack.enter_async_context(mcp_client(s))
            app.state.sessions = await connect(s.database_url)
            tools = await load_tools(mcp)
            app.state.router = build_router(chat_model(s), default_store(s), mcp, tools, s)
        app.state.limiter = RateLimiter(s.rate_limit_per_minute)
        yield


# No authentication here: add it before exposing this beyond your own machine.
# FastAPI traces each request natively (via the global tracer provider). Its per-step spans
# (dependencies, serialization) are turned off: they only add noise next to the LLM spans.
app = FastAPI(title="agentkit", lifespan=lifespan, telemetry={"operation_spans": False})
setup_tracing(settings().phoenix_endpoint)


@app.post("/chat")
async def chat(body: ChatIn, request: Request, response: Response):
    state = request.app.state
    if not state.limiter.allow():
        raise HTTPException(429, "rate limit exceeded")
    async with state.sessions() as db:
        query = (select(ChatMessage).where(ChatMessage.session_id == body.session_id)
                 .order_by(ChatMessage.id.desc()).limit(10))
        history = [(m.role, m.content) for m in reversed((await db.scalars(query)).all())]
        turn = 1 + await db.scalar(select(func.count()).select_from(ChatMessage).where(
            ChatMessage.session_id == body.session_id, ChatMessage.role == "user"))
    with turn_span(body.session_id, body.message, turn) as root:
        out = await state.router.ainvoke({"message": body.message, "history": history})
        finish_turn(root, out, turn)
    if tid := trace_id(root):
        response.headers["X-Trace-Id"] = tid
    async with state.sessions() as db:
        db.add_all([
            ChatMessage(session_id=body.session_id, role="user", content=body.message),
            ChatMessage(session_id=body.session_id, role="assistant", content=out["answer"],
                        route=out["route"]),
        ])
        await db.commit()
    return {"route": out["route"], "answer": out["answer"]}
