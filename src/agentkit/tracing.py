"""Phoenix tracing: one trace per chat turn, grouped into sessions by chat session_id.

Spans use OpenInference attributes so Phoenix shows inputs, outputs, retrieved documents
and sessions. Without an endpoint the helpers still run, against OpenTelemetry's no-op tracer.
Traces contain prompts and answers, so restrict who can open Phoenix.
"""

import json
from collections.abc import Iterator
from contextlib import contextmanager

from openinference.instrumentation import using_attributes
from openinference.semconv.trace import (DocumentAttributes, OpenInferenceSpanKindValues,
                                         SpanAttributes)
from opentelemetry import trace
from opentelemetry.trace import Span

KIND = SpanAttributes.OPENINFERENCE_SPAN_KIND
tracer = trace.get_tracer("agentkit")


def setup_tracing(endpoint: str, project: str = "agentkit", langchain: bool = True):
    """Register a global tracer provider for this process. Returns it, or None if tracing is off.

    FastAPI, FastMCP and Temporal's interceptor all pick up the global provider.
    """
    if not endpoint:
        return None
    from phoenix.otel import register

    provider = register(project_name=project, endpoint=endpoint, batch=True)
    if langchain:
        from openinference.instrumentation.langchain import LangChainInstrumentor

        LangChainInstrumentor().instrument(tracer_provider=provider)
    return provider


@contextmanager
def span(name: str, kind: OpenInferenceSpanKindValues, **attributes) -> Iterator[Span]:
    with tracer.start_as_current_span(name) as s:
        s.set_attribute(KIND, kind.value)
        for key, value in attributes.items():
            if value is not None:
                s.set_attribute(key, value)
        yield s


@contextmanager
def turn_span(session_id: str, message: str, turn: int) -> Iterator[Span]:
    """The root of one chat turn. Every OpenInference span inside inherits session.id.

    When tracing is on, FastAPI's HTTP server span is the trace root, so it becomes the turn
    span: Phoenix shows a session's turns from their root spans. Otherwise a span is started.
    """
    current = trace.get_current_span()
    with using_attributes(session_id=session_id, metadata={"turn": turn}):
        if current.is_recording():
            yield _annotate_turn(current, session_id, message, turn)
        else:
            with tracer.start_as_current_span("chat") as s:
                yield _annotate_turn(s, session_id, message, turn)


def _annotate_turn(s: Span, session_id: str, message: str, turn: int) -> Span:
    s.set_attribute(KIND, OpenInferenceSpanKindValues.CHAIN.value)
    s.set_attribute(SpanAttributes.SESSION_ID, session_id)
    s.set_attribute(SpanAttributes.INPUT_VALUE, message)
    s.set_attribute(SpanAttributes.METADATA, json.dumps({"turn": turn}))
    return s


def finish_turn(s: Span, out: dict, turn: int) -> None:
    s.set_attribute(SpanAttributes.OUTPUT_VALUE, out["answer"])
    s.set_attribute(SpanAttributes.METADATA, json.dumps({"turn": turn, "route": out["route"]}))
    s.set_attribute(SpanAttributes.TAG_TAGS, [out["route"]])


def record_documents(s: Span, hits) -> None:
    """hits: Qdrant scored points with source and text payloads."""
    prefix = SpanAttributes.RETRIEVAL_DOCUMENTS
    for i, h in enumerate(hits):
        s.set_attribute(f"{prefix}.{i}.{DocumentAttributes.DOCUMENT_ID}", str(h.id))
        s.set_attribute(f"{prefix}.{i}.{DocumentAttributes.DOCUMENT_CONTENT}", h.payload["text"])
        s.set_attribute(f"{prefix}.{i}.{DocumentAttributes.DOCUMENT_SCORE}", h.score)
        s.set_attribute(f"{prefix}.{i}.{DocumentAttributes.DOCUMENT_METADATA}",
                        json.dumps({"source": h.payload["source"]}))


def trace_id(s: Span) -> str | None:
    ctx = s.get_span_context()
    return format(ctx.trace_id, "032x") if ctx.is_valid else None
