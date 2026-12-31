# Setup

Step-by-step setup for agentkit, including how to find and reuse services you already run in Docker or natively.

agentkit is three processes of its own plus five backing services:

| Process | Command | Port | Needs |
|---|---|---|---|
| MCP server | `python -m agentkit.tools.mcp_server` | 6000 (fixed) | nothing |
| Ingest worker | `python -m agentkit.workflows.ingest` | none | Temporal, Postgres, Qdrant, Ollama |
| API | `uvicorn agentkit.api.main:app` | 8000 | MCP server (at startup), Postgres, Qdrant, Ollama or a cloud LLM |

| Service | Default URL (`.env`) | Required? | Used for |
|---|---|---|---|
| Ollama | `http://localhost:11434` | Yes: embeddings always use it | `nomic-embed-text`, plus the chat model when `LLM_PROVIDER=ollama` |
| Qdrant | `http://localhost:6333` | Yes | vector index (collection `docs`) |
| PostgreSQL | `postgresql+asyncpg://app:app@localhost:5432/app` | Yes | chat history, ingest cursors |
| Temporal | `localhost:7233` | For ingestion only | hourly `docs/` indexing |
| Phoenix | `http://localhost:6006/v1/traces` | No | traces. Leave `PHOENIX_ENDPOINT` empty to turn off |

---

## 1. Prerequisites

