from __future__ import annotations
from typing import Any, TypedDict


class GraphState(TypedDict, total=False):
    user_id: str
    role: str
    request: str
    intent: str                 # sop | data | hybrid | cross | clarify | blocked
    plan: list                  # [(tool, args), ...]
    tool_results: list[dict]
    evidence: list[dict]
    answer: str
    citations: list[str]
    validation: dict            # {"ok": bool, "unsupported_numbers": [...], "bad_citations": [...]}
    retries: int
    status: str                 # ok | blocked | denied | error | clarify
    trace: list[str]            # node-by-node activity shown in the UI
    error: str
