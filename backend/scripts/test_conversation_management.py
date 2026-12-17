"""
اختبارات أوفلاين لإدارة المحادثات: إعادة التسمية، التثبيت/فك التثبيت، الحذف النهائي.

طريقة التشغيل (من فولدر backend/، والـvenv مفعّلة):
    python -m scripts.test_conversation_management

مفيش DB ولا شبكة: الـstore بيتعمله patch بـfake session، والـendpoints بتتنادى
مباشرة مع patch لدوال الـstore. بيغطي:
  - ترتيب القائمة (المثبّتة الأول) وpinned في الاستجابة.
  - PATCH: تمرير العنوان/التثبيت، trim، رفض empty/null/طويل، و404 لغير المالك.
  - DELETE: 204 للمالك، 404 لغير المالك، وحذف المحادثة + checkpoints في transaction واحدة.
  - إن الدور الجديد على محادثة موجودة مايعملش create/auto-title overwrite.
"""

import asyncio
import os
import sys
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api import chat, conversations
from app.auth.dependencies import AuthenticatedUser, get_current_user
from app.db import conversation_store
from app.db.conversation_store import ConversationSummary

os.environ.setdefault("OPENROUTER_API_KEY", "test-key")
os.environ["CORS_ORIGINS"] = "https://frontend.example"

from app.main import app as fastapi_app

failures = 0
USER_ID = uuid4()
USER = AuthenticatedUser(user_id=USER_ID, role="sales", full_name="Sales Demo")


def check(condition: bool, message: str) -> None:
    global failures
    if not condition:
        failures += 1
        print(f"[FAIL] {message}")


class _FakeMappings:
    def __init__(self, rows: list[dict]):
        self._rows = rows

    def __iter__(self):
        return iter(self._rows)

    def one_or_none(self):
        return self._rows[0] if self._rows else None


class _FakeResult:
    def __init__(self, rows: list[dict]):
        self._rows = rows

    def mappings(self):
        return _FakeMappings(self._rows)

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None


class _FakeSession:
    def __init__(self, rows_by_sql: list[tuple[str, list[dict]]] | None = None):
        self.calls: list[tuple[str, dict]] = []
        self.rows_by_sql = rows_by_sql or []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, params):
        sql = str(statement)
        self.calls.append((sql, params))
        rows = []
        for marker, fake_rows in self.rows_by_sql:
            if marker in sql:
                rows = fake_rows
                break
        return _FakeResult(rows)


class _FakeFactory:
    def __init__(self, session: _FakeSession):
        self.session = session
        self.begin_calls = 0

    def begin(self):
        self.begin_calls += 1
        return self.session


def check_list_ordering_and_pinned_field() -> None:
    conversation_id = uuid4()
    created = datetime.now(timezone.utc)
    session = _FakeSession(
        [("SELECT", [{"id": conversation_id, "title": "Pinned", "created_at": created, "pinned": True}])]
    )
    factory = _FakeFactory(session)
    old_factory = conversation_store.get_session_factory
    conversation_store.get_session_factory = lambda: factory  # type: ignore[assignment]
    try:
        result = conversation_store.list_conversations(USER_ID)
    finally:
        conversation_store.get_session_factory = old_factory
    check(len(result) == 1 and result[0].pinned is True, f"pinned field = {result!r}")
    sql, params = session.calls[0]
    check(
        "ORDER BY pinned_at DESC NULLS LAST, created_at DESC" in " ".join(sql.split()),
        f"list ordering SQL = {sql!r}",
    )
    check(params == {"user_id": USER_ID}, f"list params = {params!r}")
    print("[PASS] list ordering puts pinned first and exposes pinned flag")


def check_summary_compat_default() -> None:
    summary = ConversationSummary(
        id=uuid4(), title="t", created_at=datetime.now(timezone.utc)
    )
    check(summary.pinned is False, "ConversationSummary.pinned must default to False")
    print("[PASS] ConversationSummary remains backward-compatible")


def check_update_validation_and_patch_endpoint() -> None:
    for payload in ({}, {"title": None}, {"title": "   "}, {"pinned": None}, {"title": "x" * 201}):
        try:
            conversations.ConversationUpdate(**payload)
        except ValidationError:
            pass
        else:
            check(False, f"invalid PATCH payload accepted: {payload!r}")

    parsed = conversations.ConversationUpdate(title="  Renamed  ", pinned=True)
    check(parsed.title == "Renamed" and parsed.pinned is True, f"PATCH parsing = {parsed!r}")

    conversation_id = uuid4()
    created = datetime.now(timezone.utc)
    expected = ConversationSummary(
        id=conversation_id, title="Renamed", created_at=created, pinned=True
    )
    calls: list[tuple] = []

    def fake_update(cid, uid, *, title=None, pinned=None):
        calls.append((cid, uid, title, pinned))
        return expected

    old_update = conversations.update_conversation
    conversations.update_conversation = fake_update  # type: ignore[assignment]
    try:
        result = conversations.patch_conversation(conversation_id, parsed, USER)
        check(result.pinned is True and result.title == "Renamed", f"PATCH result = {result!r}")
        check(calls == [(conversation_id, USER_ID, "Renamed", True)], f"PATCH store calls = {calls!r}")

        conversations.update_conversation = lambda *_args, **_kwargs: None  # type: ignore[assignment]
        try:
            conversations.patch_conversation(uuid4(), parsed, USER)
        except HTTPException as exc:
            check(exc.status_code == 404, f"PATCH missing/foreign status = {exc.status_code}")
        else:
            check(False, "PATCH missing/foreign conversation did not raise 404")
    finally:
        conversations.update_conversation = old_update
    print("[PASS] PATCH validates input and scopes update to the authenticated owner")