- Docker with Compose v2 (`docker compose version`)
- [uv](https://docs.astral.sh/uv/) (it installs Python 3.12+ for you)
- `curl`
- Optional: the [Temporal CLI](https://docs.temporal.io/cli) (`temporal`) and the `ollama` CLI if Ollama runs natively

## 2. Install and run the tests

```bash
cd agentkit-scaffold
uv sync
cp .env.example .env
uv run pytest            # needs no services; all 7 tests should pass
```

## 3. Check what is already running

```bash
uv run python scripts/check_services.py
```

The script reads `.env` the same way the app does and reports, for each service:

- whether it answers at the configured URL (for Postgres it also checks the user, password and database),
- for Ollama, whether the models you need are pulled,
- for Qdrant and Temporal, whether the `docs` collection and the `ingest-docs-hourly` schedule already exist,
- which running Docker containers look like each service, and whether their ports are published to the host,
- whether ports 6000 and 8000, which the agentkit processes need, are free.

It exits with code 1 if a required service is not ready. Run it again after each change.

Sample output on a machine that already runs some services:

```
  ✗ ollama    up at http://localhost:11434, missing models: qwen3.5:2b (ollama pull <model>)
  ✓ qdrant    up at http://localhost:6333, collection 'docs' not created yet (made on first ingest)
  ✗ postgres  cannot connect to postgresql+asyncpg://app:***@localhost:5432/app: ConnectionRefusedError ...
  ✗ temporal  not reachable at localhost:7233: RuntimeError
  • phoenix   PHOENIX_ENDPOINT empty: tracing off (optional)

Existing Docker containers you could reuse:
  postgres  agent-software-factory-postgres-1  [postgres:17-alpine]  host 127.0.0.1:5433->5432
  postgres  relay-postgres-1  [postgres:17-alpine]  no host port published (reachable only from its Docker network)
  phoenix   agent-software-factory-phoenix-1  [arizephoenix/phoenix:version-23.0.0]  host 127.0.0.1:6006->6006
  ...
  api: port 8000 IN USE  (uvicorn --port to change)
```

### Manual checks

If you prefer to check by hand:

```bash
docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Ports}}'   # what runs in Docker, and on which host ports
ss -ltnp | grep -E ':(11434|6333|5432|7233|8233|6006|6000|8000)\b'  # what listens on the host (lsof -i on macOS)

curl -s localhost:11434/api/tags             # Ollama: lists pulled models
curl -s localhost:6333/readyz                # Qdrant: "all shards are ready"
curl -s localhost:6333/collections           # Qdrant: existing collections
docker exec <postgres-container> pg_isready  # Postgres
temporal operator cluster health --address localhost:7233   # Temporal (needs the CLI)
curl -s localhost:6006/healthz               # Phoenix: "OK"
```

A container that shows `5432/tcp` with no `->` has no published port. You can't reach it on `localhost`, only from its own Docker network (see [Option C](#option-c-agentkit-in-docker-reusing-existing-services)).

## 4. Choose how to run

| Option | When | agentkit runs | Backing services |
|---|---|---|---|
| **A. All in Docker** | Clean machine, nothing to reuse | in Compose | all from Compose |
| **B. Local (hybrid)** | You already run some services, or you want fast code changes | on the host with `uv run` | reuse what's running, start the rest from Compose |
| **C. agentkit in Docker, reuse existing** | You want containers but already run the services | in Compose | your existing ones |

---

## Option A: everything in Docker

```bash
docker compose up -d --build
docker compose exec ollama ollama pull qwen3.5:2b        # or qwen3.5:0.8b below 8 GB RAM
docker compose exec ollama ollama pull nomic-embed-text
docker compose exec temporal temporal schedule trigger --schedule-id ingest-docs-hourly
```

Compose publishes only these host ports: **8000** (API), **8233** (Temporal UI) and **6006** (Phoenix). If one of them is already taken (the checker reports 8000, `docker ps` shows the rest), `docker compose up` fails for that service. Either stop the other service, or reuse it with Option B or C. Postgres, Qdrant and Ollama stay on the internal Compose network, so they never clash with services you already run.

In this option `.env` URLs are overridden by `compose.yaml` to point at the Compose service names, so you only need to set the provider, model and keys there.

Then go to [step 6](#6-index-the-documents).

---

## Option B: run agentkit locally (hybrid)

### B1. Reuse the services that are already up

For each service the checker found, point `.env` at it. Details per service:

#### Ollama

Native install or container, the URL is the same if port 11434 is published:

```bash
ollama list                               # native
docker exec <ollama-container> ollama list   # container
```

Pull what's missing (use `docker exec <ollama-container> ollama pull ...` for a container):

```bash
ollama pull nomic-embed-text   # always required
ollama pull qwen3.5:2b         # when LLM_PROVIDER=ollama and LLM_MODEL is empty
```

With `LLM_MODEL` empty, the model is picked from the RAM of the machine running the API: `qwen3.5:2b` at 7.5 GB or more, else `qwen3.5:0.8b`. To use a model you already have, set `LLM_MODEL=<name>` exactly as `ollama list` shows it. The agent path needs a model that supports tool calling.

Some thinking models (for example `qwen3:4b`) ignore `LLM_REASONING=false` and put their reasoning into the answer, ending in `</think>`. With these, set `LLM_REASONING=true`: the reasoning then goes to a separate field and the answer comes out clean.

#### Qdrant

```bash
curl -s localhost:6333/collections
```

agentkit creates its collection on first ingest. If another project already uses a collection named `docs`, pick another name:

```dotenv
QDRANT_URL=http://localhost:6333
QDRANT_COLLECTION=agentkit_docs
```

The collection uses 768-dimension vectors (`nomic-embed-text`). An existing collection of another size causes errors on upsert.

#### PostgreSQL

agentkit creates its tables (`chat_messages`, `ingest_cursors`) at startup. Give it its own database in the existing server so these names can't clash:

```bash
# find the superuser of the container
docker inspect <postgres-container> --format '{{range .Config.Env}}{{println .}}{{end}}' | grep POSTGRES_USER

docker exec -it <postgres-container> psql -U <superuser> -d postgres \
  -c "CREATE ROLE app LOGIN PASSWORD 'app';" \
  -c "CREATE DATABASE agentkit OWNER app;"
```

Then use the host port the checker showed (for example `127.0.0.1:5433->5432` means 5433):

```dotenv
DATABASE_URL=postgresql+asyncpg://app:app@localhost:5433/agentkit
```

#### Temporal

The worker uses the `default` namespace, task queue `ingest` and schedule ID `ingest-docs-hourly`. With an existing server, check these are not in use by something else:

```dotenv
TEMPORAL_ADDRESS=localhost:7233
```

No server yet? You can run a dev server natively instead of in Docker: `temporal server start-dev` (UI on 8233).

#### Phoenix

```dotenv
PHOENIX_ENDPOINT=http://localhost:6006/v1/traces
```

Leave the value empty to turn tracing off. Each process reports to Phoenix itself:

| Process | Phoenix project | What it reports |
|---|---|---|
| API | **agentkit** | one trace per chat turn, plus one `startup` trace |
| MCP server | **agentkit** | its side of each tool call, inside the caller's turn trace |
| Ingest worker | **agentkit-ingest** | one trace per run: workflow, activity, then `index_file` and `embed` per changed file |

Turns are grouped by `session_id` in the **Sessions** tab. Restart all three processes after changing `PHOENIX_ENDPOINT`.

### B2. Start only the missing services from Compose

`compose.ports.yaml` publishes the backing services' ports on `127.0.0.1`, so processes on the host can reach them. Name only the services you don't already have:

```bash
# example: Ollama, Qdrant and Phoenix already run; Postgres and Temporal do not
docker compose -f compose.yaml -f compose.ports.yaml up -d postgres temporal
```

If the default host port is taken, pick another and update `.env` to match:

```bash
PG_HOST_PORT=5434 docker compose -f compose.yaml -f compose.ports.yaml up -d postgres
# then: DATABASE_URL=postgresql+asyncpg://app:app@localhost:5434/app
```

The variables are `PG_HOST_PORT`, `QDRANT_HOST_PORT`, `OLLAMA_HOST_PORT` and `TEMPORAL_HOST_PORT`. Starting the Compose `phoenix` needs host port 6006 free; skip it if you reuse another Phoenix.

Run `uv run python scripts/check_services.py` again until every required line is ✓.

### B3. Start the agentkit processes

Run each in its own terminal from the repo root, in this order. The API loads the MCP tools at startup, and the worker indexes the relative path `docs/`.

```bash
# 1. MCP server (port 6000)
uv run python -m agentkit.tools.mcp_server

# 2. Ingest worker: registers the hourly schedule, then waits for work
uv run python -m agentkit.workflows.ingest

# 3. API (use another port if the checker reported 8000 in use)
uv run uvicorn agentkit.api.main:app --port 8000 --reload
```

---

## Option C: agentkit in Docker, reusing existing services

`compose.external.yaml` runs only `api`, `mcp` and `worker` and points them at services outside Compose. Inside a container `localhost` means the container itself, so the defaults use `host.docker.internal`.

```bash
docker compose -f compose.yaml -f compose.external.yaml up -d --build --no-deps api mcp worker
```

Override any address with `EXT_*` variables in `.env` or the shell:

| Variable | Default |
|---|---|
| `EXT_OLLAMA_BASE_URL` | `http://host.docker.internal:11434` |
| `EXT_QDRANT_URL` | `http://host.docker.internal:6333` |
| `EXT_DATABASE_URL` | `postgresql+asyncpg://app:app@host.docker.internal:5432/app` |
| `EXT_TEMPORAL_ADDRESS` | `host.docker.internal:7233` |
| `EXT_PHOENIX_ENDPOINT` | `http://host.docker.internal:6006/v1/traces` |
| `API_HOST_PORT` | `8000` (host port for the API) |

**Two cases need care on Linux:**

1. **Service published only on `127.0.0.1`** (for example `127.0.0.1:5433->5432`). `host.docker.internal` reaches the Docker bridge address, not the host's loopback, so the container can't connect. A native Ollama that listens only on `127.0.0.1` has the same problem; set `OLLAMA_HOST=0.0.0.0` for it.
2. **Container with no published port** (for example `relay-postgres-1  5432/tcp`).

In both cases, join that container to the agentkit network and use its container name and its internal port:

```bash
docker network ls | grep _default                   # the agentkit network is <folder name>_default
docker network connect <folder>_default <existing-container>
```

```dotenv
EXT_DATABASE_URL=postgresql+asyncpg://app:app@<existing-container>:5432/agentkit
```

Start the containers with `up` first so the network exists. Joining a network changes nothing else about the existing container. To undo it, run `docker network disconnect`.

---

## 5. Pick the LLM provider

In `.env`:

```dotenv
LLM_PROVIDER=ollama        # ollama | gemini | anthropic | openai | deepseek | opencode
LLM_MODEL=                 # required for every cloud provider
ANTHROPIC_API_KEY=...      # the key for the provider you chose
```

Embeddings still run on Ollama with any provider, so `nomic-embed-text` must be pulled in all cases.

## 6. Index the documents

The schedule runs hourly. To index `docs/` now:

```bash
# Option A (Temporal in Compose)
docker compose exec temporal temporal schedule trigger --schedule-id ingest-docs-hourly

# Temporal CLI on the host
temporal schedule trigger --schedule-id ingest-docs-hourly --address localhost:7233

# No CLI: use the Python SDK
uv run python - <<'EOF'
import asyncio
from temporalio.client import Client
from agentkit.settings import settings

async def main():
    client = await Client.connect(settings().temporal_address)
    await client.get_schedule_handle("ingest-docs-hourly").trigger()

asyncio.run(main())
EOF
```

The worker must be running. Check the run in the Temporal UI at http://localhost:8233, then confirm the collection exists with `curl -s localhost:6333/collections`. Only new or changed files are re-indexed; files deleted from `docs/` stay in the index.

## 7. Try each path

```bash
chat() { curl -s localhost:8000/chat -H 'content-type: application/json' \
  -d "{\"session_id\":\"s1\",\"message\":\"$1\"}"; echo; }

chat 'Make this polite: I want my money now.'    # route: direct
chat 'What is the return window for earbuds?'    # route: rag
chat 'Where is order 4821?'                      # route: tool
chat 'My order 4821 is late. What can you do?'   # route: agent
```

Set `ROUTE_MODE=direct|rag|tool|agent` to force one path.

### Follow a conversation in Phoenix

Open http://localhost:6006, project **agentkit**:

- **Sessions** tab: one row per `session_id`, with its turns in order, first input, last output and token total.
- **Traces**: one per turn. The root span (`POST /chat`) holds the message, the answer, and `metadata` with `turn` and `route`. The route is also a tag.
  - `rag` and the agent's `search_docs` contain a `retrieve` span listing the passages, their source and score.
  - Tool calls show the client span and the MCP server's span in the same trace.
- Filter traces with `metadata['route'] == 'agent'` or `session_id == 'trace-demo'`.

Every `/chat` response carries an `X-Trace-Id` header, so a reported answer can be found again:

```bash
curl -si localhost:8000/chat -H 'content-type: application/json' \
  -d '{"session_id":"s1","message":"Where is order 4821?"}' | grep -i x-trace-id
```

To clear the traces, delete the project (Phoenix recreates it on the next span): `curl -X DELETE localhost:6006/v1/projects/agentkit`.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| API exits at startup with a connection error to port 6000 | The MCP server isn't running yet. Start it first. |
| `address already in use` on 8000, 6006 or 8233 | Another service holds the port. Reuse it (Option B or C), stop it, or change `--port` / `API_HOST_PORT`. |
| `rag` answers say the passages don't cover it | Nothing indexed yet. Run step 6 and check the worker logs. |
| `model "..." not found` from Ollama | Pull the model in the Ollama you actually point at (native and container installs keep separate model stores). |
| Postgres `InvalidPasswordError` or `database ... does not exist` | `DATABASE_URL` user, password or database name doesn't match the server. See [PostgreSQL](#postgresql). |
| Qdrant `Wrong input: Vector dimension error` | Collection created with another embedding model. Use a new `QDRANT_COLLECTION`. |
| Container can't reach a host service | See the two Linux cases under [Option C](#option-c-agentkit-in-docker-reusing-existing-services). |
| Answers start with long reasoning and contain `</think>` | The model ignores `LLM_REASONING=false`. Set `LLM_REASONING=true` and restart the API. |
| `ValueError: set LLM_MODEL for cloud providers` / `set ..._API_KEY` | Set the model and key for your `LLM_PROVIDER` in `.env`. |
