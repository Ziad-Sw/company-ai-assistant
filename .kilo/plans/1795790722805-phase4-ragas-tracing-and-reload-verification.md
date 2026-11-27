# Phase 4 — Reload-traceback verification + real RAGAS + LangSmith tracing

> Task type: backend/eval only. No frontend skills. Run **clean-code** + **test** skills on the RAGAS harness.
> Plan status: implementation-ready. Part A outcome is empirical (decision tree below); everything else is deterministic.

## Context — where the previous task stopped

A prior model did **not finish** this task. Verified current state:

- **Part A (uvicorn `--reload` traceback):** NOT started. `backend/app/main.py:24-25` sets
  `asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())` at **module import time**
  (guarded by `if sys.platform == "win32"`), not inside `lifespan`. This is exactly the spot the task
  warns could be a real bug from the checkpointer/event-loop work.
- **Part B RAGAS:** Harness exists (`backend/scripts/evaluate_ragas.py`, 237 lines), references exist
  (`backend/eval/ragas_references.json`, 3 cases: PP-01/PP-03/CI-01), `ragas==0.4.4` already in
  `requirements.txt`. **But the only recorded run failed** — `backend/eval/ragas_results.json` shows 1
  question, all four metrics `null`, `openrouter_calls_used: 0`. Configured model
  `google/gemma-4-31b-it:free` (`evaluate_ragas.py:57-58`) is not a valid OpenRouter model, so
  generation/judge never produced output. **No real RAGAS numbers exist.**
- **Part B Tracing:** `docs/Evaluation.md §3` *names* LangSmith, but `Tech-Stack.md §7` still says
  "يتحدد لاحقاً" (unresolved contradiction). `backend/app/agent/graph.py` has **no** tracing wiring. No
  key in `.env`. No walkthrough done.
- `langsmith==0.14.17` is already installed (transitive via langgraph) — no new tracing dependency needed.

## Decisions (resolved)

1. **Tracing provider = LangSmith** (user will add `LANGSMITH_API_KEY` to `backend/.env`). Lowest friction:
   already installed, native LangGraph integration via env vars + callback.
2. **RAGAS scope = the 3 reference-backed cases** (PP-01, PP-03, CI-01) for all four metrics. Only these
   have ground-truth references, which `context_precision`/`context_recall` require. Report real numbers
   from the subset; **do not** run the full 34 in this session (cost, see below).
3. **Part A is a verification, not a predetermined fix** — follow the decision tree; fix only if the
   verbatim traceback proves it is a real bug.

## OpenRouter quota reality (drives RAGAS scoping)

- Free tier: 50 requests/day. RAGAS LLM-judge cost ≈ 4–9 OpenRouter calls/question + 1 generation call.
- 3-question subset ≈ 15–30 calls → safe within budget. Full 34 ≈ 150–300 calls → **exceeds daily limit**.
- Embeddings for the judge use Gemini (`gemini-embedding-001`) — free, does **not** count against OpenRouter.
- Therefore: run subset now, report `used_before/after/delta` from the script, and document the full-set
  extrapolation **without** spending it.

---

## Part A — Verify the `uvicorn --reload` traceback (do first)

1. **Check for stray listeners before starting anything** (pattern from last task):
   - `Get-NetTCPConnection -LocalPort 3000,8000 -State Listen` (or `netstat -ano | findstr :3000` /`:8000`).
   - If a stale `node`/`uvicorn`/`python` is serving old code on 3000/8000, **note it** and start a fresh
     instance on a free port instead of reusing it silently. Record PIDs/ports in the report.
2. **Capture the verbatim traceback:** from `backend/` with venv active run
   `uvicorn app.main:app --reload --host 127.0.0.1 --port 8000`, let the reload subprocess fully start,
   and copy the **exact** stdout/stderr lines (not a paraphrase). Then stop it cleanly (Ctrl+C).
