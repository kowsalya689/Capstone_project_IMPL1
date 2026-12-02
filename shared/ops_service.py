"""OpsService = the ONE place where authorisation, argument validation, data access and source metadata meet.
The MCP server, and every framework adapter, call this layer; none of them touch SQL or Qdrant directly."""
from __future__ import annotations
from . import config, rag_service, sql_repository as repo
from .security import (AccessDenied, Principal, audit, authorize, validate_identifier as vid)


def _wrap(tool: str, resource: str, table: str, rows, **args) -> dict:
    return {"ok": True, "tool": tool, "resource": resource, "as_of": config.AS_OF_DATE,
            "source": {"type": "sql", "table": table, "synthetic": True}, "args": args,
            "row_count": len(rows), "data": rows}


class OpsService:
    def __init__(self, principal: Principal):
        self.p = principal

    # every public method: authorise -> validate -> query -> audit. Errors are safe, structured dicts.
    def _run(self, tool: str, resource: str, fn, **args):
        try:
            authorize(self.p, resource)
            res = fn()
            audit("tool_call", self.p, tool=tool, args=args, ok=True, rows=res.get("row_count"))
            return res
        except AccessDenied as e:
            audit("tool_denied", self.p, tool=tool, args=args, reason=str(e))
            return {"ok": False, "tool": tool, "error": "access_denied", "message": str(e)}
        except ValueError as e:
            audit("tool_invalid", self.p, tool=tool, args=args, reason=str(e))
            return {"ok": False, "tool": tool, "error": "invalid_argument", "message": str(e)}
        except Exception as e:  # never leak internals
            audit("tool_error", self.p, tool=tool, error=type(e).__name__)
            return {"ok": False, "tool": tool, "error": "internal_error", "message": "The data service failed safely."}

    def get_production_summary(self, date: str, line_id: str | None = None):
        def f():
            d = vid(date, "date"); l = vid(line_id, "line_id") if line_id else None
            return _wrap("get_production_summary", "production", "production_records", repo.production_summary(d, l), date=d, line_id=l)
        return self._run("get_production_summary", "production", f, date=date, line_id=line_id)

    def get_quality_inspection(self, order_id: str | None = None, date: str | None = None):
        def f():
            o = vid(order_id, "order_id") if order_id else None; d = vid(date, "date") if date else None
            r = _wrap("get_quality_inspection", "quality", "quality_inspections", repo.quality_inspections(o, d), order_id=o, date=d)
            r["totals"] = repo.quality_totals(o, d)[0]
            return r
        return self._run("get_quality_inspection", "quality", f, order_id=order_id, date=date)

    def get_inventory_balance(self, item_name: str):
        def f():
            n = vid(item_name, "item_name")
            return _wrap("get_inventory_balance", "inventory", "inventory_transactions", repo.inventory_balance(n), item_name=n)
        return self._run("get_inventory_balance", "inventory", f, item_name=item_name)

    def list_low_stock_items(self):
        return self._run("list_low_stock_items", "inventory",
                         lambda: _wrap("list_low_stock_items", "inventory", "inventory_transactions", repo.low_stock()))

    def get_cutting_summary(self, order_id: str, date: str | None = None):
        def f():
            o = vid(order_id, "order_id"); d = vid(date, "date") if date else None
            return _wrap("get_cutting_summary", "cutting", "cutting_operations", repo.cutting_summary(o, d), order_id=o, date=d)
        return self._run("get_cutting_summary", "cutting", f, order_id=order_id, date=date)

    def get_sewing_line_output(self, line_id: str, date: str | None = None):
        def f():
            l = vid(line_id, "line_id"); d = vid(date, "date") if date else None
            return _wrap("get_sewing_line_output", "sewing", "sewing_line_output", repo.sewing_line_output(l, d), line_id=l, date=d)
        return self._run("get_sewing_line_output", "sewing", f, line_id=line_id, date=date)

    def list_open_maintenance(self):
        return self._run("list_open_maintenance", "maintenance",
                         lambda: _wrap("list_open_maintenance", "maintenance", "machine_maintenance", repo.open_maintenance()))

    def get_line_maintenance(self, line_id: str, date: str | None = None):
        def f():
            l = vid(line_id, "line_id"); d = vid(date, "date") if date else None
            return _wrap("get_line_maintenance", "maintenance", "machine_maintenance", repo.maintenance_by_line(l, d), line_id=l, date=d)
        return self._run("get_line_maintenance", "maintenance", f, line_id=line_id, date=date)

    def get_order_status(self, order_id: str):
        def f():
            o = vid(order_id, "order_id")
            return _wrap("get_order_status", "orders", "customer_orders", repo.order_status(o), order_id=o)
        return self._run("get_order_status", "orders", f, order_id=order_id)

    def list_delayed_orders(self):
        return self._run("list_delayed_orders", "orders",
                         lambda: _wrap("list_delayed_orders", "orders", "customer_orders", repo.delayed_orders()))

    def get_supplier_status(self, supplier_id: str | None = None):
        def f():
            s = vid(supplier_id, "supplier_id") if supplier_id else None
            return _wrap("get_supplier_status", "suppliers", "supplier_records", repo.supplier_status(s), supplier_id=s)
        return self._run("get_supplier_status", "suppliers", f, supplier_id=supplier_id)

    def search_manufacturing_documents(self, query: str, department: str | None = None):
        def f():
            if not isinstance(query, str) or not (2 <= len(query) <= 300):
                raise ValueError("query must be 2-300 characters")
            dep = vid(department, "department") if department else None
            hits = rag_service.search(query, self.p.role, dep)   # ACL filter applied inside the vector query
            rows = [dict(source_id=h.source_id, title=h.title, section=h.section, version=h.version,
                         classification=h.classification, score=h.score, text=h.text,
                         injection_flagged=h.flagged_injection) for h in hits]
            return {"ok": True, "tool": "search_manufacturing_documents", "resource": "documents",
                    "as_of": config.AS_OF_DATE, "source": {"type": "vector", "collection": config.QDRANT_COLLECTION},
                    "args": {"query": query, "department": dep}, "row_count": len(rows), "data": rows}
        return self._run("search_manufacturing_documents", "documents", f, query=query, department=department)


