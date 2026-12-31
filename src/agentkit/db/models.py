from datetime import datetime

from sqlalchemy import Text, func
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(index=True)
    role: Mapped[str]
    content: Mapped[str] = mapped_column(Text)
    route: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class IngestCursor(Base):
    """One row per source file, so only changed files are processed again."""

    __tablename__ = "ingest_cursors"
    source: Mapped[str] = mapped_column(primary_key=True)
    content_hash: Mapped[str]


async def connect(url: str):
    engine = create_async_engine(url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)  # use Alembic once the schema changes
    return async_sessionmaker(engine, expire_on_commit=False)
