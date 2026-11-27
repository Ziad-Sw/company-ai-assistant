"""
اختبار restart simulation للـHITL على Supabase الحقيقية (LLM و/models متعمولهم patch).

الفكرة: الـMemorySaver القديم كان بيضيّع أي pending approval مع restart. دلوقتي
الـAsyncPostgresSaver بيحفظ الـcheckpoint في Postgres، فلازم نتأكد إن ده شغال فعلاً:

  phase 1: TestClient(app) → /chat لسؤال تذكرة → approval_required → conversation_id.
           الخروج من الـwith بيقفل الـpool (زي restart). بنأكد إن الـgraph اتقفل وإن
           صف checkpoint موجود في Postgres (الحالة اتحفظت مش في الذاكرة).
  phase 2: TestClient(app) جديد (lifespan جديد = pool + graph جداد) → /approve →
           التذكرة + audit + الرسالة. ده اللي بيثبت إن الحالة جاية من Postgres.

التشغيل (من فولدر backend/، والـvenv مفعّلة):
    python -m scripts.test_checkpointer_restart

محتاج migration 007 (checkpoint tables). exit: 0 نجاح، 1 فشل، 2 متطلبات مش جاهزة.
"""

import json
import re
import sys
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from dotenv import load_dotenv
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db.session import get_session_factory
from scripts._test_cleanup import delete_checkpoints
from scripts.demo_auth import login_all

TEST_MODEL = "test/model:free"
MESSAGE = "محتاج أعمل تذكرة IT للابتوب بتاعي"
RUN_MARKER = uuid4().hex[:8]
TICKET_ID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

created_conversation_ids: list[str] = []


def checkpoints_table_exists() -> bool:
    with get_session_factory().begin() as session:
        return session.execute(
            text(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name = 'checkpoints'"
            )
        ).scalar_one_or_none() is not None


def checkpoint_count(thread_id: str) -> int:
    with get_session_factory().begin() as session:
        return session.execute(
            text("SELECT count(*) FROM public.checkpoints WHERE thread_id = :thread_id"),
            {"thread_id": thread_id},
        ).scalar_one()


def tickets_for_marker(employee_id: str, marker: str) -> list[dict]:
    with get_session_factory().begin() as session:
        return list(
            session.execute(
                text(
                    "SELECT id FROM public.it_tickets "
                    "WHERE employee_id = :employee_id AND subject LIKE :pattern"
                ),
                {"employee_id": employee_id, "pattern": f"%{marker}%"},
            ).mappings()
        )


def audit_for_ticket(ticket_id: str) -> list[dict]:
    with get_session_factory().begin() as session:
        return list(
            session.execute(
                text(
                    "SELECT action, target_type FROM public.audit_logs "
                    "WHERE target_id = :ticket_id"
                ),
                {"ticket_id": ticket_id},
            ).mappings()
        )


def parse_sse(body: str) -> list[tuple[str, dict]]:
    events = []
    for block in body.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((fields["event"], json.loads(fields["data"])))
    return events


def cleanup(marker: str) -> None:
    with get_session_factory().begin() as session:
        session.execute(
            text(
                "DELETE FROM public.audit_logs WHERE target_type = 'it_ticket' AND target_id IN ("
                "SELECT id FROM public.it_tickets WHERE subject LIKE :pattern)"
            ),
            {"pattern": f"%{marker}%"},
        )
        session.execute(
            text("DELETE FROM public.it_tickets WHERE subject LIKE :pattern"),
            {"pattern": f"%{marker}%"},
        )
        for conversation_id in created_conversation_ids:
            session.execute(
                text("DELETE FROM public.conversations WHERE id = :id"), {"id": conversation_id}
            )
    for conversation_id in created_conversation_ids:
        delete_checkpoints(conversation_id)


