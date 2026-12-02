# LangGraph implementation notes (measured, not marketing)
* Explicit graph: authenticate -> input_guard -> route -> gather (MCP) -> verify -> synthesize -> output_guard -> finalize. Guardrails are nodes you can test and trace.
* Bounded retries on MCP transport failures; one MCP session per request.
* Offline composer writes the answer; **this implementation does not call an LLM yet** (the synthesize node is the extension point). Do not present its 26/26 as LLM quality.
* Observability: native LangSmith tracing + a dataset/experiment script. Most deterministic of the three.
