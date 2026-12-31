def setup_tracing(app, endpoint: str) -> None:
    """Send API and LangChain spans to Phoenix. Traces contain prompts, so restrict access."""
    if not endpoint:
        return
    from openinference.instrumentation.langchain import LangChainInstrumentor
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from phoenix.otel import register

    provider = register(project_name="agentkit", endpoint=endpoint, batch=True)
    LangChainInstrumentor().instrument(tracer_provider=provider)
    FastAPIInstrumentor.instrument_app(app, tracer_provider=provider)
