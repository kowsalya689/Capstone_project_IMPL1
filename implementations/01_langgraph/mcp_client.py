"""MCP client for Implementation 1, using langchain-mcp-adapters. One stdio server per signed-in user:
the token is injected into the server's environment, so the model can never choose its own identity."""
from __future__ import annotations
import asyncio, contextlib, json, os, sys
from pathlib import Path
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools

ROOT = Path(__file__).resolve().parents[2]


def make_client(token: str) -> MultiServerMCPClient:
    return MultiServerMCPClient({"garment": {
        "transport": "stdio", "command": sys.executable, "args": ["-m", "mcp_server.server"], "cwd": str(ROOT),
        "env": {**os.environ, "MCP_AUTH_TOKEN": token, "PYTHONPATH": str(ROOT)}}})


@contextlib.asynccontextmanager
async def open_tools(token: str):
    """ONE MCP server process per request (not one per tool call): open a session, load the tools, yield them."""
    client = make_client(token)
    async with client.session("garment") as session:
        yield {t.name: t for t in await load_mcp_tools(session)}


async def call(tools: dict, name: str, args: dict) -> dict:
    """Invoke one MCP tool; always returns a structured dict (never raises into the graph)."""
    if name not in tools:
        return {"ok": False, "tool": name, "error": "unknown_tool", "message": "tool not available"}
    clean = {k: v for k, v in args.items() if v is not None}
    try:
        raw = await asyncio.wait_for(tools[name].ainvoke(clean), timeout=int(os.getenv("MCP_CALL_TIMEOUT", "60")))
        text = raw if isinstance(raw, str) else "".join(b.get("text", "") for b in raw if isinstance(b, dict))
        return json.loads(text)
    except Exception as e:  # transient/transport failure => safe error, caller may retry (bounded)
        return {"ok": False, "tool": name, "error": "tool_failure", "message": type(e).__name__}
