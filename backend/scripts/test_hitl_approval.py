"""
اختبار تكامل لمسار HITL (human-in-the-loop) على الداتابيز الحقيقية — من غير أي
نداء OpenRouter (الـLLM و/models متعمولهم patch).

طريقة التشغيل (من فولدر backend/، والـvenv مفعّلة):
    python -m scripts.test_hitl_approval

بيغطي:
  - /chat لسؤال إجراء → event واحد approval_required (tool + arguments)، والمحادثة
    بتتحفظ بسؤال الموظف من غير رد ولا تذكرة ولا audit.
  - /approve approved=true → التذكرة + سطر audit (create_it_ticket/it_ticket) في
    transaction واحدة، والرد بيتحفظ كرسالة assistant.
  - /approve approved=false → مفيش تذكرة ومفيش audit، ورسالة إلغاء بتتحفظ.
  - /approve تاني على نفس المحادثة → 409 (مفيش pending).
  - /approve موظف تاني على محادثة فيها pending → 404، مفيش تذكرة، والـpending
    بيفضل للمالك (اللي بيقدر يوافق بعده).
  - /approve على محادثة مش موجودة → 404.

محتاج migration 006 متطبّقة (جدول it_tickets + توسيع CHECK بتاع audit_logs).
الـexit code: 0 لو كله نجح، 1 لو أي حالة فشلت، 2 لو المتطلبات مش جاهزة.
"""

import json
import re
import sys
from collections.abc import Callable
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from dotenv import load_dotenv
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import text

from app.db.session import get_session_factory
from scripts._test_cleanup import delete_checkpoints
from scripts.demo_auth import login_all

TEST_MODEL = "test/model:free"
APPROVE_MESSAGE = "محتاج أعمل تذكرة IT للابتوب بتاعي"
CANCEL_MESSAGE = "محتاج أعمل تذكرة IT للطابعة"
RUN_MARKER = uuid4().hex[:8]
TICKET_ID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

created_conversation_ids: list[str] = []


def has_it_tickets_table() -> bool:
    with get_session_factory().begin() as session:
        return session.execute(
            text(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name = 'it_tickets'"
            )
        ).scalar_one_or_none() is not None


def has_audit_action() -> bool:
    with get_session_factory().begin() as session:
        definition = session.execute(
            text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conrelid = 'public.audit_logs'::regclass AND conname = 'audit_logs_action_check'"
            )
        ).scalar_one_or_none()
    return bool(definition) and "create_it_ticket" in definition


def missing_preconditions() -> list[str]:
    problems = []
    if not has_it_tickets_table():
        problems.append("جدول it_tickets مش موجود — طبّق migrations/006_it_tickets.sql")
    if not has_audit_action():
        problems.append("CHECK بتاع audit_logs.action مش فيه create_it_ticket — طبّق migrations/006_it_tickets.sql")
    return problems


def parse_sse(body: str) -> list[tuple[str, dict]]:
    events = []
    for block in body.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((fields["event"], json.loads(fields["data"])))
    return events


def post_chat(client: TestClient, token: str, message: str) -> Response:
    response = client.post(
        "/chat", json={"message": message, "model": TEST_MODEL}, headers={"Authorization": f"Bearer {token}"}
    )
    if conversation_id := response.headers.get("x-conversation-id"):
        created_conversation_ids.append(conversation_id)
    return response


def approve(client: TestClient, token: str, conversation_id: str, approved: bool) -> Response:
    return client.post(
        f"/chat/{conversation_id}/approve",
        json={"approved": approved},
        headers={"Authorization": f"Bearer {token}"},
    )


def stored_messages(client: TestClient, conversation_id: str, token: str) -> list[dict]:
    response = client.get(f"/conversations/{conversation_id}", headers={"Authorization": f"Bearer {token}"})
    response.raise_for_status()
    return response.json()["messages"]


def tickets_for_marker(employee_id: str, marker: str) -> list[dict]:
    with get_session_factory().begin() as session:
        return list(
            session.execute(
                text(
                    "SELECT id, employee_id, subject, description FROM public.it_tickets "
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
                    "SELECT actor_id, action, target_type, target_id FROM public.audit_logs "
                    "WHERE target_id = :ticket_id"
                ),
                {"ticket_id": ticket_id},
            ).mappings()
        )


def require_approval_event(response: Response) -> tuple[str, dict] | None:
    if response.status_code != 200:
        print(f"  status={response.status_code} | {response.text}")
        return None
    events = parse_sse(response.text)
    print(f"  events: {[(name, payload.get('tool')) for name, payload in events]}")
    if len(events) != 1 or events[0][0] != "approval_required":
        return None
    conversation_id = response.headers.get("x-conversation-id")
    if not conversation_id:
        print("  X-Conversation-Id ناقص")
        return None
    return conversation_id, events[0][1]