TOOL_NAMES = ["get_production_summary", "get_quality_inspection", "get_inventory_balance", "list_low_stock_items",
              "get_cutting_summary", "get_sewing_line_output", "list_open_maintenance", "get_line_maintenance",
              "get_order_status", "list_delayed_orders", "get_supplier_status", "search_manufacturing_documents"]


TOOL_RESOURCE = {"get_production_summary": "production", "get_quality_inspection": "quality",
                 "get_inventory_balance": "inventory", "list_low_stock_items": "inventory",
                 "get_cutting_summary": "cutting", "get_sewing_line_output": "sewing",
                 "list_open_maintenance": "maintenance", "get_line_maintenance": "maintenance",
                 "get_order_status": "orders", "list_delayed_orders": "orders",
                 "get_supplier_status": "suppliers", "search_manufacturing_documents": "documents"}


def preflight(principal: Principal, calls: list) -> tuple[list, list[str]]:
    """RBAC check for every planned tool BEFORE an LLM agent runs. Returns (allowed_calls, denial_messages).
    Lets LLM-mode frameworks return a deterministic 'denied' without spending tokens, and run only permitted tools."""
    allowed, denied = [], []
    for tool, args in calls:
        try:
            authorize(principal, TOOL_RESOURCE[tool])
            allowed.append((tool, args))
        except AccessDenied as e:
            audit("tool_denied", principal, tool=tool, reason=str(e), stage="preflight")
            denied.append(f"Access denied for `{tool}`: {e}.")
    return allowed, denied
