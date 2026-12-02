"""Deterministic synthetic data for a FICTIONAL garment factory.

Every row carries source_type='synthetic'. Referential integrity:
  customer_orders.order_id  <- production_records.order_id / quality / cutting
  sewing_line_output is aggregated from production_records (same line/date)
  customer_orders.completed_quantity = SUM(production_records.completed_quantity)
Edge cases are injected on purpose (see EDGE_CASES at the bottom).

Run:  python scripts/generate_synthetic_data.py [--seed 42] [--out data/raw/synthetic]
"""
from __future__ import annotations
import argparse, random, sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shared import config  # noqa: E402

LINES = [f"L{i:02d}" for i in range(1, 7)]
STYLES = {  # style_id -> description (documented in data dictionary)
    "ST-101": "Basic crew-neck T-shirt", "ST-102": "Polo shirt", "ST-103": "Denim jeans 5-pocket",
    "ST-104": "Chino trousers", "ST-105": "Hooded sweatshirt", "ST-106": "Formal shirt",
    "ST-107": "Kids pyjama set", "ST-108": "Track pants",
}
CUSTOMERS = ["CUST-A", "CUST-B", "CUST-C", "CUST-D", "CUST-E"]
DEFECTS = ["broken stitch", "skipped stitch", "open seam", "oil stain", "shade variation",
           "puckering", "wrong measurement", "loose thread", "missing label"]
ITEMS = [  # item, unit, reorder_level, daily_use
    ("Cotton jersey fabric", "meter", 1500, 420), ("Denim fabric", "meter", 1200, 300),
    ("Poly-cotton twill", "meter", 1000, 250), ("Sewing thread - white", "cone", 200, 40),
    ("Sewing thread - navy", "cone", 150, 28), ("Zipper 18cm", "piece", 3000, 600),
    ("Buttons 4-hole", "piece", 8000, 1500), ("Main label", "piece", 6000, 1100),
    ("Polybag", "piece", 5000, 900), ("Carton box", "piece", 600, 110),
]
SUPPLIER_ITEMS = ["Cotton jersey fabric", "Denim fabric", "Poly-cotton twill", "Sewing thread",
                  "Zippers", "Buttons", "Labels", "Packing material", "Machine spares", "Needle supply"]
MACHINE_TYPES = ["Single needle lockstitch", "Overlock 4-thread", "Flatlock", "Buttonhole", "Bartack", "Fusing press"]


def workdays(start: date, end: date):
    d = start
    while d <= end:
        if d.weekday() != 6:  # Sunday off
            yield d
        d += timedelta(days=1)


