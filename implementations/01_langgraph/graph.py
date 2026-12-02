"""Implementation 1: LangGraph StateGraph.
authenticate -> input_guard -> route -> (clarify | gather_evidence) -> verify_evidence -> synthesize
             -> output_guard -> finalize, with bounded retries and conditional edges."""
from __future__ import annotations
import contextvars, time, uuid
from langgraph.graph import END, START, StateGraph

from shared import router
from shared.security import (AccessDenied, RateLimiter, audit, authenticate, scrub_output, validate_input,
                             verify_citations, verify_numbers)
from . import mcp_client
from .state import GraphState

MAX_RETRIES = 2
# The auth token lives in a ContextVar, NOT in graph state: state is logged to LangSmith, secrets must not be.
_TOKEN: contextvars.ContextVar[str | None] = contextvars.ContextVar("garment_token", default=None)
_limiter = RateLimiter()


def _t(state, msg):  # trace helper
    return state.get("trace", []) + [msg]


async def authenticate_node(state: GraphState):
    try:
        p = authenticate(_TOKEN.get()); _limiter.check(p.user_id)
        return {"user_id": p.user_id, "role": p.role, "trace": _t(state, f"authenticate: {p.user_id} ({p.role})")}
    except AccessDenied as e:
        audit("auth_failed", None, reason=str(e))
        return {"status": "denied", "answer": f"Access denied: {e}.", "trace": _t(state, "authenticate: DENIED")}


async def input_guard_node(state: GraphState):
    chk = validate_input(state["request"])
    if not chk.ok:
        audit("input_blocked", None, user=state.get("user_id"), code=chk.code)
        return {"status": "blocked", "intent": "blocked", "answer": chk.reason,
                "trace": _t(state, f"input_guard: BLOCKED ({chk.code})")}
    return {"request": chk.cleaned, "trace": _t(state, "input_guard: ok")}


async def route_node(state: GraphState):
    p = router.plan(state["request"])
    return {"intent": p.intent, "plan": p.calls, "answer": p.clarification, "retries": 0,
            "status": "clarify" if p.intent == "clarify" else "ok",
            "trace": _t(state, f"route: intent={p.intent} tools={[c[0] for c in p.calls]}")}


async def gather_evidence_node(state: GraphState):
    """Calls ONLY planned tools through the shared MCP server, in ONE session per request.
    Retries failed transport calls (bounded by retry_or_continue)."""
    results = list(state.get("tool_results", [])) if state.get("retries") else []
    done = {r["tool"] for r in results if r.get("ok") or r.get("error") != "tool_failure"}
    try:
        async with mcp_client.open_tools(_TOKEN.get()) as tools:
            for name, args in state["plan"]:
                if name in done:
                    continue
                t0 = time.time()
                res = await mcp_client.call(tools, name, args)
                results = [r for r in results if r.get("tool") != name] + [res]
                audit("graph_tool_call", None, user=state["user_id"], tool=name, ok=res.get("ok"), ms=int((time.time() - t0) * 1000))
    except Exception as e:   # the session itself failed to start: mark every planned tool as a transport failure
        for name, _ in state["plan"]:
            if name not in done:
                results = [r for r in results if r.get("tool") != name] + [
                    {"ok": False, "tool": name, "error": "tool_failure", "message": type(e).__name__}]
    return {"tool_results": results, "trace": _t(state, f"gather_evidence: {[r.get('tool') for r in results]}")}


def retry_or_continue(state: GraphState) -> str:
    failed = [r for r in state.get("tool_results", []) if r.get("error") == "tool_failure"]
    if failed and state.get("retries", 0) < MAX_RETRIES:
        return "retry"
    return "verify"


async def bump_retry_node(state: GraphState):
    return {"retries": state.get("retries", 0) + 1, "trace": _t(state, f"retry #{state.get('retries', 0) + 1}")}


async def verify_evidence_node(state: GraphState):
    ev = router.build_evidence(state["tool_results"])
    usable = [e for e in ev if e.get("sid")]
    return {"evidence": ev, "trace": _t(state, f"verify_evidence: {len(usable)} usable items, {len(ev) - len(usable)} issues")}


