"""Run the shared evaluation set against one implementation.
  python -m evaluation.run_eval langgraph|crewai|agno
Reports ACTUAL results only (written to data/reports/eval_<impl>.json/.csv)."""
import asyncio, csv, importlib, inspect, json, statistics, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shared import config
from shared.security import issue_token
from evaluation.eval_set import build_cases

MODULES = {"langgraph": "implementations.01_langgraph.graph", "crewai": "implementations.02_crewai.app", "agno": "implementations.03_agno.app"}


def main(impl: str):
    ask = importlib.import_module(MODULES[impl]).ask
    rows = []
    for c in build_cases():
        token = issue_token(c["user"]) if c["user"] != "bad-token" else "garbage.token"
        t0 = time.time()
        r = ask(token, c["q"])
        if inspect.isawaitable(r): r = asyncio.run(r)
        ans = r.get("answer", "")
        problems = []
        if r.get("status") != c["status"]: problems.append(f"status={r.get('status')} expected {c['status']}")
        problems += [f"missing '{h}'" for h in c.get("has", []) if h not in ans]
        for group in c.get("any_of", []):
            if not any(h.lower() in ans.lower() for h in group):
                problems.append(f"missing any of {group}")
        problems += [f"leaked '{h}'" for h in c.get("not_has", []) if h in ans]
        rows.append(dict(id=c["id"], cat=c["cat"], user=c["user"], passed=not problems, problems="; ".join(problems),
                         latency_ms=int((time.time() - t0) * 1000), status=r.get("status")))
        print(("PASS" if not problems else "FAIL"), c["id"], c["cat"], rows[-1]["latency_ms"], "ms", rows[-1]["problems"])
    out = config.DATA_DIR / "reports"
    (out / f"eval_{impl}.json").write_text(json.dumps(rows, indent=1))
    with open(out / f"eval_{impl}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    by = {}
    for r in rows: by.setdefault(r["cat"], []).append(r["passed"])
    print(f"\n== {impl}: {sum(r['passed'] for r in rows)}/{len(rows)} passed | " +
          " ".join(f"{k}:{sum(v)}/{len(v)}" for k, v in by.items()) +
          f" | median latency {int(statistics.median(r['latency_ms'] for r in rows))} ms")

if __name__ == "__main__":
    main(sys.argv[1])
