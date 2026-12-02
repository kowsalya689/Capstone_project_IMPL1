# Review of the five uploaded documents (as a senior agentic-AI engineer)

Verdict: the documents are strong prompts (good security posture, honest-data rules, fair-comparison idea). They are
**not wrong in domain**, but they have gaps and contradictions that would cost you time. Fix list, most important first.

## Must fix
1. **No shared-code location.** 01-03 say "build in implementations/0X/", but the MCP server, SQL repository, RAG service and
   guardrails are shared. Define `shared/`, `mcp_server/`, `scripts/`, `data/` (done in this project).
2. **Inconsistent script names.** 00: `validate_datasets.py`, `map_public_data.py`, `ingest_documents.py`; 01: `validate_data.py`, `prepare_datasets.py`. Pick one set.
3. **Nothing creates the SOP/policy/manual documents.** RAG needs them; 00 only ingests them. Add a generation step and a
   catalog with `acl_roles` (done: `generate_documents.py`, `document_catalog.csv`) including one poisoned document for the prompt-injection test.
4. **Quality-result contradiction.** 00: use `REVIEW_REQUIRED` when no approved threshold exists. 01: "define thresholds explicitly". Follow 00
   (never invent PASS/FAIL); add an approved rule version only when a domain expert provides one.
5. **MCP tool list (8 tools) cannot answer the cross-department questions** it asks for (delayed orders, low stock, supplier status,
   line maintenance). Added 4 read-only tools.
6. **Caller identity over MCP is unspecified.** On stdio there are no headers. Inject a signed token into the server's environment; read the role from the DB. Never let the model pass a role.
7. **Dependency conflict not mentioned.** Agno 3.x needs `mcp>=2.1`, `langchain-mcp-adapters` needs `mcp<2`. Three venvs; run the MCP server under its own interpreter.
8. **No LLM / embedding decision.** Without one, nothing is reproducible. Add an offline deterministic mode (tests, CI) and a provider switch.

## Should fix
9. 02 and 03 are ~95% copies of 01. Keep ONE master document plus three short framework addenda, or they will drift.
10. 00's UCI link (`archive.ics.uci.edu/dataset/597/productivity`) could not be verified from my sandbox (network blocked). Treat as "manual download
    required"; that dataset only covers sewing/finishing team productivity, so orders, quality, inventory, maintenance stay synthetic.
11. Evaluation asks for recall@k/MRR but defines no labelled retrieval set. Define expected `source_id` per question.
12. "Practical usability" and "observability" have no rubric. Define 3-5 scored criteria before comparing.
13. 01 requires Streamlit; confirm your preference (you used FastAPI-only on another project).
14. LangSmith: specify what must be shown (a trace screenshot, a dataset, an evaluator), otherwise it is easy to claim it without evidence.
15. Add a "bounded cost" rule (max tool calls, max tokens per request) - only latency is mentioned.

## Fine as is
Role list, least-privilege/no-write tools, ACL before retrieval, treat retrieved text as untrusted, verify numbers against tool output, "never claim a test passed unless run".
