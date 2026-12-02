# Architecture
```mermaid
flowchart LR
  U[User + token] --> A[Framework layer]
  subgraph A[Orchestration - one of three]
    L[LangGraph StateGraph] ; C[CrewAI dynamic crew] ; G[Agno Team]
  end
  A -->|input guard / rate limit| S[shared.security]
  A -->|MCP stdio, token in env| M[Shared MCP server]
  M --> O[OpsService: RBAC + validation + audit]
  O --> Q[(SQLite: ops tables)]
  O --> V[(Qdrant: SOP/policy chunks, ACL in filter)]
  A -->|output guard: numbers + citations| R[Answer + sources + trace]
```
```mermaid
flowchart TD
  s((start)) --> auth[authenticate] --> ig[input_guard]
  ig -->|blocked| fin[finalize]
  ig --> rt[route] -->|clarify| fin
  rt --> ga[gather via MCP]
  ga -->|tool_failure & retries<2| br[bump_retry] --> ga
  ga --> ve[verify_evidence] --> sy[synthesize] --> og[output_guard] --> fin --> e((end))
```
Data split: SOP/policy/manual -> RAG (Qdrant). Operational tables -> SQL tools. Images -> out of scope (optional CV).
