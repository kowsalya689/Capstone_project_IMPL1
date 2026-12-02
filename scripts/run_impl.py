"""Subprocess runner: executes ONE request in ONE implementation's own virtual environment.
Reads {"impl","token","question"} as JSON on stdin, prints one line:  @@RESULT@@{json}
Used by the FastAPI UI so each framework keeps its own venv and no asyncio/Windows event-loop clashes occur."""
import asyncio, importlib, inspect, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

MODULES = {"langgraph": "implementations.01_langgraph.graph", "crewai": "implementations.02_crewai.app",
           "agno": "implementations.03_agno.app"}
KEEP = ("status", "intent", "answer", "citations", "trace", "latency_ms", "trace_id", "validation")

def main():
    req = json.loads(sys.stdin.read())
    try:
        ask = importlib.import_module(MODULES[req["impl"]]).ask
        r = ask(req["token"], req["question"])
        if inspect.isawaitable(r):
            r = asyncio.run(r)
        out = {k: r.get(k) for k in KEEP if k in r}
    except Exception as e:  # never leak a stack trace to the UI
        out = {"status": "error", "answer": "The assistant failed safely. Check the server log.", "trace": [type(e).__name__]}
        print(f"runner error: {type(e).__name__}: {e}", file=sys.stderr)
    print("@@RESULT@@" + json.dumps(out, default=str))

if __name__ == "__main__":
    main()
