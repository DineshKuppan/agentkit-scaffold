import asyncio
import hashlib
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Protocol


class Connector(Protocol):
    def documents(self) -> Iterable[tuple[str, str]]:
        """Yield (source_id, text)."""


class FolderConnector:
    def __init__(self, root: str):
        self.root = Path(root)

    def documents(self):
        for path in sorted(self.root.rglob("*")):
            if path.suffix in {".md", ".txt"} and path.is_file():
                yield str(path.relative_to(self.root)), path.read_text(encoding="utf-8")


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class RateLimiter:
    """Token bucket for one process. Use Redis when you run several replicas."""

    def __init__(self, per_minute: int):
        self.capacity = self.tokens = float(per_minute)
        self.rate = per_minute / 60
        self.updated = time.monotonic()

    def allow(self) -> bool:
        now = time.monotonic()
        self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.rate)
        self.updated = now
        if self.tokens < 1:
            return False
        self.tokens -= 1
        return True

    async def wait(self) -> None:
        while not self.allow():
            await asyncio.sleep(1 / self.rate)
