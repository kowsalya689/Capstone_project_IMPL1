"""Read-only, parameterised SQL access. No arbitrary SQL is ever accepted from callers or models."""
from __future__ import annotations
import sqlite3
from . import config


def _q(sql: str, params: tuple = ()) -> list[dict]:
    con = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, params).fetchall()]
    finally:
        con.close()


def production_summary(date: str, line_id: str | None):
    sql = ("SELECT line_id, SUM(target_quantity) AS target_quantity, SUM(actual_quantity) AS actual_quantity, "
           "SUM(completed_quantity) AS completed_quantity, COUNT(*) AS shift_records FROM production_records "
           "WHERE production_date = ?")
    p: tuple = (date,)
    if line_id:
        sql += " AND line_id = ?"; p += (line_id,)
    return _q(sql + " GROUP BY line_id ORDER BY line_id", p)


def quality_inspections(order_id: str | None, date: str | None):
    sql, p, w = ("SELECT inspection_id, inspection_date, order_id, style_id, inspected_quantity, accepted_quantity, "
                 "rejected_quantity, rework_quantity, defect_type, inspection_result, inspection_rule_version "
                 "FROM quality_inspections"), (), []
    if order_id: w.append("order_id = ?"); p += (order_id,)
    if date: w.append("inspection_date = ?"); p += (date,)
    if w: sql += " WHERE " + " AND ".join(w)
    return _q(sql + " ORDER BY inspection_date DESC, inspection_id LIMIT 50", p)


def quality_totals(order_id: str | None, date: str | None):
    sql, p, w = ("SELECT COUNT(*) AS inspections, SUM(inspected_quantity) AS inspected_quantity, "
                 "SUM(accepted_quantity) AS accepted_quantity, SUM(rejected_quantity) AS rejected_quantity, "
                 "SUM(rework_quantity) AS rework_quantity FROM quality_inspections"), (), []
    if order_id: w.append("order_id = ?"); p += (order_id,)
    if date: w.append("inspection_date = ?"); p += (date,)
    if w: sql += " WHERE " + " AND ".join(w)
    return _q(sql, p)


def inventory_balance(item_name: str):
    return _q("SELECT item_name, transaction_date AS as_of, closing_quantity, unit, reorder_level, "
              "CASE WHEN closing_quantity < reorder_level THEN 1 ELSE 0 END AS below_reorder_level "
              "FROM inventory_transactions WHERE lower(item_name) LIKE lower(?) "
              "AND transaction_date = (SELECT MAX(transaction_date) FROM inventory_transactions t2 "
              "WHERE t2.item_name = inventory_transactions.item_name) ORDER BY item_name", (f"%{item_name}%",))


def low_stock():
    return _q("SELECT item_name, closing_quantity, unit, reorder_level, "
              "ROUND(100.0*closing_quantity/reorder_level,1) AS percent_of_reorder_level, transaction_date AS as_of "
              "FROM inventory_transactions WHERE transaction_date = (SELECT MAX(transaction_date) FROM inventory_transactions) "
              "AND closing_quantity < reorder_level ORDER BY percent_of_reorder_level")


def cutting_summary(order_id: str, date: str | None):
    sql = ("SELECT order_id, COUNT(*) AS operations, SUM(planned_cut_quantity) AS planned_cut_quantity, "
           "SUM(actual_cut_quantity) AS actual_cut_quantity, SUM(rejected_cut_quantity) AS rejected_cut_quantity, "
           "ROUND(SUM(wastage_quantity),1) AS wastage_quantity FROM cutting_operations WHERE order_id = ?")
    p: tuple = (order_id,)
    if date: sql += " AND operation_date = ?"; p += (date,)
    return _q(sql + " GROUP BY order_id", p)


def sewing_line_output(line_id: str, date: str | None):
    sql = ("SELECT operation_date, line_id, order_id, target_output, actual_output, working_minutes, "
           "downtime_minutes, efficiency_percent FROM sewing_line_output WHERE line_id = ?")
    p: tuple = (line_id,)
    if date: sql += " AND operation_date = ?"; p += (date,)
    return _q(sql + " ORDER BY operation_date DESC LIMIT 14", p)


def open_maintenance():
    return _q("SELECT ticket_id, machine_id, machine_name, line_id, issue_reported, reported_at, downtime_minutes, "
              "maintenance_status FROM machine_maintenance WHERE maintenance_status IN ('OPEN','IN_PROGRESS') "
              "ORDER BY reported_at DESC")


def maintenance_by_line(line_id: str, date: str | None):
    sql = ("SELECT ticket_id, machine_id, issue_reported, reported_at, downtime_minutes, maintenance_status "
           "FROM machine_maintenance WHERE line_id = ?")
    p: tuple = (line_id,)
    if date: sql += " AND substr(reported_at,1,10) = ?"; p += (date,)
    return _q(sql + " ORDER BY reported_at DESC LIMIT 20", p)


def order_status(order_id: str):
    return _q("SELECT order_id, customer_code, style_id, order_quantity, completed_quantity, "
              "order_quantity - completed_quantity AS pending_quantity, "
              "ROUND(100.0*completed_quantity/order_quantity,1) AS percent_complete, due_date, order_status "
              "FROM customer_orders WHERE order_id = ?", (order_id,))


def delayed_orders():
    return _q("SELECT order_id, customer_code, order_quantity, completed_quantity, "
              "order_quantity - completed_quantity AS pending_quantity, due_date, order_status "
              "FROM customer_orders WHERE order_status = 'DELAYED' ORDER BY due_date")


def order_line(order_id: str):
    return _q("SELECT DISTINCT line_id FROM production_records WHERE order_id = ?", (order_id,))


def supplier_status(supplier_id: str | None):
    sql, p = "SELECT supplier_id, supplier_name_or_code, material_or_service, lead_time_days, delivery_status FROM supplier_records", ()
    if supplier_id: sql += " WHERE supplier_id = ?"; p = (supplier_id,)
    return _q(sql + " ORDER BY supplier_id", p)