def check_update_store_preserves_unset_fields() -> None:
    conversation_id = uuid4()
    created = datetime.now(timezone.utc)
    session = _FakeSession(
        [
            (
                "UPDATE public.conversations",
                [
                    {
                        "id": conversation_id,
                        "title": "Renamed",
                        "created_at": created,
                        "pinned": True,
                    }
                ],
            )
        ]
    )
    factory = _FakeFactory(session)
    old_factory = conversation_store.get_session_factory
    conversation_store.get_session_factory = lambda: factory  # type: ignore[assignment]
    try:
        updated = conversation_store.update_conversation(
            conversation_id, USER_ID, title="Renamed"
        )
    finally:
        conversation_store.get_session_factory = old_factory
    check(updated is not None and updated.pinned is True, f"update result = {updated!r}")
    sql, params = session.calls[0]
    normalized_sql = " ".join(sql.split())
    check(
        "WHEN CAST(:pinned AS boolean) IS NULL THEN pinned_at" in normalized_sql,
        f"update must preserve pinned_at when pinned omitted: {sql!r}",
    )
    check(
        normalized_sql.count("CAST(:pinned AS boolean)") == 2,
        f"update must type the nullable pinned parameter for psycopg: {sql!r}",
    )
    check(
        params["update_title"] is True and params["pinned"] is None,
        f"update params = {params!r}",
    )
    check(
        "WHERE id = :conversation_id AND user_id = :user_id" in " ".join(sql.split()),
        f"update ownership predicate missing: {sql!r}",
    )
    print("[PASS] update store patches only supplied fields with ownership predicate")


def check_delete_endpoint() -> None:
    conversation_id = uuid4()
    calls: list[tuple] = []

    async def fake_run_in_threadpool(func, *args, **kwargs):
        return func(*args, **kwargs)

    old_delete = conversations.delete_conversation
    old_run = conversations.run_in_threadpool
    conversations.run_in_threadpool = fake_run_in_threadpool  # type: ignore[assignment]
    try:
        def fake_delete(cid, uid):
            calls.append((cid, uid))
            return True

        conversations.delete_conversation = fake_delete  # type: ignore[assignment]
        asyncio.run(conversations.delete_conversation_endpoint(conversation_id, USER))
        check(calls == [(conversation_id, USER_ID)], f"DELETE store calls = {calls!r}")

        conversations.delete_conversation = lambda *_args: False  # type: ignore[assignment]
        try:
            asyncio.run(conversations.delete_conversation_endpoint(uuid4(), USER))
        except HTTPException as exc:
            check(exc.status_code == 404, f"DELETE missing/foreign status = {exc.status_code}")
        else:
            check(False, "DELETE missing/foreign conversation did not raise 404")
    finally:
        conversations.delete_conversation = old_delete
        conversations.run_in_threadpool = old_run
    print("[PASS] DELETE endpoint scopes deletion to the authenticated owner")


def check_patch_delete_cors_preflight() -> None:
    origin = "https://frontend.example"
    client = TestClient(fastapi_app)
    for method in ("PATCH", "DELETE"):
        response = client.options(
            f"/conversations/{uuid4()}",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": method,
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )
        allowed_methods = {
            item.strip()
            for item in response.headers.get("access-control-allow-methods", "").split(",")
        }
        check(response.status_code == 200, f"{method} preflight status = {response.status_code}")
        check(
            response.headers.get("access-control-allow-origin") == origin,
            f"{method} preflight origin = {response.headers.get('access-control-allow-origin')!r}",
        )
        check(method in allowed_methods, f"{method} missing from CORS allow_methods: {allowed_methods!r}")
    print("[PASS] CORS preflight allows PATCH and DELETE for the configured frontend origin")


