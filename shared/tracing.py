"""Optional tracing for CrewAI and Agno (LangGraph uses LangSmith natively). Never raises: tracing must not break the app.
  * LangSmith via OpenTelemetry : LANGSMITH_TRACING=true + LANGSMITH_API_KEY            (crewai, agno)
  * Agno's own tracing (AgentOS): AGNO_TRACING=true [+ AGNO_TRACING_DB=<sqlite file>]  (agno only)
Both can be on at the same time for Agno. Spans appear only when an LLM-backed crew/team runs (LLM_PROVIDER != offline)."""
from __future__ import annotations
import os, sys
from pathlib import Path

from . import config  # loads the .env file, so this module works standalone

_provider = None


def agno_trace_db_path() -> Path:
    return Path(os.getenv("AGNO_TRACING_DB") or (config.DATA_DIR / "processed" / "agno_traces.db"))


def _langsmith_processor(impl: str):
    """Returns a BatchSpanProcessor that exports to LangSmith, or None when LangSmith tracing is off."""
    if os.getenv("LANGSMITH_TRACING", "").lower() != "true" or not os.getenv("LANGSMITH_API_KEY"):
        return None
    if os.getenv(f"LANGSMITH_TRACE_{impl.upper()}", "true").lower() != "true":
        return None
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    base = os.getenv("LANGSMITH_OTEL_ENDPOINT") or (os.getenv("LANGSMITH_ENDPOINT", "https://api.smith.langchain.com").rstrip("/") + "/otel")
    project = f"{os.getenv('LANGSMITH_PROJECT', 'garment-ops-capstone')}-{impl}"
    return BatchSpanProcessor(OTLPSpanExporter(endpoint=base + "/v1/traces",
                                               headers={"x-api-key": os.environ["LANGSMITH_API_KEY"], "Langsmith-Project": project}))


def setup(impl: str) -> bool:
    global _provider
    if impl not in ("crewai", "agno") or _provider is not None:
        return _provider is not None
    agno_native = impl == "agno" and os.getenv("AGNO_TRACING", "").lower() == "true"
    try:
        ls_proc = _langsmith_processor(impl)
        if not agno_native and ls_proc is None:
            return False
        if agno_native:
            # Agno's own tracing: spans are written to a SQLite file that AgentOS (os.agno.com) can display.
            from agno.db.sqlite import SqliteDb
            from agno.tracing import setup_tracing
            from opentelemetry import trace
            path = agno_trace_db_path(); path.parent.mkdir(parents=True, exist_ok=True)
            setup_tracing(db=SqliteDb(db_file=str(path)))
            provider = trace.get_tracer_provider()
            if ls_proc is not None and hasattr(provider, "add_span_processor"):
                provider.add_span_processor(ls_proc)          # same spans ALSO go to LangSmith
        else:
            from opentelemetry.sdk.resources import Resource
            from opentelemetry.sdk.trace import TracerProvider
            provider = TracerProvider(resource=Resource.create({"service.name": f"garment-ops-{impl}"}))
            provider.add_span_processor(ls_proc)
            if impl == "crewai":
                from openinference.instrumentation.crewai import CrewAIInstrumentor
                CrewAIInstrumentor().instrument(tracer_provider=provider)
            else:
                from openinference.instrumentation.agno import AgnoInstrumentor
                AgnoInstrumentor().instrument(tracer_provider=provider)
        _provider = provider
        return True
    except Exception as e:  # missing package, bad endpoint, ... -> run untraced
        print(f"[tracing] disabled for {impl}: {type(e).__name__}: {e}", file=sys.stderr)
        return False


def flush() -> None:
    """Short-lived processes must flush before exiting or the last spans are lost."""
    try:
        if _provider is not None and hasattr(_provider, "force_flush"):
            _provider.force_flush(timeout_millis=8000)
    except Exception:
        pass
