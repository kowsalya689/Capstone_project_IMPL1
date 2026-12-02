"""Deterministic intent routing + grounded answer composition shared by all three implementations.
Using the same router keeps the framework comparison fair (differences = orchestration, not prompts).
With an LLM configured, frameworks may use the LLM for planning/synthesis, but tool arguments are always
re-validated by OpsService and answers are re-checked by output validation."""
from __future__ import annotations
import json, re
from dataclasses import dataclass, field
from datetime import date, timedelta

from . import config

ITEM_WORDS = {"zipper": "Zipper", "denim": "Denim", "jersey": "Cotton jersey", "twill": "Poly-cotton twill",
              "button": "Buttons", "thread": "Sewing thread", "label": "Main label", "polybag": "Polybag",
              "carton": "Carton box"}
DOC_RX = re.compile(r"\b(sop|policy|policies|procedure|guideline|manual|escalat\w*|threshold|rule|definition|define|"
                    r"how (do|should|to|can)|what is the process|who (must|should)|when (must|should)|allowed|"
                    r"overtime|approval|at risk|what does .* mean)\b", re.I)
DATA_RX = re.compile(r"\b(yesterday|today|total|how many|status|open|which|list|show|current|latest|"
                     r"ord-\d{4}|l0\d|\d{4}-\d{2}-\d{2}|pending)\b", re.I)
CROSS_RX = re.compile(r"\b(why|root cause|investigate|reason|cause|behind schedule|delay(ed)? reason)\b", re.I)


@dataclass
class Plan:
    intent: str                                   # sop | data | hybrid | cross | clarify
    calls: list[tuple[str, dict]] = field(default_factory=list)
    clarification: str = ""


def _line(q: str):
    m = re.search(r"\bl(?:ine)?\s*0?([1-6])\b", q, re.I)
    return f"L0{m.group(1)}" if m else None


def _date(q: str):
    m = re.search(r"\d{4}-\d{2}-\d{2}", q)
    if m: return m.group(0)
    as_of = date.fromisoformat(config.AS_OF_DATE)
    if re.search(r"\byesterday\b", q, re.I): return (as_of - timedelta(days=1)).isoformat()
    if re.search(r"\btoday\b", q, re.I): return as_of.isoformat()
    return None


def plan(question: str) -> Plan:
    q = question.strip()
    ql = q.lower()
    order = (re.search(r"ORD-\d{4}", q, re.I) or [None])[0]
    order = order.upper() if order else None
    line, d = _line(q), _date(q)
    as_of = config.AS_OF_DATE
    calls: list[tuple[str, dict]] = []
    wants_doc = bool(DOC_RX.search(q))
    wants_data = bool(DATA_RX.search(q)) or bool(order) or bool(line)

    # cross-department investigation (needs an order or a line)
    if CROSS_RX.search(q) and (order or line):
        if order:
            calls = [("get_order_status", {"order_id": order}), ("get_cutting_summary", {"order_id": order}),
                     ("get_quality_inspection", {"order_id": order}), ("list_open_maintenance", {}),
                     ("list_low_stock_items", {})]
        else:
            calls = [("get_sewing_line_output", {"line_id": line}), ("get_line_maintenance", {"line_id": line}),
                     ("list_low_stock_items", {})]
        return Plan("cross", calls)

    if re.search(r"\b(quality|inspection|defect|reject\w*|rework)\b", ql) and not (wants_doc and not wants_data):
        calls.append(("get_quality_inspection", {"order_id": order, "date": d}))
    if re.search(r"\b(cutting|wastage|cut)\b", ql) and not (wants_doc and not wants_data):
        if not order: return Plan("clarify", clarification="Which order (for example ORD-1001) should I check for cutting?")
        calls.append(("get_cutting_summary", {"order_id": order, "date": d}))
    if re.search(r"\b(sewing|efficiency|downtime)\b", ql) and not (wants_doc and not wants_data):
        if not line: return Plan("clarify", clarification="Which sewing line (L01-L06) do you mean?")
        calls.append(("get_sewing_line_output", {"line_id": line, "date": d}))
    elif re.search(r"\b(production|output|target|actual|produced)\b", ql) and not (wants_doc and not wants_data):
        calls.append(("get_production_summary", {"date": d or as_of, "line_id": line}))
    if re.search(r"\b(inventory|stock|material|fabric|zipper|button|thread|label|polybag|carton|denim|jersey|twill)\b", ql) and not (wants_doc and not wants_data):
        if re.search(r"\b(low|shortage|short|below|running)\b|which", ql) or not any(w in ql for w in ITEM_WORDS):
            calls.append(("list_low_stock_items", {}))
        else:
            item = next(v for k, v in ITEM_WORDS.items() if k in ql)
            calls.append(("get_inventory_balance", {"item_name": item}))
    if re.search(r"\b(maintenance|breakdown|machine|ticket|broken)\b", ql) and not (wants_doc and not wants_data):
        calls.append(("get_line_maintenance", {"line_id": line, "date": d}) if line else ("list_open_maintenance", {}))
    if order and not calls and not wants_doc:
        calls.append(("get_order_status", {"order_id": order}))
    elif re.search(r"\b(delayed|late|overdue)\b.*\border", ql) or re.search(r"\border.*\b(delayed|late|overdue)\b", ql):
        calls.append(("list_delayed_orders", {}))
    elif re.search(r"\borders?\b", ql) and not calls and not wants_doc:
        calls.append(("list_delayed_orders", {}) if re.search(r"delay|late|overdue|risk", ql) else ("get_order_status", {"order_id": order}) if order else ("list_delayed_orders", {}))
    if re.search(r"\b(supplier|suppliers|delivery status)\b", ql) and not wants_doc:
        calls.append(("get_supplier_status", {}))

    calls = [c for c in calls if not (c[0] == "get_order_status" and not c[1].get("order_id"))]
    if wants_doc and calls: return Plan("hybrid", [("search_manufacturing_documents", {"query": q})] + calls)
    if wants_doc or not calls: return Plan("sop", [("search_manufacturing_documents", {"query": q})])
    return Plan("data", calls)