def check_rename_request_response_shape() -> None:
    conversation_id = uuid4()
    created = datetime.now(timezone.utc)
    expected = ConversationSummary(
        id=conversation_id, title="Q4 plans", created_at=created, pinned=False
    )
    calls: list[tuple] = []

    def fake_update(cid, uid, *, title=None, pinned=None):
        calls.append((cid, uid, title, pinned))
        return expected

    old_update = conversations.update_conversation
    conversations.update_conversation = fake_update  # type: ignore[assignment]
    fastapi_app.dependency_overrides[get_current_user] = lambda: USER
    try:
        client = TestClient(fastapi_app)
        response = client.patch(
            f"/conversations/{conversation_id}",
            json={"title": "  Q4 plans  "},
            headers={"Origin": "https://frontend.example", "Authorization": "Bearer test"},
        )
        check(response.status_code == 200, f"rename status = {response.status_code}")
        check(
            response.json()
            == {
                "id": str(conversation_id),
                "title": "Q4 plans",
                "created_at": created.isoformat().replace("+00:00", "Z"),
                "pinned": False,
            },
            f"rename response shape = {response.json()!r}",
        )
        check(
            calls == [(conversation_id, USER_ID, "Q4 plans", None)],
            f"rename store call = {calls!r}",
        )
        check(
            response.headers.get("access-control-allow-origin") == "https://frontend.example",
            "rename response is missing the CORS origin header",
        )

        invalid = client.patch(
            f"/conversations/{conversation_id}",
            json={"title": "   "},
            headers={"Authorization": "Bearer test"},
        )
        check(invalid.status_code == 422, f"blank rename status = {invalid.status_code}")
    finally:
        fastapi_app.dependency_overrides.pop(get_current_user, None)
        conversations.update_conversation = old_update
    print("[PASS] rename PATCH accepts the frontend title body and returns ConversationSummary")


def check_delete_store_single_transaction() -> None:
    conversation_id = uuid4()

    session = _FakeSession([("DELETE FROM public.conversations", [conversation_id])])
    factory = _FakeFactory(session)
    old_factory = conversation_store.get_session_factory
    conversation_store.get_session_factory = lambda: factory  # type: ignore[assignment]
    try:
        deleted = conversation_store.delete_conversation(conversation_id, USER_ID)
    finally:
        conversation_store.get_session_factory = old_factory
    joined = " ".join(sql for sql, _params in session.calls)
    check(deleted is True, "owned delete returned False")
    check(factory.begin_calls == 1, f"delete opened {factory.begin_calls} transactions")
    check(len(session.calls) == 4, f"delete statements = {len(session.calls)}")
    check(
        "WHERE id = :conversation_id AND user_id = :user_id" in " ".join(session.calls[0][0].split()),
        "delete conversation ownership predicate missing",
    )
    for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
        check(f"DELETE FROM public.{table} WHERE thread_id = :thread_id" in joined, f"{table} cleanup missing")
    thread_params = [params for sql, params in session.calls[1:]]
    check(
        all(params == {"thread_id": str(conversation_id)} for params in thread_params),
        f"checkpoint cleanup params = {thread_params!r}",
    )

    foreign_session = _FakeSession([("DELETE FROM public.conversations", [])])
    foreign_factory = _FakeFactory(foreign_session)
    conversation_store.get_session_factory = lambda: foreign_factory  # type: ignore[assignment]
    try:
        foreign_deleted = conversation_store.delete_conversation(conversation_id, USER_ID)
    finally:
        conversation_store.get_session_factory = old_factory
    check(foreign_deleted is False, "foreign delete returned True")
    check(len(foreign_session.calls) == 1, "foreign delete touched checkpoint tables")
    print("[PASS] delete store removes conversation and checkpoints atomically with ownership")


def check_later_turn_does_not_overwrite_title() -> None:
    conversation_id = uuid4()
    saved: list[tuple] = []
    created: list[tuple] = []

    async def fake_run_in_threadpool(func, *args, **kwargs):
        return func(*args, **kwargs)

    old_run = chat.run_in_threadpool
    old_add = chat.add_message
    old_create = chat._create_conversation
    chat.run_in_threadpool = fake_run_in_threadpool  # type: ignore[assignment]
    chat.add_message = lambda *args, **kwargs: saved.append(args)  # type: ignore[assignment]

    async def fake_create(*args, **kwargs):
        created.append(args)
        return conversation_id

    chat._create_conversation = fake_create  # type: ignore[assignment]
    try:
        body = chat.ChatRequest(
            message="later question", conversation_id=conversation_id, model="test/model:free"
        )
        asyncio.run(chat._persist_turn(USER, body, conversation_id))
    finally:
        chat.run_in_threadpool = old_run
        chat.add_message = old_add
        chat._create_conversation = old_create
    check(not created, "later turn called create_conversation (auto-title overwrite path)")
    check(
        saved == [(conversation_id, "user", "later question")],
        f"later turn saves = {saved!r}",
    )
    print("[PASS] later turns never rewrite a renamed conversation title")


def main() -> int:
    check_list_ordering_and_pinned_field()
    check_summary_compat_default()
    check_update_validation_and_patch_endpoint()
    check_update_store_preserves_unset_fields()
    check_patch_delete_cors_preflight()
    check_rename_request_response_shape()
    check_delete_endpoint()
    check_delete_store_single_transaction()
    check_later_turn_does_not_overwrite_title()
    if failures:
        print(f"\n{failures} failure(s).")
        return 1
    print("\nAll checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