def case_approve_creates_ticket(client: TestClient, token: str, employee_id: str) -> bool:
    """موافقة → التذكرة + الـaudit + رسالة الـassistant."""
    marker = f"approve-{RUN_MARKER}"
    response = post_chat(client, token, f"{APPROVE_MESSAGE} {marker}")
    parsed = require_approval_event(response)
    if parsed is None:
        return False
    conversation_id, payload = parsed
    arguments = payload.get("arguments") or {}
    print(f"  tool={payload.get('tool')} | arguments keys={sorted(arguments)}")
    if payload.get("tool") != "create_it_ticket" or set(arguments) != {"subject", "description"}:
        return False

    messages = stored_messages(client, conversation_id, token)
    print(f"  الرسايل قبل الموافقة: {[m['role'] for m in messages]}")
    if [m["role"] for m in messages] != ["user"]:
        return False
    if tickets_for_marker(employee_id, marker):
        print("  تذكرة اتعملت قبل الموافقة — المفروض ماتتعملش")
        return False

    decision = approve(client, token, conversation_id, approved=True)
    print(f"  /approve status={decision.status_code}")
    if decision.status_code != 200:
        print(f"  {decision.text}")
        return False
    body = decision.json()
    match = TICKET_ID_RE.search(body.get("message", ""))
    if not match or body.get("sources") != []:
        print(f"  رد غير متوقع: {body}")
        return False
    ticket_id = match.group(0)

    tickets = tickets_for_marker(employee_id, marker)
    audit = audit_for_ticket(ticket_id)
    messages = stored_messages(client, conversation_id, token)
    print(f"  تذاكر: {len(tickets)} | audit: {[(a['action'], a['target_type']) for a in audit]}")
    print(f"  الرسايل بعد الموافقة: {[m['role'] for m in messages]}")
    return (
        len(tickets) == 1
        and str(tickets[0]["id"]) == ticket_id
        and str(tickets[0]["employee_id"]) == employee_id
        and len(audit) == 1
        and audit[0]["action"] == "create_it_ticket"
        and audit[0]["target_type"] == "it_ticket"
        and str(audit[0]["actor_id"]) == employee_id
        and [m["role"] for m in messages] == ["user", "assistant"]
        and messages[1]["content"] == body["message"]
    )


def case_cancel_creates_nothing(client: TestClient, token: str, employee_id: str) -> bool:
    """إلغاء → مفيش تذكرة ولا audit، ورسالة إلغاء بتتحفظ."""
    marker = f"cancel-{RUN_MARKER}"
    response = post_chat(client, token, f"{CANCEL_MESSAGE} {marker}")
    parsed = require_approval_event(response)
    if parsed is None:
        return False
    conversation_id, _payload = parsed

    decision = approve(client, token, conversation_id, approved=False)
    print(f"  /approve status={decision.status_code}")
    if decision.status_code != 200:
        print(f"  {decision.text}")
        return False
    body = decision.json()
    messages = stored_messages(client, conversation_id, token)
    print(f"  رد الإلغاء: {body.get('message')!r} | الرسايل: {[m['role'] for m in messages]}")
    return (
        "إلغاء" in body.get("message", "")
        and body.get("sources") == []
        and not tickets_for_marker(employee_id, marker)
        and [m["role"] for m in messages] == ["user", "assistant"]
        and messages[1]["content"] == body["message"]
    )


def case_new_chat_while_pending_conflict(client: TestClient, token: str, employee_id: str) -> bool:
    """سؤال جديد على محادثة فيها pending → 409، والموافقة بعدها لسه شغالة."""
    marker = f"pending-{RUN_MARKER}"
    response = post_chat(client, token, f"{APPROVE_MESSAGE} {marker}")
    parsed = require_approval_event(response)
    if parsed is None:
        return False
    conversation_id, _payload = parsed

    second = client.post(
        "/chat",
        json={"message": "سؤال تاني", "model": TEST_MODEL, "conversation_id": conversation_id},
        headers={"Authorization": f"Bearer {token}"},
    )
    print(f"  /chat تاني أثناء pending status={second.status_code} (متوقع 409)")
    if second.status_code != 409:
        return False

    decision = approve(client, token, conversation_id, approved=True)
    print(f"  /approve بعد الرفض status={decision.status_code}")
    return decision.status_code == 200 and bool(tickets_for_marker(employee_id, marker))


def case_double_approve_conflict(client: TestClient, token: str) -> bool:
    """الموافقة التانية على نفس المحادثة → 409 (مفيش pending interrupt)."""
    if not created_conversation_ids:
        print("  مفيش محادثة من الحالات السابقة")
        return False
    conversation_id = created_conversation_ids[0]
    response = approve(client, token, conversation_id, approved=True)
    print(f"  /approve تاني status={response.status_code} (متوقع 409)")
    return response.status_code == 409