3. **Decide (quote evidence):**
   - **Benign** if it is a WatchFiles/reloader message (e.g. `WatchFiles detected changes`,
     `Reloading...`, `Started reloader process`, a non-fatal `DeprecationWarning` that does not abort
     startup and the app still serves `GET /models` → 200). Quote the exact line(s) proving startup
     succeeded and the server responded.
   - **Real bug** if the traceback aborts startup or shows an event-loop/psycopg error tied to the policy,
     e.g. `RuntimeError: There is no current event loop`, `RuntimeError ... ProactorEventLoop`,
     `psycopg ... no running event loop`, or the policy set at import time conflicting with uvicorn's loop
     setup. **Mechanism to state explicitly:** the policy is set at **import time** (module scope), while
     uvicorn `--reload` runs the app in a **re-exec'd subprocess** that imports `app.main` and *then*
     creates/uses the loop — if any loop is created before line 25 runs, or uvicorn's loop choice fights the
     policy, the import-time set is too late/too early. Contrast with setting it inside `lifespan`.
     - **Conditional fix (only if real):** move the policy application so it runs before any loop is created
       in the reload subprocess (e.g. keep the import-time guard but ensure nothing calls
       `asyncio.get_event_loop()`/creates a loop earlier; or set the policy at the very top of `app/main.py`
       before other imports that may touch asyncio), and/or document running with `--loop asyncio`.
       Re-run step 2 to confirm the traceback is gone and `/models` returns 200.
   - **Undecidable:** paste the verbatim traceback + best analysis and mark "needs human decision" — do not guess.
4. Confirm `GET /models` returns HTTP 200 on the fresh instance (proves the app actually served, not just
   that the reloader printed something).

**Part A deliverable:** verbatim traceback + benign/fixed/needs-human verdict, quoted evidence, and the
port-check result — all destined for `docs/PROGRESS.md`.

---

## Part B.1 — Real RAGAS evaluation

