"""
حذف محادثات حسابات الـdemo الموثقة في docs/demo-accounts.md فقط.

طريقة التشغيل (من فولدر backend/، والـvenv مفعّلة):
    python -m scripts.reset_demo_conversations            # dry run (افتراضي)
    python -m scripts.reset_demo_conversations --confirm  # حذف فعلي

السكريبت بيحدد الحسابات بالإيميلات الموثقة بس، وبيستخدم نفس منطق حذف المحادثة
بتاع التطبيق (conversation_store.delete_conversation) عشان الرسايل والـcheckpointer
يتنضفوا في نفس الـtransaction. مش بيلمس أي مستخدم أو مستند أو موظف تاني.
"""

import argparse
import os
import sys
from dataclasses import dataclass
from uuid import UUID

from dotenv import load_dotenv
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from app.db.conversation_store import delete_conversation, list_conversations
from app.db.supabase_client import get_supabase

# المصدر: docs/demo-accounts.md — الإيميلات الموثقة فقط.
DEMO_EMAILS = (
    "admin@reelestate.demo",
    "sales@reelestate.demo",
    "hr@reelestate.demo",
)
_DEMO_EMAIL_SET = frozenset(DEMO_EMAILS)
_SECRET_ENV_VARS = (
    "DATABASE_URL",
    "SUPABASE_URL",
    "SUPABASE_SERVICE_KEY",
    "SUPABASE_ANON_KEY",
    "SUPABASE_JWT_SECRET",
    "OPENROUTER_API_KEY",
    "GEMINI_API_KEY",
    "LANGSMITH_API_KEY",
)


@dataclass(frozen=True)
class DemoAccountPlan:
    email: str
    user_id: UUID | None
    conversation_ids: tuple[UUID, ...]


def _normalized_email(email: object) -> str:
    return email.strip().lower() if isinstance(email, str) else ""


def is_demo_email(email: str | None) -> bool:
    """True بس للإيميلات الموثقة في docs/demo-accounts.md (بدون wildcard للدومين)."""
    return _normalized_email(email) in _DEMO_EMAIL_SET


def resolve_demo_user_ids(sb) -> list[tuple[str, UUID | None]]:
    """يدوّر على الـuser ids بالإيميل الموثق فقط؛ المفقود بيرجع None."""
    found: dict[str, UUID] = {}
    page = 1
    while True:
        users = sb.auth.admin.list_users(page=page, per_page=50)
        for user in users:
            email = _normalized_email(getattr(user, "email", None))
            if email in _DEMO_EMAIL_SET and email not in found:
                found[email] = UUID(str(user.id))
        if len(users) < 50:
            break
        page += 1
    return [(email, found.get(email)) for email in DEMO_EMAILS]


def collect_plans(accounts: list[tuple[str, UUID | None]]) -> list[DemoAccountPlan]:
    """يجمع المحادثات المملوكة للحسابات الموثقة (قراءة فقط)."""
    plans: list[DemoAccountPlan] = []
    for email, user_id in accounts:
        if not is_demo_email(email):
            continue
        conversations = list_conversations(user_id) if user_id is not None else []
        plans.append(
            DemoAccountPlan(
                email=email,
                user_id=user_id,
                conversation_ids=tuple(conversation.id for conversation in conversations),
            )
        )
    return plans


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Delete conversations of demo accounts only (dry run by default)."
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Actually delete the conversations; without it the script only prints counts.",
    )
    return parser.parse_args(argv)


def print_dry_run(plans: list[DemoAccountPlan]) -> None:
    print("=== Demo conversations (dry run) ===")
    for plan in plans:
        if plan.user_id is None:
            print(f"  {plan.email}: account not found")
        else:
            print(f"  {plan.email}: {len(plan.conversation_ids)} conversation(s)")
    print("\nDry run only - nothing deleted. Re-run with --confirm to delete.")


def apply_reset(plans: list[DemoAccountPlan]) -> int:
    print("=== Deleting demo conversations ===")
    total_deleted = 0
    missed = 0
    for plan in plans:
        if plan.user_id is None:
            print(f"  {plan.email}: account not found — skipped")
            continue
        deleted = 0
        for conversation_id in plan.conversation_ids:
            if delete_conversation(conversation_id, plan.user_id):
                deleted += 1
            else:
                missed += 1
        total_deleted += deleted
        print(f"  {plan.email}: deleted {deleted}/{len(plan.conversation_ids)} conversation(s)")
    print(f"\ndone: {total_deleted} conversation(s) deleted")
    if missed:
        print(
            f"{missed} conversation(s) were not deleted (already removed or changed) — re-run dry run.",
            file=sys.stderr,
        )
        return 1
    return 0


def redact_secrets(message: str) -> str:
    for name in _SECRET_ENV_VARS:
        secret = os.environ.get(name)
        if secret:
            message = message.replace(secret, f"[{name}]")
    database_url = os.environ.get("DATABASE_URL")
    if database_url:
        try:
            password = make_url(database_url).password
        except ArgumentError:
            password = None
        if password:
            message = message.replace(password, "[DATABASE_URL]")
    return message


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    load_dotenv()
    try:
        sb = get_supabase()
        accounts = resolve_demo_user_ids(sb)
        plans = collect_plans(accounts)
        if not args.confirm:
            print_dry_run(plans)
            return 0
        return apply_reset(plans)
    except Exception as exc:  # noqa: BLE001 - CLI boundary: report failure and exit 1
        message = redact_secrets(str(exc))
        print(f"reset failed: {type(exc).__name__}: {message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
