# System Architecture — Company AI Assistant

This diagram reflects the implemented request, auth, LangGraph agent, retrieval, and Human-in-the-Loop (HITL) interrupt flows described in [Tech-Stack.md](Tech-Stack.md) (§5 & §6).

```mermaid
flowchart TD
    User["Employee Browser (Next.js App Router, next-intl, Zustand)"]
    SupaAuth["Supabase Auth (Email/Password -> JWT)"]
    API["FastAPI Backend (Render / Uvicorn)"]
    JWT["JWT Verification (JWKS cache -> HS256 fallback) + profiles.role"]

    User -- "1. Sign in" --> SupaAuth
    SupaAuth -- "Access Token (JWT)" --> User
    User -- "2. POST /chat (Bearer JWT, SSE)" --> API
    User -- "POST /chat/{id}/approve" --> API
    API --> JWT

    subgraph Agent["LangGraph Agent (AsyncPostgresSaver Checkpointer)"]
        LoadHist["load_history"]
        Rewrite["rewrite_question (skipped if no history)"]
        DecideCat["decide_category (LLM routing)"]
        GenResp["general_response (role-aware capabilities)"]
        CheckPerm["check_permission (deterministic role vs category)"]
        Denied["Permission Denied (explicit reason)"]
        SelectAct["select_action (deterministic: tool vs RAG)"]
        ToolGate["tool_gate -> interrupt()"]
        ExecTool["Execute Tool + audit_logs (e.g. create_it_ticket)"]
        Retrieve["retrieve (pgvector top-k, active version only)"]
        SelfCheck["self_check (LLM only in 0.60-0.70 score band)"]
        Respond["respond (OpenRouter SSE stream)"]
    end

    JWT --> LoadHist
    LoadHist --> Rewrite
    Rewrite --> DecideCat
    DecideCat -- "general / off-topic" --> GenResp
    DecideCat -- "company topic" --> CheckPerm
    CheckPerm -- "unauthorized" --> Denied
    CheckPerm -- "authorized" --> SelectAct
    SelectAct -- "tool (requires_approval)" --> ToolGate
    ToolGate -- "SSE: approval_required" --> User
    User -- "POST /chat/{id}/approve {approved}" --> ToolGate
    ToolGate -- "approved: true" --> ExecTool
    ToolGate -- "approved: false" --> Denied
    SelectAct -- "RAG path" --> Retrieve
    Retrieve --> SelfCheck
    SelfCheck --> Respond

    PG[("Supabase Postgres + pgvector (RLS + single active doc version + LangGraph checkpoints)")]
    OR["OpenRouter Free Models (LLM + dynamic /models)"]
    Gem["Gemini Embeddings (gemini-embedding-001)"]
    LS["LangSmith (conditional tracing)"]

    Retrieve <--> PG
    ExecTool --> PG
    Agent -. "checkpoint state" .-> PG
    DecideCat -.-> OR
    Respond -.-> OR
    Retrieve -.-> Gem
    Agent -. "LANGSMITH_TRACING=true" .-> LS
```

## Key Architectural Guarantees

- **Dual-layer Authorization:** `check_permission` enforces role-to-category rules deterministically in Python before any retrieval or tool execution, backed by Postgres Row Level Security (RLS).
- **Single Active Document Version:** Enforced by both a partial unique index (`documents(doc_id) WHERE status = 'active'`) and a shared transactional `activate_document_version` helper.
- **Persistent HITL Interrupts:** `AsyncPostgresSaver` stores graph state and pending interrupts in Postgres, allowing `POST /chat/{conversation_id}/approve` to resume across worker restarts.
- **JWT Verification:** Verifies tokens via cached Supabase JWKS first, falling back to `HS256` (`SUPABASE_JWT_SECRET`) with `aud` and `iss` validation.
