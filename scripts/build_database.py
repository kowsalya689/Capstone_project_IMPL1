"""Load validated CSVs into SQLite and write a load report.
Run: python scripts/build_database.py"""
import sqlite3, sys
from pathlib import Path
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shared import config

SRC = config.DATA_DIR / "raw" / "synthetic"
TABLES = ["production_records", "quality_inspections", "cutting_operations", "sewing_line_output",
          "inventory_transactions", "machine_maintenance", "customer_orders", "supplier_records",
          "employee_roles", "machine_master"]
INDEXES = ["production_records(production_date,line_id)", "production_records(order_id)",
           "quality_inspections(order_id)", "cutting_operations(order_id)", "sewing_line_output(line_id,operation_date)",
           "inventory_transactions(item_name,transaction_date)", "machine_maintenance(maintenance_status)"]
config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
if config.DB_PATH.exists():
    config.DB_PATH.unlink()
con = sqlite3.connect(config.DB_PATH)
report = ["# Database load report", f"db={config.DB_PATH.name}"]
for t in TABLES:
    df = pd.read_csv(SRC / f"{t}.csv")
    df.to_sql(t, con, index=False)
    report.append(f"- {t}: {len(df)} rows loaded")
for i, ix in enumerate(INDEXES):
    tbl, cols = ix.split("(")
    con.execute(f"CREATE INDEX idx_{i} ON {tbl}({cols}")
con.commit(); con.close()
(config.DATA_DIR / "reports" / "database_load_report.md").write_text("\n".join(report))
print("\n".join(report))
