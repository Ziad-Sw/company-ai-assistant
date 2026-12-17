# Company AI Assistant

An end-to-end **Agentic AI** portfolio project built for **Reel Estate** (a fictional real estate company), demonstrating a production-shaped internal AI assistant with bilingual Arabic/English support, role-based access control, RAG, Human-in-the-Loop (HITL) approvals, evaluation, and tracing.

> **Live Demo:** `[https://company-ai-assistant-alpha.vercel.app]`
> **Demo Video:** `[https://drive.google.com/file/d/17dlQP_3p78tS10Or0TDvR8jvWvEyMBIZ/view?usp=drive_link]`

## Why This Exists

Employees waste time searching across scattered documents (payment plans, property listings, company/support policies) or asking colleagues. **Company AI Assistant** solves this with a single conversational interface that answers in the employee's language (Arabic or English), cites exact document sources, refuses out-of-scope or unauthorized queries transparently, and pauses for human approval before executing sensitive actions.

## What This System Demonstrates

- **Agentic Routing (LangGraph):** Standalone query rewriting, LLM-based category routing (`property_listings`, `payment_policies`, `company_info_support`, or `general`), deterministic action selection, and gray-zone `self_check` gating.
- **Permission-Aware Retrieval:** Deterministic role checks (`sales`, `hr`, `admin`) inside the LangGraph flow; Postgres Row Level Security (RLS) is a secondary layer for direct PostgREST/anon-key access (the backend connects as `postgres` and bypasses RLS).
- **Production-Shaped RAG:** Heading-aware chunking, `gemini-embedding-001` multilingual embeddings, `pgvector` similarity search with a relevance threshold (`0.60`), and a DB-enforced single-active-version guarantee per document.
- **Human-in-the-Loop (HITL) Approvals:** Tools marked `requires_approval` (such as `create_it_ticket`) trigger a LangGraph `interrupt()` backed by `AsyncPostgresSaver`, emitting an `approval_required` SSE event and resuming via `POST /chat/{conversation_id}/approve`.
- **Conversation Management:** Owner-scoped rename, pin/unpin, pinned-first history ordering, and atomic hard delete that also cleans up messages and LangGraph checkpoint state.
- **Admin Lifecycle Management:** Dedicated `/admin/documents` (upload, replace with atomic version swap, reprocess, deactivate, audit log) and `/admin/employees` (create, edit role, reset password, delete with last-Admin protection).
- **Evaluation & Observability:** Retrieval benchmarks (`hit@5 = 24/24`, `MRR = 1.000`, `precision@5 = 1.000` on the golden dataset), RAGAS quality evaluation (`faithfulness`, `answer_relevancy`, `context_precision`, `context_recall`), and optional LangSmith tracing.

## Tech Stack

- **Frontend:** Next.js (App Router), TypeScript, Tailwind CSS, Zustand, `next-intl` (EN/AR), `@supabase/supabase-js`
- **Backend:** FastAPI, Uvicorn, LangGraph (`AsyncPostgresSaver`), LangChain, SQLAlchemy + `psycopg`, OpenRouter (free-tier LLMs), Gemini Embeddings
- **Database & Auth:** Supabase (Hosted Postgres + `pgvector` + Supabase Auth JWT)
- **Deployment:** Vercel (Frontend) + Railway (Backend) + Supabase (Database/Auth)

See [docs/Tech-Stack.md](docs/Tech-Stack.md) for the full technical specification and [docs/Architecture.md](docs/Architecture.md) for the system architecture diagram.

## Local Setup

### Prerequisites
- Python 3.12+
- Node.js 20+
- A Supabase project with the schema migrations applied (`backend/app/db/migrations/`) and API keys for OpenRouter and Gemini.

### 1. Backend (`backend/`)
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Fill in SUPABASE_URL, SUPABASE_SERVICE_KEY, DATABASE_URL, GEMINI_API_KEY, OPENROUTER_API_KEY
```

Apply any pending database migrations (idempotent; records already-applied migrations in `public.app_migrations` and skips them):
```bash
python -m scripts.apply_migrations
```

Reset the documented demo accounts' conversations to a clean state (dry run by default; add `--confirm` to actually delete; run from `backend/`):
```bash
python -m scripts.reset_demo_conversations
python -m scripts.reset_demo_conversations --confirm
```

Start the API server:
- **Windows:** `python run.py` (enforces `SelectorEventLoop` required by `psycopg` async checkpointer)
- **Linux / macOS:** `uvicorn app.main:app --reload`

### 2. Frontend (`frontend/`)
```bash
cd frontend
npm install
cp .env.local.example .env.local
# Fill in NEXT_PUBLIC_SUPABASE_URL, NEXT_PUBLIC_SUPABASE_ANON_KEY, NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
npm run dev
```

Open `http://localhost:3000`. The login page offers the Sales demo account only (with auto-fill); the other demo accounts are documented in [docs/demo-accounts.md](docs/demo-accounts.md).

## Documentation

- [docs/PRD.md](docs/PRD.md) — Product requirements, roles, user flows, roadmap
- [docs/Tech-Stack.md](docs/Tech-Stack.md) — Technical architecture, endpoints, deployment decisions
- [docs/Architecture.md](docs/Architecture.md) — Mermaid system & LangGraph flow diagram
- [docs/Evaluation.md](docs/Evaluation.md) — Retrieval, RAGAS, and LangSmith evaluation results
- [docs/Design-System.md](docs/Design-System.md) — UI tokens and visual guidelines