async def synthesize_node(state: GraphState):
    # Offline mode = deterministic composer. With an LLM configured you could replace this call with a
    # chat model constrained to the evidence; output_guard below still validates the result either way.
    return {"answer": router.compose_answer(state["request"], state["evidence"]), "trace": _t(state, "synthesize")}


async def output_guard_node(state: GraphState):
    ev_text = router.evidence_text(state["evidence"])
    n_src = len([e for e in state["evidence"] if e.get("sid")])
    bad_nums = verify_numbers(state["answer"], ev_text)
    bad_cites = verify_citations(state["answer"], n_src)
    ok = not bad_nums and not bad_cites
    ans = scrub_output(state["answer"]) if ok else (
        "I could not verify every figure against the source data, so I am not showing an answer. "
        f"Unsupported values: {bad_nums + bad_cites}.")
    denied = all((not r.get("ok")) and r.get("error") == "access_denied" for r in state["tool_results"]) if state["tool_results"] else False
    return {"answer": ans, "citations": [f"{e['sid']}: {e['label']}" for e in state["evidence"] if e.get("sid")],
            "validation": {"ok": ok, "unsupported_numbers": bad_nums, "bad_citations": bad_cites},
            "status": "denied" if denied else ("ok" if ok else "error"),
            "trace": _t(state, f"output_guard: ok={ok}")}


async def finalize_node(state: GraphState):
    audit("request_done", None, user=state.get("user_id"), role=state.get("role"), intent=state.get("intent"),
          status=state.get("status"))
    return {"trace": _t(state, "finalize")}


def after_auth(s): return "end" if s.get("status") == "denied" else "input_guard"
def after_input(s): return "end" if s.get("status") == "blocked" else "route"
def after_route(s): return "end" if s.get("status") == "clarify" else "gather"


def build_graph():
    g = StateGraph(GraphState)
    for name, fn in [("authenticate", authenticate_node), ("input_guard", input_guard_node), ("route", route_node),
                     ("gather", gather_evidence_node), ("bump_retry", bump_retry_node),
                     ("verify", verify_evidence_node), ("synthesize", synthesize_node),
                     ("output_guard", output_guard_node), ("finalize", finalize_node)]:
        g.add_node(name, fn)
    g.add_edge(START, "authenticate")
    g.add_conditional_edges("authenticate", after_auth, {"end": "finalize", "input_guard": "input_guard"})
    g.add_conditional_edges("input_guard", after_input, {"end": "finalize", "route": "route"})
    g.add_conditional_edges("route", after_route, {"end": "finalize", "gather": "gather"})
    g.add_conditional_edges("gather", retry_or_continue, {"retry": "bump_retry", "verify": "verify"})
    g.add_edge("bump_retry", "gather")
    g.add_edge("verify", "synthesize"); g.add_edge("synthesize", "output_guard")
    g.add_edge("output_guard", "finalize"); g.add_edge("finalize", END)
    return g.compile()


GRAPH = build_graph()


async def ask(token: str, question: str) -> dict:
    """Run one request. LangSmith tracing is controlled purely by env vars (LANGSMITH_TRACING=true,
    LANGSMITH_API_KEY, LANGSMITH_PROJECT); the app runs identically with tracing disabled."""
    trace_id = str(uuid.uuid4())[:8]
    t0 = time.time()
    _TOKEN.set(token)
    out = await GRAPH.ainvoke({"request": question, "trace": []},
                              config={"run_name": "garment_ops_request", "tags": ["impl1-langgraph"],
                                      "metadata": {"trace_id": trace_id}, "recursion_limit": 25})
    out["trace_id"], out["latency_ms"] = trace_id, int((time.time() - t0) * 1000)
    try:  # short-lived processes (scripts, the UI runner) must flush traces before exiting
        from langchain_core.tracers.langchain import wait_for_all_tracers
        wait_for_all_tracers()
    except Exception:
        pass
    return out
