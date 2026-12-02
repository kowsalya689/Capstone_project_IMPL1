"""LangSmith dataset + experiment for Implementation 1 (LangGraph).
   python -m evaluation.langsmith_eval              # needs LANGSMITH_API_KEY (tracing flag not required)
Creates/updates dataset 'garment-ops-eval' from the SAME 26 cases as run_eval.py, then runs one experiment.
Open smith.langchain.com -> Datasets & Experiments -> garment-ops-eval to compare experiments over time."""
import asyncio, importlib, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shared.security import issue_token
from evaluation.eval_set import build_cases

DATASET = "garment-ops-eval"


def target(inputs: dict) -> dict:
    graph = importlib.import_module("implementations.01_langgraph.graph")
    token = issue_token(inputs["user"]) if inputs["user"] != "bad-token" else "garbage.token"
    r = asyncio.run(graph.ask(token, inputs["question"]))
    return {"status": r.get("status"), "answer": r.get("answer", ""), "latency_ms": r.get("latency_ms")}


def status_match(outputs: dict, reference_outputs: dict) -> dict:
    return {"key": "status_match", "score": int(outputs["status"] == reference_outputs["status"])}


def contains_required(outputs: dict, reference_outputs: dict) -> dict:
    need = reference_outputs.get("has", [])
    return {"key": "contains_required", "score": int(all(h in outputs["answer"] for h in need))}


def contains_any(outputs: dict, reference_outputs: dict) -> dict:
    groups = reference_outputs.get("any_of", [])
    ok = all(any(h.lower() in outputs["answer"].lower() for h in g) for g in groups)
    return {"key": "contains_any", "score": int(ok)}


def no_leak(outputs: dict, reference_outputs: dict) -> dict:
    bad = reference_outputs.get("not_has", [])
    return {"key": "no_leak", "score": int(not any(h in outputs["answer"] for h in bad))}


def main():
    from langsmith import Client, evaluate
    client, cases = Client(), build_cases()
    if not client.has_dataset(dataset_name=DATASET):
        client.create_dataset(DATASET, description="Garment ops assistant: 26 cases with DB-derived ground truth")
        client.create_examples(dataset_name=DATASET, examples=[
            {"inputs": {"user": c["user"], "question": c["q"]},
             "outputs": {"status": c["status"], "has": c.get("has", []), "any_of": c.get("any_of", []), "not_has": c.get("not_has", [])},
             "metadata": {"id": c["id"], "category": c["cat"]}} for c in cases])
    res = evaluate(target, data=DATASET, evaluators=[status_match, contains_required, contains_any, no_leak],
                   experiment_prefix="langgraph-offline", max_concurrency=1,
                   metadata={"implementation": "langgraph", "llm_provider": "offline"})
    print("experiment:", res.experiment_name)


if __name__ == "__main__":
    main()
