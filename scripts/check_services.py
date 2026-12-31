"""Check which services agentkit depends on are already running.

Run from the repo root:  uv run python scripts/check_services.py

It reads .env exactly like the app does, so it checks the URLs the app will use.
It also lists Docker containers that look like each service, so you can reuse them.
Exit code 1 if a required service is unreachable.
"""

import asyncio
import json
import re
import shutil
import socket
import subprocess
import sys
from urllib.parse import urlparse

import httpx

from agentkit.providers.hardware import pick_local_model
from agentkit.settings import settings

if sys.stdout.isatty():
    OK, BAD, INFO = "\033[32m✓\033[0m", "\033[31m✗\033[0m", "\033[33m•\033[0m"
else:
    OK, BAD, INFO = "✓", "✗", "•"

# Image patterns used to spot an existing container for each service.
IMAGES = {
    "ollama": r"(^|/)ollama/ollama(:|$)",
    "qdrant": r"(^|/)qdrant/qdrant(:|$)",
    "postgres": r"(^|/)postgres(:|$)",
    "temporal": r"(^|/)temporalio/",
    "phoenix": r"(^|/)arizephoenix/phoenix(:|$)",
}


def http_get(url: str) -> httpx.Response | None:
    try:
        return httpx.get(url, timeout=3)
    except httpx.HTTPError:
        return None


def port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=2):
            return True
    except OSError:
        return False


def check_ollama(s) -> tuple[bool, str]:
    r = http_get(f"{s.ollama_base_url}/api/tags")
    if r is None or r.status_code != 200:
        return False, f"not reachable at {s.ollama_base_url}"
    have = {m["name"] for m in r.json().get("models", [])}

    def present(name: str) -> bool:
        return name in have or (":" not in name and f"{name}:latest" in have)

    wanted = [s.embed_model]
    if s.llm_provider == "ollama":
        wanted.append(s.llm_model or pick_local_model())
    missing = [m for m in wanted if not present(m)]
    if missing:
        return False, f"up at {s.ollama_base_url}, missing models: {', '.join(missing)} (ollama pull <model>)"
    return True, f"up at {s.ollama_base_url}, models present: {', '.join(wanted)}"


def check_qdrant(s) -> tuple[bool, str]:
    r = http_get(f"{s.qdrant_url}/readyz")
    if r is None or r.status_code != 200:
        return False, f"not reachable at {s.qdrant_url}"
    r = http_get(f"{s.qdrant_url}/collections/{s.qdrant_collection}")
    if r is not None and r.status_code == 200:
        cfg = r.json()["result"]["config"]["params"]["vectors"]
        size = cfg.get("size") if isinstance(cfg, dict) else "?"
        note = f"collection '{s.qdrant_collection}' exists (vector size {size}; nomic-embed-text needs 768)"
    else:
        note = f"collection '{s.qdrant_collection}' not created yet (made on first ingest)"
    return True, f"up at {s.qdrant_url}, {note}"


async def check_postgres(s) -> tuple[bool, str]:
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    safe = re.sub(r"://([^:/@]+):[^@]*@", r"://\1:***@", s.database_url)
    engine = create_async_engine(s.database_url, connect_args={"timeout": 3})
    try:
        async with engine.connect() as conn:
            await conn.execute(text("select 1"))
        return True, f"connected to {safe}"
    except Exception as e:  # wrong host, password, or database
        return False, f"cannot connect to {safe}: {type(e).__name__}: {str(e).splitlines()[0][:120]}"
    finally:
        await engine.dispose()


async def check_temporal(s) -> tuple[bool, str]:
    from temporalio.client import Client

    try:
        client = await asyncio.wait_for(Client.connect(s.temporal_address), timeout=5)
    except Exception as e:
        return False, f"not reachable at {s.temporal_address}: {type(e).__name__}"
    try:
        await client.get_schedule_handle("ingest-docs-hourly").describe()
        note = "schedule 'ingest-docs-hourly' exists"
    except Exception:
        note = "schedule 'ingest-docs-hourly' not created yet (the worker creates it)"
    return True, f"up at {s.temporal_address}, {note}"


def check_phoenix(s) -> tuple[bool | None, str]:
    if not s.phoenix_endpoint:
        return None, "PHOENIX_ENDPOINT empty: tracing off (optional)"
    base = s.phoenix_endpoint.removesuffix("/v1/traces")
    r = http_get(f"{base}/healthz")
    if r is None or r.status_code != 200:
        return False, f"not reachable at {base} (optional: set PHOENIX_ENDPOINT= to turn tracing off)"
    return True, f"up at {base}"


def check_app_port(name: str, url: str) -> str:
    u = urlparse(url if "://" in url else f"http://{url}")
    host, port = u.hostname or "localhost", u.port or 80
    used = port_open(host, port)
    return f"{name}: port {port} {'IN USE' if used else 'free'}"


def docker_containers() -> list[dict] | None:
    if not shutil.which("docker"):
        return None
    try:
        out = subprocess.run(["docker", "ps", "--format", "{{json .}}"],
                             capture_output=True, text=True, timeout=10, check=True).stdout
    except (subprocess.SubprocessError, OSError):
        return None
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def describe_ports(ports: str) -> str:
    published = re.findall(r"([\d.:\[\]]+):(\d+)->(\d+)/tcp", ports)
    if not published:
        return "no host port published (reachable only from its Docker network)"
    seen = sorted({f"{'[::]' if h.strip('[]:') == '' else h}:{hp}->{cp}" for h, hp, cp in published})
    return "host " + ", ".join(seen)


async def main() -> int:
    s = settings()
    print(f"Checking services from .env (LLM_PROVIDER={s.llm_provider})\n")
    checks = {
        "ollama": check_ollama(s),
        "qdrant": check_qdrant(s),
        "postgres": await check_postgres(s),
        "temporal": await check_temporal(s),
        "phoenix": check_phoenix(s),
    }
    failed = False
    for name, (ok, msg) in checks.items():
        mark = INFO if ok is None else OK if ok else BAD
        failed |= ok is False and name != "phoenix"
        print(f"  {mark} {name:<9} {msg}")

    containers = docker_containers()
    print("\nExisting Docker containers you could reuse:")
    if containers is None:
        print("  (docker not available)")
    else:
        for name, pattern in IMAGES.items():
            hits = [c for c in containers if re.search(pattern, c["Image"])]
            for c in hits:
                print(f"  {name:<9} {c['Names']}  [{c['Image']}]  {describe_ports(c.get('Ports', ''))}")
            if not hits:
                native = name == "ollama" and shutil.which("ollama")
                print(f"  {name:<9} " + (f"none running (native install: {native})" if native else "none running"))

    print("\nPorts the agentkit processes need (on this host):")
    print(f"  {check_app_port('mcp server', s.mcp_url)}  (fixed in tools/mcp_server.py)")
    print(f"  {check_app_port('api', 'localhost:8000')}  (uvicorn --port to change)")

    print(f"\n{BAD + ' some required services are not ready' if failed else OK + ' all required services ready'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