1. **Fix the model config in `evaluate_ragas.py`:** replace the invalid `google/gemma-4-31b-it:free`
   (lines 57-58) with a **currently available** free text model. Query
   `https://openrouter.ai/api/v1/models` (or reuse the app's `GET /models` logic in `app/api/models.py`)
   and pick a live `:free` text model for `GEN_MODEL` and a separate live `:free` model for `JUDGE_MODEL`.
   Keep gen ≠ judge if both available, to spread load.
2. **Keep the existing methodology** (it is sound): `build_graph(None)` + `astream`, `decide_category`
   patched to the dataset's expected category (isolates RAG quality from routing), captures
   question/generated answer/retrieved contexts/reference. Keep the 429 `retry_async` backoff.
3. **Run the subset first:** `python -m scripts.evaluate_ragas --limit 3` (PP-01/PP-03/CI-01). The script
   already prints `used BEFORE/AFTER/delta`. **Report the per-question cost and total delta before any
   larger run.** If the 3-case run already risks the daily cap (delta high / 429s), stop and report.
4. **Capture real numbers** for faithfulness, answer_relevancy, context_precision, context_recall into
   `backend/eval/ragas_results.json` (script already writes this shape). A metric may legitimately be
   `null` only if it errored — record the error string; do not leave silent nulls.
5. **Extend `docs/Evaluation.md`** (keep §1 retrieval metrics intact; the file already has a §2 RAGAS
   stub and §3 tracing stub — replace the "not completed" language with the real subset numbers and actual
   cost: requests used vs 50/day budget, and the full-set extrapolation). Same before/after table format.
6. **Skills:** run **clean-code** then **test** on `evaluate_ragas.py` (and any touched eval code) before
   presenting. Fix findings (e.g. hardcoded absolute `D:\...` paths at lines 33/52 → make relative to the
   repo/`__file__`; narrow the broad `except Exception`).

---

## Part B.2 — LangSmith tracing

1. **Resolve Tech-Stack §7:** change the "Langfuse أو LangSmith … (يتحدد لاحقاً)" row to **LangSmith**
   with a one-line reason (already installed; native LangGraph integration; free 5k traces/month).
2. **Wire tracing into the graph (no new dependency):**
   - Add `LANGSMITH_TRACING=true`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT` to `backend/.env`
     (and placeholders in `.env.example`). `langsmith` is already installed.
   - LangSmith auto-instruments LangGraph runs when those env vars are set; verify a full turn
     (load_history → rewrite_question → decide_category → check_permission → select_action →
     retrieve → self_check → respond, **and** the `tool_gate` interrupt path) produces a trace with each
     node/step visible. If auto-instrumentation does not surface nodes, pass a
     `langsmith` callback explicitly via the graph `config={"callbacks":[...]}` in `app/api/chat.py`.
   - Keep it **conditional/off by default** (only active when env vars present) so dev/test runs and the
     eval harness are unaffected.
3. **Sensitive-data check (llm-security skill — sensitive-disclosure guidance):**
   - Confirm trace payloads contain only fake company data + the question/answer/contexts.
   - Verify **no** real auth tokens / `Authorization` headers / Supabase keys / `DATABASE_URL` / user PII
     leak into spans. The graph state carries `user_id` (a UUID) and `role` — confirm this is acceptable
     (fake data) and that no JWT or secret is placed in state/logs. Note the finding.
4. **Manual walkthrough (required — not just import):** start backend (fresh instance, port-checked),
   trigger a real conversation turn through `/chat` (use a demo account from `docs/demo-accounts.md`),
   then open the LangSmith dashboard and **report what was actually seen**: the trace for that run, the
   individual steps/nodes, and (if triggered) the HITL interrupt span. Paste concrete observations.
5. Update `docs/Evaluation.md §3` tracing subsection with the walkthrough result (replace "pending a key").

---

## Final docs

Update `docs/PROGRESS.md` with a new dated entry (append, do not replace) covering:
- Part A: benign vs fixed + the verbatim traceback + port-check result.
- RAGAS: the four metrics (subset), actual OpenRouter requests used vs 50/day budget, model names used.
- Tracing: LangSmith chosen + why, wiring summary, sensitive-data finding, manual walkthrough result.

## Risks / watch-outs

- **Quota:** RAGAS judge burns OpenRouter requests; if the free models 429 (shared pool), the run may
  produce nulls again — report honestly, do not fabricate. Retry/backoff already present.
- **Reference coverage:** only 3 cases have references → context precision/recall are subset-only by design.
- **Reload subprocess (Part A):** the verdict depends on the live traceback; the fix is conditional.
- **Tracing key absence:** if the key is not yet in `.env`, wiring + Tech-Stack §7 can be completed but the
  dashboard walkthrough stays pending — flag it, don't fake it.
- **Windows event-loop shim** remains platform glue; do not remove it as part of this task.

## Validation checklist

- [ ] Part A: verbatim traceback captured; benign/fixed verdict with quoted evidence; `/models` → 200; port check done.
- [ ] `evaluate_ragas.py` runs on 3 cases with a valid free model; `ragas_results.json` has real (non-null) scores or recorded errors.
- [ ] `docs/Evaluation.md` §2 shows real subset numbers + actual request delta vs budget; §1 intact.
- [ ] `Tech-Stack.md §7` names LangSmith + reason; `.env.example` has the three LANGSMITH_* placeholders.
- [ ] A real `/chat` turn produces a visible LangSmith trace; walkthrough observations recorded; no secrets/PII in spans.
- [ ] clean-code + test skills run on the RAGAS harness; findings addressed.
- [ ] `docs/PROGRESS.md` updated with all four required items.

## Explicitly out of scope

- Single-active-version guarantee, HITL mechanism, query rewriting, employee management.
- Phase 5 (deployment, guardrails, README, CI).
- Frontend changes of any kind.

## Note on execution

This plan requires source edits and mutating commands (running uvicorn, the eval script, editing
`.env`/code/docs). The current agent is **plan mode** and cannot implement — switch to an
implementation-capable agent to execute.