def main(seed: int, out: Path) -> None:
    rng = random.Random(seed)
    as_of = date.fromisoformat(config.AS_OF_DATE)
    start = as_of - timedelta(days=25)
    days = list(workdays(start, as_of))
    out.mkdir(parents=True, exist_ok=True)

    # ---------- orders (5 per line, the later ones will be unfinished) ----------
    orders, line_queue = [], {l: [] for l in LINES}
    n = 1001
    for li, line in enumerate(LINES):
        for k in range(5):
            qty = rng.randrange(3000, 8200, 100)
            due = start + timedelta(days=6 * (k + 1) + rng.randint(-2, 4))
            if k == 4:
                due = as_of + timedelta(days=rng.randint(5, 20))  # future orders
            o = dict(order_id=f"ORD-{n}", customer_code=rng.choice(CUSTOMERS),
                     style_id=rng.choice(list(STYLES)), order_quantity=qty, due_date=due.isoformat(),
                     line_id=line)
            orders.append(o); line_queue[line].append(o); n += 1

    # ---------- maintenance first (drives downtime) ----------
    machines = [(f"M-{li}{mi:02d}", f"{rng.choice(MACHINE_TYPES)} #{mi}", line)
                for li, line in enumerate(LINES, start=1) for mi in range(1, 7)]
    issues = ["needle breakage", "motor overheating", "tension fault", "feed dog wear",
              "oil leakage", "pedal sensor failure", "bobbin case jam", "belt slipping"]
    maint, downtime = [], {}
    for t in range(1, 41):
        mid, mname, line = rng.choice(machines)
        d = rng.choice(days)
        rep = datetime(d.year, d.month, d.day, rng.randint(7, 15), rng.choice([0, 15, 30, 45]))
        dt = rng.choice([20, 35, 45, 60, 90, 120, 180, 240])
        if d >= as_of - timedelta(days=3) and rng.random() < 0.6:
            status, res = rng.choice(["OPEN", "IN_PROGRESS"]), None
        else:
            status, res = "RESOLVED", rep + timedelta(minutes=dt)
        maint.append(dict(ticket_id=f"MT-{2000+t}", machine_id=mid, machine_name=mname, line_id=line,
                          issue_reported=rng.choice(issues), reported_at=rep.isoformat(sep=" "),
                          downtime_minutes=dt, maintenance_status=status,
                          resolved_at=res.isoformat(sep=" ") if res else None, source_type="synthetic"))
        downtime[(line, d.isoformat())] = downtime.get((line, d.isoformat()), 0) + dt
    # edge case: one RESOLVED ticket with a missing resolved_at (data-quality test)
    for m in maint:
        if m["maintenance_status"] == "RESOLVED":
            m["resolved_at"] = None; break

    # ---------- production (line x date x shift) ----------
    prod, remaining = [], {o["order_id"]: o["order_quantity"] for o in orders}
    done = {o["order_id"]: 0 for o in orders}
    ptr = {l: 0 for l in LINES}
    rid = 1
    for d in days:
        for line in LINES:
            dt_min = downtime.get((line, d.isoformat()), 0)
            for shift in ("A", "B"):
                q = line_queue[line]
                while ptr[line] < len(q) and remaining[q[ptr[line]]["order_id"]] <= 0:
                    ptr[line] += 1
                if ptr[line] >= len(q):
                    continue
                o = q[ptr[line]]
                target = rng.randrange(420, 621, 10)
                eff = rng.uniform(0.74, 1.04) * max(0.35, 1 - dt_min / 900)
                actual = int(target * eff)
                completed = max(0, actual - rng.randint(0, 12))
                completed = min(completed, remaining[o["order_id"]])
                remaining[o["order_id"]] -= completed; done[o["order_id"]] += completed
                prod.append(dict(record_id=f"PR-{rid:05d}", production_date=d.isoformat(), shift=shift,
                                 line_id=line, order_id=o["order_id"], style_id=o["style_id"],
                                 target_quantity=target, actual_quantity=actual,
                                 completed_quantity=completed, source_type="synthetic"))
                rid += 1
    production = pd.DataFrame(prod)

    # ---------- sewing (aggregated from production: same line/date) ----------
    g = production.groupby(["production_date", "line_id"]).agg(
        order_id=("order_id", "last"), target_output=("target_quantity", "sum"),
        actual_output=("actual_quantity", "sum")).reset_index()
    sew = []
    for i, r in enumerate(g.itertuples(index=False), start=1):
        dt_min = min(downtime.get((r.line_id, r.production_date), 0), 900)
        sew.append(dict(record_id=f"SW-{i:05d}", operation_date=r.production_date, line_id=r.line_id,
                        order_id=r.order_id, target_output=r.target_output, actual_output=r.actual_output,
                        working_minutes=900 - dt_min, downtime_minutes=dt_min,
                        efficiency_percent=round(100 * r.actual_output / r.target_output, 1),
                        source_type="synthetic"))
    sewing = pd.DataFrame(sew)

    # ---------- orders table with completed/status ----------
    od = []
    for o in orders:
        c = done[o["order_id"]]
        if c >= o["order_quantity"]: status = "COMPLETED"
        elif date.fromisoformat(o["due_date"]) < as_of: status = "DELAYED"   # incomplete and past due
        elif c == 0: status = "NOT_STARTED"
        else: status = "IN_PROGRESS"
        od.append(dict(order_id=o["order_id"], customer_code=o["customer_code"], style_id=o["style_id"],
                       order_quantity=o["order_quantity"], due_date=o["due_date"], completed_quantity=c,
                       order_status=status, source_type="synthetic"))
    orders_df = pd.DataFrame(od)

    # ---------- cutting + quality (for orders that have production) ----------
    cut, qual, cid, qid = [], [], 1, 1
    for d in days:
        today = production[production.production_date == d.isoformat()]
        for oid in today.order_id.unique():
            sty = today[today.order_id == oid].style_id.iloc[0]
            planned = int(today[today.order_id == oid].target_quantity.sum() * rng.uniform(1.02, 1.08))
            actual = int(planned * rng.uniform(0.96, 1.01))
            rej = int(actual * rng.uniform(0.002, 0.02))
            cut.append(dict(operation_id=f"CT-{cid:05d}", operation_date=d.isoformat(), order_id=oid,
                            style_id=sty, planned_cut_quantity=planned, actual_cut_quantity=actual,
                            rejected_cut_quantity=rej, wastage_quantity=round(actual * rng.uniform(0.008, 0.035), 1),
                            source_type="synthetic")); cid += 1
            if rng.random() < 0.55:
                insp = rng.randrange(100, 401, 10)
                rate = rng.choice([0.005, 0.01, 0.02, 0.03, 0.05, 0.08])
                rej_q = int(insp * rate); rew = int(insp * rng.uniform(0.01, 0.06))
                qual.append(dict(inspection_id=f"QI-{qid:05d}", inspection_date=d.isoformat(), order_id=oid,
                                 style_id=sty, inspected_quantity=insp, accepted_quantity=insp - rej_q - rew,
                                 rejected_quantity=rej_q, rework_quantity=rew,
                                 defect_type=rng.choice(DEFECTS) if (rej_q + rew) else "none",
                                 # No approved acceptance threshold exists => never invent PASS/FAIL.
                                 inspection_result="REVIEW_REQUIRED", inspection_rule_version="none-approved",
                                 inspector_role="quality_inspector", source_type="synthetic")); qid += 1
    cutting, quality = pd.DataFrame(cut), pd.DataFrame(qual)
    # edge case: one inspection row with missing defect_type
    quality.loc[quality.index[7], "defect_type"] = None

    # ---------- inventory (10 items x last 20 working days) ----------
    inv, tid = [], 1
    for item, unit, reorder, use in ITEMS:
        stock = int(reorder * rng.uniform(1.6, 3.0))
        for d in days[-20:]:
            consumed = int(use * rng.uniform(0.7, 1.2))
            received = rng.choice([0, 0, 0, int(use * rng.uniform(2, 5))])
            opening = stock; closing = opening + received - consumed
            if closing < 0: closing = 0; consumed = opening + received
            inv.append(dict(transaction_id=f"IT-{tid:05d}", transaction_date=d.isoformat(), item_name=item,
                            opening_quantity=opening, received_quantity=received, consumed_quantity=consumed,
                            closing_quantity=closing, unit=unit, reorder_level=reorder, source_type="synthetic"))
            stock = closing; tid += 1
    inventory = pd.DataFrame(inv)
    # edge case: force two items below reorder level at the end
    for item in ("Zipper 18cm", "Denim fabric"):
        idx = inventory[inventory.item_name == item].index[-1]
        low = int(inventory.loc[idx, "reorder_level"] * 0.55)
        inventory.loc[idx, "closing_quantity"] = low
        inventory.loc[idx, "consumed_quantity"] = max(0, inventory.loc[idx, "opening_quantity"]
                                                       + inventory.loc[idx, "received_quantity"] - low)

    # ---------- suppliers ----------
    sup = []
    for i, what in enumerate(SUPPLIER_ITEMS, start=1):
        sup.append(dict(supplier_id=f"SUP-{i:03d}", supplier_name_or_code=f"SUPPLIER-{chr(64+i)}",
                        material_or_service=what, lead_time_days=rng.choice([5, 7, 10, 14, 21]),
                        delivery_status=rng.choice(["ON_TIME", "ON_TIME", "ON_TIME", "DELAYED", "PARTIAL"]),
                        source_type="synthetic"))
    suppliers = pd.DataFrame(sup)

    # ---------- roles (fictional test IDs only; no personal data) ----------
    roles = pd.DataFrame([
        ("u_operator01", "operator", "production", "operator_profile"),
        ("u_quality01", "quality_inspector", "quality", "quality_profile"),
        ("u_inventory01", "inventory_controller", "inventory", "inventory_profile"),
        ("u_maint01", "maintenance_engineer", "maintenance", "maintenance_profile"),
        ("u_manager01", "production_manager", "production", "manager_profile"),
        ("u_admin01", "administrator", "it", "admin_profile"),
    ], columns=["user_id", "role", "department", "permission_profile"])
    roles["source_type"] = "synthetic"

    machines_df = pd.DataFrame(machines, columns=["machine_id", "machine_name", "line_id"])
    machines_df["source_type"] = "synthetic"

    files = dict(production_records=production, quality_inspections=quality, cutting_operations=cutting,
                 sewing_line_output=sewing, inventory_transactions=inventory,
                 machine_maintenance=pd.DataFrame(maint), customer_orders=orders_df,
                 supplier_records=suppliers, employee_roles=roles, machine_master=machines_df)
    for name, df in files.items():
        df.to_csv(out / f"{name}.csv", index=False)
        print(f"{name:24s} {len(df):5d} rows")
    print(f"as_of={config.AS_OF_DATE} seed={seed} -> {out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=config.RANDOM_SEED)
    ap.add_argument("--out", type=Path, default=config.DATA_DIR / "raw" / "synthetic")
    a = ap.parse_args()
    main(a.seed, a.out)
