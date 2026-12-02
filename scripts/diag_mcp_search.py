"""Diagnose a hanging document search. Run:  python scripts/diag_mcp_search.py
Step 1: config summary (no secrets). Step 2: direct search with timing. Step 3: the SAME search through the MCP server
with a 90 s timeout; the server prints a stack dump to this terminal after 25 s if it is stuck."""
import asyncio, json, os, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from shared import config
from shared.security import issue_token

print("== 1. config")
print("LLM_PROVIDER:", config.LLM_PROVIDER, "| EMBEDDING_BACKEND:", config.EMBEDDING_BACKEND, "| QDRANT_URL set:", bool(config.QDRANT_URL))
qp = Path(config.QDRANT_PATH); print("QDRANT_PATH exists:", qp.exists(), "| files:", sorted(x.name for x in qp.iterdir())[:6] if qp.exists() else "-")
print("MCP_SERVER_PYTHON:", os.getenv("MCP_SERVER_PYTHON") or "(not set -> current python)")

print("\n== 2. direct search")
t = time.time()
from shared.ops_service import OpsService
from shared.security import authenticate
r = OpsService(authenticate(issue_token("u_operator01"))).search_manufacturing_documents("escalation rule efficiency 70 percent")
print("ok:", r.get("ok"), "| rows:", r.get("row_count"), "| message:", r.get("message"), "|", round(time.time() - t, 1), "s")

print("\n== 3. through the MCP server (90 s limit)")
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

async def via_mcp():
    py = os.getenv("MCP_SERVER_PYTHON") or sys.executable
    params = StdioServerParameters(command=py, args=["-m", "mcp_server.server"], cwd=str(ROOT),
        env={**os.environ, "MCP_AUTH_TOKEN": issue_token("u_operator01"), "PYTHONPATH": str(ROOT), "MCP_DEBUG_HANG": "25"})
    t0 = time.time()
    async with stdio_client(params) as (rd, wr):
        async with ClientSession(rd, wr) as s:
            await asyncio.wait_for(s.initialize(), 60); print("server started in", round(time.time() - t0, 1), "s")
            t1 = time.time()
            res = await asyncio.wait_for(s.call_tool("search_manufacturing_documents",
                  {"query": "escalation rule efficiency 70 percent"}), 90)
            d = json.loads(res.content[0].text)
            print("ok:", d.get("ok"), "| rows:", d.get("row_count"), "| error:", d.get("error"), "|", round(time.time() - t1, 1), "s")

try:
    asyncio.run(via_mcp())
except asyncio.TimeoutError:
    print("TIMEOUT: the MCP document search did not finish. Copy the stack dump printed above and send it.")
