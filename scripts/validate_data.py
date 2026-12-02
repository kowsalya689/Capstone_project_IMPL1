"""Validate canonical tables: columns, keys, ranges, referential integrity, arithmetic.
Writes data/reports/data_quality_report.md and exits non-zero on hard failures.
Run: python scripts/validate_data.py"""
import sys
from pathlib import Path
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shared import config

SRC = config.DATA_DIR / "raw" / "synthetic"
REQUIRED = {
 "production_records": "record_id production_date shift line_id order_id style_id target_quantity actual_quantity completed_quantity source_type",
 "quality_inspections": "inspection_id inspection_date order_id style_id inspected_quantity accepted_quantity rejected_quantity rework_quantity defect_type inspection_result inspection_rule_version inspector_role source_type",
 "cutting_operations": "operation_id operation_date order_id style_id planned_cut_quantity actual_cut_quantity rejected_cut_quantity wastage_quantity source_type",
 "sewing_line_output": "record_id operation_date line_id order_id target_output actual_output working_minutes downtime_minutes efficiency_percent source_type",
 "inventory_transactions": "transaction_id transaction_date item_name opening_quantity received_quantity consumed_quantity closing_quantity unit reorder_level source_type",
 "machine_maintenance": "ticket_id machine_id machine_name issue_reported reported_at downtime_minutes maintenance_status resolved_at source_type",
 "customer_orders": "order_id customer_code style_id order_quantity due_date completed_quantity order_status source_type",
 "supplier_records": "supplier_id supplier_name_or_code material_or_service lead_time_days delivery_status source_type",
 "employee_roles": "user_id role department permission_profile source_type",
}
KEYS = dict(production_records="record_id", quality_inspections="inspection_id", cutting_operations="operation_id",
            sewing_line_output="record_id", inventory_transactions="transaction_id", machine_maintenance="ticket_id",
            customer_orders="order_id", supplier_records="supplier_id", employee_roles="user_id")

errors, warns, lines = [], [], []
t = {n: pd.read_csv(SRC / f"{n}.csv") for n in REQUIRED}
for n, cols in REQUIRED.items():
    df = t[n]
    miss = [c for c in cols.split() if c not in df.columns]
    if miss: errors.append(f"{n}: missing columns {miss}")
    if df[KEYS[n]].duplicated().any(): errors.append(f"{n}: duplicate primary key")
    if (df["source_type"] != "synthetic").any(): errors.append(f"{n}: row not labelled synthetic")
    lines.append(f"- {n}: {len(df)} rows, {int(df.isna().sum().sum())} missing cells")

p, o = t["production_records"], t["customer_orders"]
if not p.order_id.isin(o.order_id).all(): errors.append("production.order_id not in customer_orders")
for n in ("quality_inspections", "cutting_operations", "sewing_line_output"):
    if not t[n].order_id.isin(o.order_id).all(): errors.append(f"{n}.order_id not in customer_orders")
if (p[["target_quantity", "actual_quantity", "completed_quantity"]] < 0).any().any(): errors.append("negative production quantity")
if (p.completed_quantity > p.actual_quantity).any(): errors.append("completed > actual")
q = t["quality_inspections"]
if ((q.accepted_quantity + q.rejected_quantity + q.rework_quantity) != q.inspected_quantity).any(): errors.append("quality: accepted+rejected+rework != inspected")
inv = t["inventory_transactions"]
if ((inv.opening_quantity + inv.received_quantity - inv.consumed_quantity) != inv.closing_quantity).any(): warns.append("inventory: closing != opening+received-consumed (forced low-stock edge cases)")
agg = p.groupby("order_id").completed_quantity.sum()
chk = o.set_index("order_id").completed_quantity
if not (agg.reindex(chk.index).fillna(0).astype(int) == chk.astype(int)).all(): errors.append("customer_orders.completed_quantity != SUM(production)")
m = t["machine_maintenance"]
if m[(m.maintenance_status == "RESOLVED") & m.resolved_at.isna()].shape[0]: warns.append("maintenance: RESOLVED ticket with missing resolved_at (intentional edge case)")
if q.defect_type.isna().any(): warns.append("quality: missing defect_type (intentional edge case)")
if (q.inspection_result != "REVIEW_REQUIRED").any(): warns.append("quality: inspection_result contains values other than REVIEW_REQUIRED - confirm an approved rule exists")

rep = ["# Data quality report", f"as_of={config.AS_OF_DATE}", "", "## Tables", *lines, "", "## Errors", *(errors or ["none"]), "", "## Warnings / intentional edge cases", *(warns or ["none"])]
(config.DATA_DIR / "reports").mkdir(exist_ok=True)
(config.DATA_DIR / "reports" / "data_quality_report.md").write_text("\n".join(rep))
print("\n".join(rep))
sys.exit(1 if errors else 0)
