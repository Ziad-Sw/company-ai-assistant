"""
اختبارات أوفلاين لسكريبت reset_demo_conversations.

طريقة التشغيل (من فولدر backend/، والـvenv مفعّلة):
    python -m scripts.test_reset_demo_conversations

مفيش DB ولا شبكة ولا حذف حقيقي: الـSupabase client ودوال store متعمولهم patch.
بيغطي:
  - مطابقة الإيميلات الموثقة فقط واستبعاد أي حساب تاني.
  - الـdry run بيطبع العدد لكل حساب ومابيحذفش أي حاجة.
  - الحذف الفعلي محتاج --confirm، وبيستخدم owner id الصح لكل محادثة.
"""

import contextlib
import io
import sys
from types import SimpleNamespace
from uuid import uuid4

from scripts import reset_demo_conversations as reset

failures = 0


def check(condition: bool, message: str) -> None:
    global failures
    if not condition:
        failures += 1
        print(f"[FAIL] {message}")


class _FakeAdmin:
    def __init__(self, users: list[SimpleNamespace]) -> None:
        self._users = users

    def list_users(self, *, page: int, per_page: int):
        return self._users if page == 1 else []


class _FakeSupabase:
    def __init__(self, users: list[SimpleNamespace]) -> None:
        self.auth = SimpleNamespace(admin=_FakeAdmin(users))


def _user(email: str | None):
    return SimpleNamespace(id=str(uuid4()), email=email)


def check_only_documented_demo_emails_matched() -> None:
    for email in reset.DEMO_EMAILS:
        check(reset.is_demo_email(email), f"documented email rejected: {email!r}")
        check(reset.is_demo_email(email.upper()), f"case variant rejected: {email!r}")
    for email in (
        "sales2@reelestate.demo",
        "admin@reelestate.demo.evil",
        "other@reelestate.demo",
        "Demo@2026!",
        "",
        None,
    ):
        check(not reset.is_demo_email(email), f"non-demo email accepted: {email!r}")

    admin, sales, hr = (_user(email) for email in reset.DEMO_EMAILS)
    fake_supabase = _FakeSupabase(
        [
            _user("someone@reelestate.demo"),
            _user("sales2@reelestate.demo"),
            admin,
            _user("admin@reelestate.demo.evil"),
            sales,
            hr,
        ]
    )
    accounts = reset.resolve_demo_user_ids(fake_supabase)
    check(
        [email for email, _user_id in accounts] == list(reset.DEMO_EMAILS),
        f"resolved emails = {accounts!r}",
    )
    resolved = {email: str(user_id) for email, user_id in accounts}
    check(resolved["admin@reelestate.demo"] == admin.id, "admin id mismatch")
    check(resolved["sales@reelestate.demo"] == sales.id, "sales id mismatch")
    check(resolved["hr@reelestate.demo"] == hr.id, "hr id mismatch")
    print("[PASS] only documented demo emails are matched")


def _setup_existing_conversations():
    users = [_user(email) for email in reset.DEMO_EMAILS]
    conversations_by_user = {user.id: [uuid4(), uuid4()] for user in users[:2]}
    conversations_by_user[users[2].id] = []

    old_supabase = reset.get_supabase
    old_list = reset.list_conversations
    old_delete = reset.delete_conversation
    deleted_calls: list[tuple] = []

    reset.get_supabase = lambda: _FakeSupabase(users)  # type: ignore[assignment]
    reset.list_conversations = lambda user_id: [  # type: ignore[assignment]
        SimpleNamespace(id=conversation_id)
        for conversation_id in conversations_by_user.get(str(user_id), [])
    ]

    def fake_delete(conversation_id, user_id):
        deleted_calls.append((conversation_id, user_id))
        return True

    reset.delete_conversation = fake_delete  # type: ignore[assignment]
    return users, conversations_by_user, deleted_calls, (old_supabase, old_list, old_delete)


def _restore(old_functions) -> None:
    reset.get_supabase, reset.list_conversations, reset.delete_conversation = old_functions


def check_dry_run_reports_counts_and_deletes_nothing() -> None:
    users, conversations_by_user, deleted_calls, old = _setup_existing_conversations()
    output = io.StringIO()
    try:
        with contextlib.redirect_stdout(output):
            exit_code = reset.main([])
    finally:
        _restore(old)
    check(exit_code == 0, f"dry run exit code = {exit_code}")
    check(deleted_calls == [], f"dry run delete calls = {deleted_calls!r}")
    printed = output.getvalue()
    for user in users:
        count = len(conversations_by_user.get(user.id, []))
        check(f"{user.email}: {count} conversation(s)" in printed, f"missing count for {user.email}")
    check("nothing deleted" in printed, "dry run notice missing")
    print("[PASS] dry run prints per-account counts and deletes nothing")


def check_confirmation_flag_required_and_scoped() -> None:
    check(reset.parse_args([]).confirm is False, "dry run must be the default")
    check(reset.parse_args(["--confirm"]).confirm is True, "--confirm must enable deletion")

    users, conversations_by_user, deleted_calls, old = _setup_existing_conversations()
    output = io.StringIO()
    try:
        with contextlib.redirect_stdout(output):
            exit_code = reset.main(["--confirm"])
    finally:
        _restore(old)
    check(exit_code == 0, f"confirm exit code = {exit_code}")
    expected = {
        (str(conversation_id), str(user.id))
        for user in users
        for conversation_id in conversations_by_user.get(user.id, [])
    }
    actual = {(str(conversation_id), str(user_id)) for conversation_id, user_id in deleted_calls}
    check(actual == expected, f"deleted calls = {deleted_calls!r}")
    check(len(deleted_calls) == len(expected), "a conversation was deleted more than once")
    check(f"{len(expected)} conversation(s) deleted" in output.getvalue(), "deleted total missing")
    print("[PASS] --confirm is required and deletion is scoped to demo conversations")


def main() -> int:
    check_only_documented_demo_emails_matched()
    check_dry_run_reports_counts_and_deletes_nothing()
    check_confirmation_flag_required_and_scoped()
    if failures:
        print(f"\n{failures} failure(s).")
        return 1
    print("\nAll checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