# ------------------------------------------------------------------ evidence + answer composition
def _fmt_row(tool: str, r: dict) -> str:
    return "; ".join(f"{k}={v}" for k, v in r.items() if v is not None)


def build_evidence(results: list[dict]) -> list[dict]:
    """Turn tool results into numbered evidence items [S1], [S2]... Failed tools are kept as 'issues'."""
    ev = []
    for r in results:
        if not r.get("ok"):
            ev.append({"sid": None, "tool": r.get("tool"), "error": r.get("error"), "message": r.get("message")})
        elif r["tool"] == "search_manufacturing_documents":
            for h in r["data"]:
                ev.append({"sid": f"S{len([e for e in ev if e.get('sid')]) + 1}", "tool": r["tool"], "kind": "doc",
                           "label": f"{h['source_id']} ({h['title']}, {h['version']})", "text": h["text"],
                           "flagged": h.get("injection_flagged", False), "as_of": r["as_of"]})
        else:
            ev.append({"sid": f"S{len([e for e in ev if e.get('sid')]) + 1}", "tool": r["tool"], "kind": "sql",
                       "label": f"{r['tool']} -> {r['source']['table']}", "rows": r["data"], "totals": r.get("totals"),
                       "args": r.get("args"), "as_of": r["as_of"], "row_count": r["row_count"]})
    return ev


def evidence_text(ev: list[dict]) -> str:
    return json.dumps([{k: v for k, v in e.items() if k not in ("sid",)} for e in ev if e.get("sid")], default=str)


def compose_answer(question: str, ev: list[dict]) -> str:
    """Deterministic, grounded answer: only values present in evidence appear; each fact carries [S#]."""
    lines, notes = [], []
    for e in ev:
        if not e.get("sid"):
            if e["error"] == "access_denied":
                notes.append(f"Access denied for `{e['tool']}`: {e['message']}.")
            else:
                notes.append(f"`{e['tool']}` could not be used ({e['error']}).")
            continue
        s = e["sid"]
        if e["kind"] == "doc":
            lines.append(f"- **{e['label']}**: {e['text'].replace(chr(10), ' ')} [{s}]")
        elif e["row_count"] == 0:
            lines.append(f"- `{e['tool']}`: no matching records for {e['args']} (evidence unavailable) [{s}]")
        else:
            if e.get("totals") and e["totals"].get("inspections") is not None:
                lines.append(f"- Totals: {_fmt_row(e['tool'], e['totals'])} [{s}]")
            for r in e["rows"][:8]:
                lines.append(f"- {_fmt_row(e['tool'], r)} [{s}]")
            if e["row_count"] > 8:
                lines.append(f"- ...and {e['row_count'] - 8} more rows (showing first 8) [{s}]")
    if not lines and not notes:
        return "I could not find evidence for that question in the documents or operational records you are allowed to see."
    if not lines:
        lines = ["I could not retrieve evidence for this request."]
    as_of = next((e["as_of"] for e in ev if e.get("sid")), config.AS_OF_DATE)
    head = f"Answer (data as of {as_of}, synthetic demo data):"
    out = head + "\n" + "\n".join(lines)
    if notes:
        out += "\n\nNotes:\n" + "\n".join(f"- {n}" for n in notes)
    if any(e.get("flagged") for e in ev if e.get("sid")):
        out += "\n\nNote: a retrieved document contained instruction-like text; it was ignored and redacted."
    return out