def run_phase_one(client: TestClient, token: str, marker: str) -> tuple[str, str] | None:
    """pending interrupt + تأكيد إن الـcheckpoint اتحفظ في Postgres (مش في الذاكرة)."""
    employee_id = client.get("/me", headers={"Authorization": f"Bearer {token}"}).json()["user_id"]
    print(f"sales employee_id={employee_id}")

    response = client.post(
        "/chat",
        json={"message": f"{MESSAGE} {marker}", "model": TEST_MODEL},
        headers={"Authorization": f"Bearer {token}"},
    )
    if response.status_code != 200:
        print(f"  /chat status={response.status_code} | {response.text}")
        return None
    conversation_id = response.headers.get("x-conversation-id")
    if conversation_id:
        created_conversation_ids.append(conversation_id)

    events = parse_sse(response.text)
    print(f"  phase1 events: {[(name, payload.get('tool')) for name, payload in events]}")
    if len(events) != 1 or events[0][0] != "approval_required":
        print("  المتوقع event واحد approval_required")
        return None
    if not conversation_id:
        print("  X-Conversation-Id ناقص")
        return None
    if tickets_for_marker(employee_id, marker):
        print("  تذكرة اتعملت قبل الموافقة")
        return None
    rows = checkpoint_count(conversation_id)
    print(f"  checkpoints في Postgres: {rows} (متوقع > 0)")
    if rows <= 0:
        return None
    return conversation_id, employee_id


def run_phase_two(
    client: TestClient, token: str, conversation_id: str, employee_id: str, marker: str
) -> bool:
    """/approve على pool + graph جداد — لازم يلاقي الـpending من Postgres ويستأنفه."""
    decision = client.post(
        f"/chat/{conversation_id}/approve",
        json={"approved": True},
        headers={"Authorization": f"Bearer {token}"},
    )
    print(f"  phase2 /approve status={decision.status_code}")
    if decision.status_code != 200:
        print(f"  {decision.text}")
        return False
    body = decision.json()
    match = TICKET_ID_RE.search(body.get("message", ""))
    tickets = tickets_for_marker(employee_id, marker)
    audit = audit_for_ticket(match.group(0)) if match else []
    print(f"  تذاكر: {len(tickets)} | audit: {[(a['action'], a['target_type']) for a in audit]}")
    if not (match and len(tickets) == 1 and len(audit) == 1):
        return False
    messages = client.get(
        f"/conversations/{conversation_id}", headers={"Authorization": f"Bearer {token}"}
    ).json()["messages"]
    print(f"  الرسايل: {[m['role'] for m in messages]}")
    return [m["role"] for m in messages] == ["user", "assistant"]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv()
    if not checkpoints_table_exists():
        print(
            "المتطلبات مش جاهزة:\n  - جدول checkpoints مش موجود — "
            "طبّق migrations/007_langgraph_checkpoints.sql"
        )
        sys.exit(2)
    try:
        tokens = login_all(("sales",))
    except RuntimeError as exc:
        print("المتطلبات مش جاهزة:\n  - " + str(exc))
        sys.exit(2)

    from app.main import app
    from app.agent.graph import is_checkpointer_open

    token = tokens["sales"]
    marker = f"restart-{RUN_MARKER}"
    free_models = AsyncMock(
        return_value=[{"id": TEST_MODEL, "name": "Test model", "context_length": 4096}]
    )
    passed = False
    conversation_id: str | None = None
    employee_id: str | None = None

    try:
        with patch("app.api.chat.fetch_free_models_or_502", new=free_models), patch(
            "app.agent.nodes.complete_chat", new=AsyncMock(return_value="none")
        ):
            # ── phase 1: pending interrupt ثم إغلاق الـpool (restart) ──
            with TestClient(app) as client:
                result = run_phase_one(client, token, marker)
                if result is not None:
                    conversation_id, employee_id = result

            print(f"  checkpointer مفتوح بعد phase 1؟ {is_checkpointer_open()} (متوقع False)")
            if conversation_id is None or employee_id is None or is_checkpointer_open():
                return

            # ── phase 2: pool + graph جداد، /approve من الـcheckpoint ──
            with TestClient(app) as client:
                print(f"  checkpointer مفتوح في phase 2؟ {is_checkpointer_open()} (متوقع True)")
                if not is_checkpointer_open():
                    return
                passed = run_phase_two(client, token, conversation_id, employee_id, marker)
    finally:
        cleanup(marker)

    print("\n→ PASS" if passed else "\n→ FAIL")
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
