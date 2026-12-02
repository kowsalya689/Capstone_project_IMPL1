"""FastAPI backend + garment-themed single-page UI.
Run:  uvicorn ui.api:app --port 8000        (open http://127.0.0.1:8000)
Endpoints: GET /  |  GET /health  |  GET /api/users  |  POST /api/ask  |  GET /api/audit (administrator only)
DEMO LOGIN: the UI lets you pick a test user. In production replace this with real SSO; the rest (token -> role from DB) stays."""
from __future__ import annotations
import asyncio, json, logging, os, sqlite3, subprocess, sys
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shared import config
from shared.security import AccessDenied, RateLimiter, authenticate, issue_token

ROOT = Path(__file__).resolve().parents[1]
STATIC = Path(__file__).parent / "static"
log = logging.getLogger("uvicorn.error")
app = FastAPI(title="Garment Operations Assistant", version="1.0")
limiter = RateLimiter()          # per-user limit enforced here (runner processes are short-lived)
IMPLS = {"langgraph": "LANGGRAPH_PYTHON", "crewai": "CREWAI_PYTHON", "agno": "AGNO_PYTHON"}
IMPL_DIRS = {"langgraph": "01_langgraph", "crewai": "02_crewai", "agno": "03_agno"}
LABELS = {"langgraph": "LangChain + LangGraph + LangSmith", "crewai": "CrewAI", "agno": "Agno AI"}
AVAILABLE = [k for k, d in IMPL_DIRS.items() if (ROOT / "implementations" / d).is_dir()]   # folders present in THIS project


class AskRequest(BaseModel):
    user_id: str = Field(min_length=3, max_length=40)
    question: str = Field(min_length=1, max_length=5000)
    implementation: str | None = None          # default: the first implementation present in this project


AUTO_VENV = {"crewai": ".venv-b", "agno": ".venv-c"}     # folders created by the README setup steps


def _venv_python(folder: str) -> str | None:
    for rel in ("Scripts/python.exe", "bin/python"):
        p = ROOT / folder / rel
        if p.exists():
            return str(p)
    return None


def _python_for(impl: str) -> str:
    """Order: explicit env var -> auto-detected project venv (.venv-b / .venv-c) -> the UI's own Python."""
    return os.getenv(IMPLS[impl]) or (_venv_python(AUTO_VENV[impl]) if impl in AUTO_VENV else None) or sys.executable


def _run(impl: str, token: str, question: str) -> dict:
    env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8"}
    if not env.get("MCP_SERVER_PYTHON"):
        env["MCP_SERVER_PYTHON"] = sys.executable      # the server needs the shared requirements (this venv)
    py = _python_for(impl)
    p = subprocess.run([py, str(ROOT / "scripts" / "run_impl.py")],
                       input=json.dumps({"impl": impl, "token": token, "question": question}),
                       capture_output=True, text=True, timeout=180, cwd=str(ROOT), env=env)
    result = None
    for line in reversed(p.stdout.splitlines()):
        if line.startswith("@@RESULT@@"):
            result = json.loads(line[len("@@RESULT@@"):]); break
    if result is None or result.get("status") == "error":     # make failures visible in the uvicorn console
        log.error("runner for %s used python=%s exit=%s stderr tail:\n%s", impl, py, p.returncode, (p.stderr or "")[-1200:])
    return result or {"status": "error", "answer": "The assistant did not return a result. Check the server log.", "trace": []}


@app.get("/health")
def health():
    return {"ok": True, "db": config.DB_PATH.exists(), "as_of": config.AS_OF_DATE, "llm_provider": config.LLM_PROVIDER,
            "implementations": {k: _python_for(k) for k in AVAILABLE},
            "mcp_server_python": os.getenv("MCP_SERVER_PYTHON") or sys.executable}


@app.get("/api/implementations")
def implementations():
    return [{"id": k, "label": LABELS[k]} for k in AVAILABLE]


@app.get("/api/users")
def users():
    con = sqlite3.connect(config.DB_PATH)
    try:
        rows = con.execute("SELECT user_id, role, department FROM employee_roles ORDER BY user_id").fetchall()
    finally:
        con.close()
    return [{"user_id": r[0], "role": r[1], "department": r[2]} for r in rows]


@app.post("/api/ask")
async def ask(req: AskRequest):
    impl = req.implementation or AVAILABLE[0]
    if impl not in AVAILABLE:
        raise HTTPException(400, "implementation must be one of: " + ", ".join(AVAILABLE))
    try:
        principal = authenticate(issue_token(req.user_id))   # demo login; role comes from the database
        limiter.check(principal.user_id)
    except AccessDenied as e:
        raise HTTPException(403 if "rate" not in str(e) else 429, str(e))
    result = await asyncio.to_thread(_run, impl, issue_token(req.user_id), req.question)
    result["role"], result["implementation"] = principal.role, impl
    return result


@app.get("/api/audit")
def audit(user_id: str):
    try:
        p = authenticate(issue_token(user_id))
    except AccessDenied as e:
        raise HTTPException(403, str(e))
    if p.role != "administrator":
        raise HTTPException(403, "administrator only")
    lines = config.AUDIT_LOG.read_text(encoding="utf-8").splitlines()[-50:] if config.AUDIT_LOG.exists() else []
    return [json.loads(x) for x in lines]


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")
