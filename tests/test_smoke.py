import asyncio

from fastapi.testclient import TestClient
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from qdrant_client import QdrantClient

from agentkit.agents.react import build_agent
from agentkit.agents.router import build_router, pick_route
from agentkit.connectors.base import FolderConnector, RateLimiter
from agentkit.db.models import connect
from agentkit.providers.hardware import pick_local_model
from agentkit.providers.llm import chat_model
from agentkit.rag.chunking import chunk
from agentkit.rag.store import QdrantStore
from agentkit.settings import Settings
from agentkit.tools.mcp_client import load_tools
from agentkit.tools.mcp_server import mcp
from agentkit.workflows.ingest import ingest


class FakeModel(BaseChatModel):
    loop: bool = False
    calls: int = 0
    seen: int = 0

    @property
    def _llm_type(self):
        return "fake"

    def bind_tools(self, tools, **kw):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        self.calls += 1
        self.seen = len(messages)
        msg = AIMessage(content="ok")
        if self.loop:
            call = {"name": "get_order_status", "args": {"order_id": "4821"}, "id": f"c{self.calls}"}
            msg = AIMessage(content="", tool_calls=[call])
        return ChatResult(generations=[ChatGeneration(message=msg)])


def store():
    return QdrantStore(QdrantClient(":memory:"), DeterministicFakeEmbedding(size=32), "t")


def test_routes():
    assert pick_route("Make this polite") == "direct"
    assert pick_route("What is the return window?") == "rag"
    assert pick_route("Where is order 4821?") == "tool"
    assert pick_route("My order is late, fix it") == "agent"


def test_config():
    assert pick_local_model(4) == "qwen3.5:0.8b"
    assert pick_local_model(16) == "qwen3.5:2b"
    for name, extra in [("ollama", {}), ("openai", {"openai_api_key": "x"}),
                        ("deepseek", {"deepseek_api_key": "x"}), ("opencode", {"opencode_api_key": "x"}),
                        ("anthropic", {"anthropic_api_key": "x"}), ("gemini", {"gemini_api_key": "x"})]:
        chat_model(Settings(_env_file=None, llm_provider=name, llm_model="m", **extra))


def test_all_four_paths():
    async def go():
        s = Settings(_env_file=None)
        docs = store()
        docs.upsert("returns.md", chunk("# Returns\nEarbuds: 7 days.", "returns.md"))
        router = build_router(FakeModel(), docs, mcp, await load_tools(mcp), s)
        for message in ["hello", "return policy?", "where is order 4821", "it is late, fix it"]:
            out = await router.ainvoke({"message": message})
            assert out["answer"], message
    asyncio.run(go())


def test_agent_stops_at_seven():
    async def go():
        model = FakeModel(loop=True)
        agent = build_agent(model, store(), await load_tools(mcp), 7)
        await agent.ainvoke({"messages": [("user", "loop forever")]})
        assert model.calls == 7
    asyncio.run(go())


def test_incremental_ingest(tmp_path):
    async def go():
        (tmp_path / "a.md").write_text("# A\nfirst")
        sessions = await connect("sqlite+aiosqlite:///:memory:")
        docs = store()
        source = FolderConnector(str(tmp_path))
        assert await ingest(source, docs, sessions) == 1
        assert await ingest(source, docs, sessions) == 0
        (tmp_path / "a.md").write_text("# A\nsecond")
        assert await ingest(source, docs, sessions) == 1
    asyncio.run(go())


def test_rate_limit():
    limiter = RateLimiter(2)
    assert [limiter.allow() for _ in range(3)] == [True, True, False]


def test_api(monkeypatch):
    import agentkit.api.main as main

    s = Settings(_env_file=None, database_url="sqlite+aiosqlite:///:memory:")
    real_load = main.load_tools

    async def tools(_):
        return await real_load(mcp)

    monkeypatch.setattr(main, "settings", lambda: s)
    monkeypatch.setattr(main, "load_tools", tools)
    model = FakeModel()
    monkeypatch.setattr(main, "chat_model", lambda _: model)
    monkeypatch.setattr(main, "default_store", lambda _: store())
    with TestClient(main.app) as client:
        reply = client.post("/chat", json={"session_id": "s1", "message": "hello"})
        assert reply.json() == {"route": "direct", "answer": "ok"}
        client.post("/chat", json={"session_id": "s1", "message": "again"})
        assert model.seen == 3  # previous question, previous answer, new question
