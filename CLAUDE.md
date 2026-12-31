# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A learning scaffold (not production ready) that answers `POST /chat` by one of four paths: direct LLM, RAG, MCP tool call, or a ReAct agent. Companion code for Part 2 of the series *LLM, RAG, Tool or Agent?* Keep code short and readable; it is meant to be read alongside the article.

## Commands

```bash
uv sync                                   # install (dev group included)
uv run pytest                             # all tests; needs no services
uv run pytest tests/test_smoke.py::test_api   # a single test
```

No linter or formatter is configured.

`uv run python scripts/check_services.py` reports which backing services (from `.env`) are reachable and which existing Docker containers could be reused. `SETUP.md` covers the three run modes: all in Compose, app on host with `compose.ports.yaml`, and app in Compose against existing services with `compose.external.yaml`.

Full stack (Docker Compose, local only; ports bound to 127.0.0.1):

```bash
cp .env.example .env
docker compose up -d --build
docker compose exec ollama ollama pull qwen3.5:2b          # or qwen3.5:0.8b under 8 GB RAM
docker compose exec ollama ollama pull nomic-embed-text    # embeddings always use Ollama
docker compose exec temporal temporal schedule trigger --schedule-id ingest-docs-hourly
```

Services: `api` (uvicorn `agentkit.api.main:app`, :8000), `mcp` (`python -m agentkit.tools.mcp_server`, :6000), `worker` (`python -m agentkit.workflows.ingest`), plus postgres, qdrant, temporal (UI :8233), phoenix (:6006), ollama. The README notes the Docker stack is not yet verified end to end.

## Architecture

**Request flow** (`api/main.py`): the FastAPI lifespan connects the DB, loads MCP tools from `MCP_URL`, builds the router graph, and creates an in-process rate limiter. `/chat` loads the last 10 messages for the `session_id`, invokes the router with `{"message", "history"}`, stores both turns in `chat_messages`, and returns `{"route", "answer"}`. History is a list of `(role, content)` tuples, oldest first.

**Router** (`agents/router.py`): a LangGraph `StateGraph` — `classify` node → one of `direct | rag | tool | agent` → END. `pick_route` is regex rules, checked in order: agent keywords (late/refund/charged/fix/cancel) beat the order-lookup regex (`tool`), which beats policy keywords (`rag`); otherwise `direct`. `ROUTE_MODE` forces a route. The `tool` path calls `get_order_status` directly without an LLM. To add a path, add a node here.

**Agent** (`agents/react.py`): `langchain.agents.create_agent` with a local `search_docs` tool plus every MCP tool. `MAX_ITERATIONS` caps model calls and tool calls separately via middleware (`test_agent_stops_at_seven` relies on this).

**MCP** (`tools/`): `mcp_server.py` is a FastMCP server with sample in-memory order data; new tools are `@mcp.tool` functions there. `mcp_client.py` wraps every server tool as a LangChain `StructuredTool`. Both client functions accept a URL, the FastMCP object itself (tests use this for in-process calls), or an open `Client`, which they reuse.

**Providers** (`providers/llm.py`): `PROVIDERS` registry populated by `@provider(name)`; OpenAI-compatible providers (openai, deepseek, opencode) share `_openai_compatible`. Provider SDKs are imported lazily inside factories. Empty `LLM_MODEL` is only allowed for Ollama, where `hardware.pick_local_model` chooses by RAM.

**RAG / ingestion**: `rag/store.py` defines a `VectorStore` protocol (`upsert`, `search` → `[(source, text)]`) with `QdrantStore`; upsert deletes a source's old points first and uses deterministic uuid5 IDs. `rag/chunking.py` picks a LlamaIndex splitter by file extension (`code` needs extra tree-sitter packages). `workflows/ingest.py` runs a Temporal worker + hourly schedule (`ingest-docs-hourly`) that indexes `docs/` via `FolderConnector` (`.md`/`.txt` only); `IngestCursor` stores a content hash per source so unchanged files are skipped. Imports in that module go through `workflow.unsafe.imports_passed_through()`.

**Config** (`settings.py`): a single pydantic-settings `Settings` read from env/`.env`, accessed via cached `settings()`. Tests construct `Settings(_env_file=None, ...)` to avoid picking up a local `.env`.

**Tracing** (`tracing.py`): each process calls `setup_tracing()`, which registers a global Phoenix tracer provider. FastAPI (native telemetry, `operation_spans` off), FastMCP and Temporal's `TracingInterceptor` all use the global provider, so don't add `FastAPIInstrumentor`; it would duplicate the request spans. In `/chat`, `turn_span()` annotates FastAPI's request span as the turn root (OpenInference CHAIN with input, output, `session.id`, metadata `turn`/`route`) and wraps the router in `using_attributes(session_id=...)`, so LangChain spans inherit the session. The API shares one open FastMCP `Client` (reentrant) from the lifespan. Opening a new one per call adds a handshake span. FastMCP sends `traceparent` in `_meta`, so MCP server spans join the turn's trace. `QdrantStore.search` emits a RETRIEVER span with the documents and scores. The worker reports to the separate `agentkit-ingest` project. The helpers use OpenTelemetry's no-op tracer when tracing is off.

**DB** (`db/models.py`): SQLAlchemy async; tables are created at startup with `create_all` (no migrations).

## Testing conventions

`tests/conftest.py` blanks `PHOENIX_ENDPOINT` so tests never export to a real Phoenix. `test_one_trace_per_turn_grouped_by_session` installs an in-memory span exporter as the global provider and checks the trace structure. All tests live in `tests/test_smoke.py` and run fully offline: a `FakeModel` chat model (`loop=True` makes it emit tool calls forever), `QdrantClient(":memory:")` with `DeterministicFakeEmbedding`, SQLite via `aiosqlite`, and the in-process `mcp` object. `test_api` monkeypatches `settings`, `mcp_client`, `load_tools`, `chat_model`, and `default_store` on `agentkit.api.main` — keep those as module-level names imported into `main.py` so the patching keeps working.

## Known limits (by design, from README)

No auth; rate limiter is per process; files deleted from `docs/` stay indexed; images unpinned. Add an approval step before adding any MCP tool that changes data (the agent system prompt also forbids changing orders without approval).
