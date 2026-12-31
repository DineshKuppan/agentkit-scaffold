# agentkit-scaffold
 
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
 
A reference Python scaffold that answers a chat request by one of four paths: direct LLM call, RAG, MCP tool call, or a ReAct agent. It is the companion code for Part 2 of the series *LLM, RAG, Tool or Agent?*
 
> **Status:** learning scaffold, not production ready. The tests pass with fake models and in-memory stores. The Docker stack has not yet been verified end to end.
 
## How a request flows
 
```mermaid
flowchart LR
    U[POST /chat] --> R{Router}
    R -->|direct| L[LLM]
    R -->|rag| Q[(Qdrant)] --> L
    R -->|tool| M[MCP server]
    R -->|agent| A[ReAct agent]
    A <--> L
    A <--> M
    A <--> Q
```
 
Chat history is stored in PostgreSQL. A Temporal schedule indexes `docs/` into Qdrant every hour, and Arize Phoenix collects traces.
 
## Stack
 
Python, uv, FastAPI, FastMCP, LangChain, LangGraph, LlamaIndex, Qdrant, PostgreSQL (SQLAlchemy), Temporal, Arize Phoenix, Ollama.
 
## Quick start
 
You need Docker with Compose. For step-by-step setup, running locally with `uv`, and reusing Ollama, Qdrant, PostgreSQL, Temporal or Phoenix you already run, see [SETUP.md](SETUP.md).
 
```bash
git clone https://github.com/DineshKuppan/agentkit-scaffold.git
cd agentkit-scaffold
cp .env.example .env
docker compose up -d --build
 
# pull the local models
docker compose exec ollama ollama pull qwen3.5:2b        # or qwen3.5:0.8b below 8 GB RAM
docker compose exec ollama ollama pull nomic-embed-text
 
# index docs/ now instead of waiting for the hourly run
docker compose exec temporal temporal schedule trigger --schedule-id ingest-docs-hourly
```
 
## Try each path
 
```bash
curl -s localhost:8000/chat -H 'content-type: application/json' \
     -d '{"session_id":"s1","message":"Where is order 4821?"}'
```
 
| Path | Sample message |
|---|---|
| Direct | `Make this polite: I want my money now.` |
| RAG | `What is the return window for earbuds?` or `How long does standard shipping take?` |
| Tool | `Where is order 4821?` |
| Agent | `My order 4821 is late. What can you do?` |
 
The response has two fields, `route` and `answer`. The order data and the documents in `docs/` (returns, shipping) are built-in samples.
 
The router picks a path with keyword rules in `agents/router.py`, checked in this order:
 
| Rule | Path |
|---|---|
| `late`, `refund`, `charged`, `fix`, `cancel` | Agent |
| `where is` or `status of` followed by `order <number>` | Tool |
| `return`, `warranty`, `policy`, `shipping` | RAG |
| anything else | Direct |
 
A question that matches no keyword goes to the direct path, even when a document covers it, so the model answers without the documents. `ROUTE_MODE` forces one path.
 
## Configuration
 
Set these in `.env`, then run `docker compose up -d` again. See `.env.example` for the full list.
 
| Variable | Default | Purpose |
|---|---|---|
| `LLM_PROVIDER` | `ollama` | `ollama`, `gemini`, `anthropic`, `openai`, `deepseek`, `opencode` |
| `LLM_MODEL` | empty | Required for cloud providers. With Ollama, empty picks by RAM |
| `LLM_REASONING` | `false` | Turns on thinking for Ollama models that support it |
| `ROUTE_MODE` | `auto` | Force `direct`, `rag`, `tool` or `agent` |
| `MAX_ITERATIONS` | `7` | Cap on model calls and on tool calls, counted separately |
| `CHUNKER` | `auto` | `auto`, `sentence`, `markdown`, `code` |
| `RATE_LIMIT_PER_MINUTE` | `30` | API limit, held in memory per process |
 
Cloud providers also need their key, such as `ANTHROPIC_API_KEY` or `GEMINI_API_KEY`. Embeddings still run on Ollama, so keep `nomic-embed-text` pulled.
 
The `code` chunker needs extra packages: `uv add tree-sitter tree-sitter-language-pack`.
 
## Project layout
 
```
src/agentkit/
  settings.py     configuration from env
  providers/      LLM providers, hardware-based model pick
  rag/            chunking, vector store
  tools/          MCP server and client
  agents/         router, ReAct agent
  db/             SQLAlchemy models
  connectors/     data sources, rate limiter
  workflows/      Temporal ingestion
  api/            FastAPI app
  tracing.py      Phoenix setup
tests/            smoke tests
docs/             sample documents to index
```
 
## Extending
 
- **New LLM provider:** register a function in `providers/llm.py`.
- **New tool:** add an `@mcp.tool` function in `tools/mcp_server.py`. The agent picks it up after a restart.
- **New data source:** write a class with a `documents()` method and use it in `ingest_folder`.
- **New document topic:** add a file to `docs/`, then add its keyword to the RAG rule in `agents/router.py`.
- **New path:** add a node in `agents/router.py`.
 
## Development
 
```bash
uv sync
uv run pytest      # no services needed
```
 
Traces: http://localhost:6006 (one trace per chat turn, grouped by `session_id` in the Sessions tab; see [SETUP.md](SETUP.md)). Workflows: http://localhost:8233.
 
## Known limits
 
- No authentication. Anyone who can reach the API can use any session ID.
- No database migrations; tables are created at startup.
- Files deleted from `docs/` stay in the index.
- Container images are not pinned to versions.
- Add an approval step before adding any tool that changes data.
 
## License
 
Released under the [MIT License](LICENSE). Copyright (c) 2026 Dinesh.
 
You may use, copy, modify, merge, publish, distribute, sublicense and sell copies of the software, provided the copyright notice and permission notice are included in all copies or substantial portions of it. The software is provided "as is", without warranty of any kind.
 
Source: https://github.com/DineshKuppan/agentkit-scaffold