def case_foreign_approve_on_pending(
    client: TestClient, owner_token: str, foreign_token: str, employee_id: str
) -> bool:
    """موظف تاني على محادثة فيها pending → 404، مفيش تذكرة، والـpending بيفضل للمالك."""
    marker = f"foreign-{RUN_MARKER}"
    response = post_chat(client, owner_token, f"{APPROVE_MESSAGE} {marker}")
    parsed = require_approval_event(response)
    if parsed is None:
        return False
    conversation_id, _payload = parsed

    foreign = approve(client, foreign_token, conversation_id, approved=True)
    print(f"  /approve بمستخدم تاني أثناء pending status={foreign.status_code} (متوقع 404)")
    if foreign.status_code != 404:
        return False
    if tickets_for_marker(employee_id, marker):
        print("  تذكرة اتعملت من محاولة موظف تاني — المفروض ماتتعملش")
        return False

    owner = approve(client, owner_token, conversation_id, approved=True)
    print(f"  /approve بالمالك بعد المحاولة status={owner.status_code}")
    return owner.status_code == 200 and bool(tickets_for_marker(employee_id, marker))


def case_missing_conversation_404(client: TestClient, token: str) -> bool:
    """محادثة مش موجودة أصلاً → 404."""
    response = approve(client, token, str(uuid4()), approved=True)
    print(f"  /approve لمحادثة مش موجودة status={response.status_code} (متوقع 404)")
    return response.status_code == 404


def cleanup() -> None:
    with get_session_factory().begin() as session:
        # audit_logs.target_id من غير FK — لازم يتمسح قبل التذاكر.
        session.execute(
            text(
                "DELETE FROM public.audit_logs WHERE target_type = 'it_ticket' AND target_id IN ("
                "SELECT id FROM public.it_tickets WHERE subject LIKE :pattern)"
            ),
            {"pattern": f"%{RUN_MARKER}%"},
        )
        session.execute(
            text("DELETE FROM public.it_tickets WHERE subject LIKE :pattern"),
            {"pattern": f"%{RUN_MARKER}%"},
        )
        for conversation_id in created_conversation_ids:
            session.execute(
                text("DELETE FROM public.conversations WHERE id = :id"), {"id": conversation_id}
            )
    for conversation_id in created_conversation_ids:
        delete_checkpoints(conversation_id)


def run_cases(client: TestClient, tokens: dict[str, str], employee_id: str) -> int:
    cases: list[tuple[str, Callable[[], bool]]] = [
        (
            "موافقة → تذكرة + audit + رسالة assistant",
            lambda: case_approve_creates_ticket(client, tokens["sales"], employee_id),
        ),
        (
            "إلغاء → مفيش تذكرة/audit + رسالة إلغاء",
            lambda: case_cancel_creates_nothing(client, tokens["sales"], employee_id),
        ),
        (
            "سؤال جديد أثناء pending → 409 والموافقة لسه شغالة",
            lambda: case_new_chat_while_pending_conflict(client, tokens["sales"], employee_id),
        ),
        ("موافقة تانية → 409", lambda: case_double_approve_conflict(client, tokens["sales"])),
        (
            "محادثة مش بتاعة الموظف → 404 (والـpending بيفضل)",
            lambda: case_foreign_approve_on_pending(
                client, tokens["sales"], tokens["hr"], employee_id
            ),
        ),
        ("محادثة مش موجودة → 404", lambda: case_missing_conversation_404(client, tokens["sales"])),
    ]
    failed = 0
    for title, case in cases:
        print(f"\n=== {title} ===")
        try:
            passed = case()
        except Exception as exc:
            print(f"  استثناء غير متوقع: {exc!r}")
            passed = False
        failed += not passed
        print(f"  → {'PASS' if passed else 'FAIL'}")
    print(f"\n{len(cases) - failed}/{len(cases)} passed")
    return failed


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv()
    if problems := missing_preconditions():
        print("المتطلبات مش جاهزة:\n" + "\n".join(f"  - {p}" for p in problems))
        sys.exit(2)
    try:
        tokens = login_all(("sales", "hr"))
    except RuntimeError as exc:
        print("المتطلبات مش جاهزة:\n  - " + str(exc))
        sys.exit(2)

    from app.main import app

    free_models = AsyncMock(return_value=[{"id": TEST_MODEL, "name": "Test model", "context_length": 4096}])
    with TestClient(app) as client:
        employee_id = client.get("/me", headers={"Authorization": f"Bearer {tokens['sales']}"}).json()["user_id"]
        print(f"sales employee_id={employee_id}")
        try:
            with patch("app.api.chat.fetch_free_models_or_502", new=free_models), patch(
                "app.agent.nodes.complete_chat", new=AsyncMock(return_value="none")
            ):
                failed = run_cases(client, tokens, employee_id)
        finally:
            cleanup()
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
