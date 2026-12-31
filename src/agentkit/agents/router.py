import re
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from ..tools.mcp_client import call_tool
from .react import build_agent

ORDER = re.compile(r"\b(?:where is|status of)\b.*?\border\s*#?(\d+)", re.I)


class State(TypedDict, total=False):
    message: str
    history: list[tuple[str, str]]  # (role, content), oldest first
    route: str
    answer: str


def pick_route(message: str, mode: str = "auto") -> str:
    """Rules first: cheap and testable. Swap in an LLM classifier when they stop coping."""
    if mode != "auto":
        return mode
    text = message.lower()
    if re.search(r"\b(late|refund|charged|fix|cancel)\b", text):
        return "agent"
    if ORDER.search(message):
        return "tool"
    if re.search(r"\b(return|warranty|policy|shipping)\b", text):
        return "rag"
    return "direct"


def build_router(model, store, mcp_target, mcp_tools, s):
    agent = build_agent(model, store, mcp_tools, s.max_iterations)

    async def direct(state: State):
        messages = [*state.get("history", []), ("user", state["message"])]
        return {"answer": (await model.ainvoke(messages)).text}

    async def rag(state: State):
        passages = "\n\n".join(f"[{src}] {t}" for src, t in store.search(state["message"]))
        prompt = (f"Answer only from these passages and cite the source. If they do not "
                  f"answer, say so.\n\n{passages}\n\nQuestion: {state['message']}")
        messages = [*state.get("history", []), ("user", prompt)]
        return {"answer": (await model.ainvoke(messages)).text}

    async def tool(state: State):
        match = ORDER.search(state["message"])
        if not match:
            return {"answer": "Which order number?"}
        return {"answer": await call_tool(mcp_target, "get_order_status", {"order_id": match[1]})}

    async def run_agent(state: State):
        messages = [*state.get("history", []), ("user", state["message"])]
        out = await agent.ainvoke({"messages": messages})
        return {"answer": out["messages"][-1].text}

    def classify(state: State):
        return {"route": pick_route(state["message"], s.route_mode)}

    graph = StateGraph(State)
    graph.add_node("classify", classify)
    for name, node in [("direct", direct), ("rag", rag), ("tool", tool), ("agent", run_agent)]:
        graph.add_node(name, node)
        graph.add_edge(name, END)
    graph.add_edge(START, "classify")
    def chosen(state: State):
        return state["route"]

    graph.add_conditional_edges("classify", chosen, ["direct", "rag", "tool", "agent"])
    return graph.compile()
