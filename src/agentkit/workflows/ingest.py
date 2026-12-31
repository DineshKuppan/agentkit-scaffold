import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from temporalio import activity, workflow
from temporalio.client import (Client, Schedule, ScheduleActionStartWorkflow,
                               ScheduleAlreadyRunningError, ScheduleSpec)
from temporalio.common import RetryPolicy
from temporalio.contrib.opentelemetry import TracingInterceptor
from temporalio.worker import Worker

with workflow.unsafe.imports_passed_through():
    from openinference.semconv.trace import OpenInferenceSpanKindValues as Kind

    from ..connectors.base import FolderConnector, digest
    from ..db.models import IngestCursor, connect
    from ..rag.chunking import chunk
    from ..rag.store import default_store
    from ..settings import settings
    from ..tracing import setup_tracing, span

QUEUE = "ingest"


async def ingest(connector, store, sessions, strategy="auto") -> int:
    """Index new or changed documents. The cursor is saved after the upsert succeeds."""
    changed = seen = 0
    with span("ingest", Kind.CHAIN, **{"ingest.chunker": strategy}) as run:
        for source, text in connector.documents():
            seen += 1
            async with sessions() as db:
                row = await db.get(IngestCursor, source)
                if row and row.content_hash == digest(text):
                    continue
                with span("index_file", Kind.CHAIN, **{"input.value": source}) as file:
                    chunks = chunk(text, source, strategy)
                    file.set_attribute("ingest.chunks", len(chunks))
                    await asyncio.to_thread(store.upsert, source, chunks)
                await db.merge(IngestCursor(source=source, content_hash=digest(text)))
                await db.commit()
                changed += 1
        run.set_attribute("ingest.files_seen", seen)
        run.set_attribute("output.value", f"{changed} of {seen} files re-indexed")
    return changed


@activity.defn
async def ingest_folder(root: str) -> int:
    s = settings()
    sessions = await connect(s.database_url)
    return await ingest(FolderConnector(root), default_store(s), sessions, s.chunker)


@workflow.defn
class IngestWorkflow:
    @workflow.run
    async def run(self, root: str) -> int:
        return await workflow.execute_activity(
            ingest_folder, root,
            start_to_close_timeout=timedelta(minutes=10),
            retry_policy=RetryPolicy(maximum_attempts=5),
        )


async def main():
    s = settings()
    # Ingestion gets its own Phoenix project, so background runs don't mix with chat sessions.
    setup_tracing(s.phoenix_endpoint, project="agentkit-ingest", langchain=False)
    # Schedule-started runs have no client span, so create workflow spans anyway.
    interceptor = TracingInterceptor(always_create_workflow_spans=True)
    client = await Client.connect(s.temporal_address, interceptors=[interceptor])
    schedule = Schedule(
        action=ScheduleActionStartWorkflow(IngestWorkflow.run, "docs", id="ingest-docs",
                                           task_queue=QUEUE),
        spec=ScheduleSpec(cron_expressions=["0 * * * *"]),  # hourly
    )
    try:
        await client.create_schedule("ingest-docs-hourly", schedule)
    except ScheduleAlreadyRunningError:
        pass
    with ThreadPoolExecutor(4) as pool:
        await Worker(client, task_queue=QUEUE, workflows=[IngestWorkflow],
                     activities=[ingest_folder], activity_executor=pool,
                     max_activities_per_second=1).run()


if __name__ == "__main__":
    # Under `python -m` this file is __main__, which Temporal's sandbox cannot re-import
    # (its relative imports fail). Run the copy imported under its package name instead.
    from agentkit.workflows.ingest import main as package_main

    asyncio.run(package_main())
