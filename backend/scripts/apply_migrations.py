"""
تطبيق الـmigrations المعلّقة على قاعدة بيانات المشروع.

طريقة التشغيل (من فولدر backend/، والـvenv مفعّلة):
    python -m scripts.apply_migrations

الـmigrations 001-007 كانت اتطبقت يدويًا من Supabase SQL Editor قبل وجود الـrunner،
فأول تشغيل بيسجّلهم baseline من غير إعادة تنفيذهم. كل migration معلّقة بتتنفذ في
transaction واحدة مع تسجيلها في public.app_migrations، وأول خطأ بيوقف التشغيل.
"""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine, make_url
from sqlalchemy.exc import ArgumentError

from app.db.session import get_engine

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "app" / "db" / "migrations"
TRACKING_TABLE = "public.app_migrations"
LEGACY_BASELINE = (
    "001_add_messages_sources.sql",
    "002_rls_policies.sql",
    "003_admin_phase.sql",
    "004_employee_lifecycle.sql",
    "005_single_active_version.sql",
    "006_it_tickets.sql",
    "007_langgraph_checkpoints.sql",
)


def restrict_tracking_table_access(conn: Connection) -> None:
    conn.execute(text(f"ALTER TABLE {TRACKING_TABLE} ENABLE ROW LEVEL SECURITY"))
    for role in ("anon", "authenticated"):
        role_exists = conn.execute(
            text("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :role)"),
            {"role": role},
        ).scalar_one()
        if role_exists:
            conn.execute(text(f"REVOKE ALL ON TABLE {TRACKING_TABLE} FROM {role}"))


def record_legacy_baseline(conn: Connection) -> None:
    for version in LEGACY_BASELINE:
        conn.execute(
            text(
                f"""
                INSERT INTO {TRACKING_TABLE} (version)
                VALUES (:version)
                ON CONFLICT (version) DO NOTHING
                """
            ),
            {"version": version},
        )


def ensure_tracking_table(engine: Engine) -> None:
    with engine.begin() as conn:
        existed = conn.execute(
            text(f"SELECT to_regclass('{TRACKING_TABLE}') IS NOT NULL")
        ).scalar_one()
        conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS {TRACKING_TABLE} (
                    version text PRIMARY KEY,
                    applied_at timestamptz NOT NULL DEFAULT now()
                )
                """
            )
        )
        restrict_tracking_table_access(conn)
        if not existed:
            record_legacy_baseline(conn)


def applied_migrations(engine: Engine) -> set[str]:
    with engine.connect() as conn:
        return set(
            conn.execute(text(f"SELECT version FROM {TRACKING_TABLE}")).scalars()
        )


def migration_files() -> list[Path]:
    return sorted(MIGRATIONS_DIR.glob("*.sql"))


def apply_migration(engine: Engine, path: Path) -> None:
    sql = path.read_text(encoding="utf-8")
    with engine.begin() as conn:
        conn.exec_driver_sql(sql)
        conn.execute(
            text(f"INSERT INTO {TRACKING_TABLE} (version) VALUES (:version)"),
            {"version": path.name},
        )
    print(f"applied: {path.name}")


def redact(message: str, database_url: str | None) -> str:
    if not database_url:
        return message
    try:
        url = make_url(database_url)
    except ArgumentError:
        return message.replace(database_url, "[DATABASE_URL]")
    secrets = [
        database_url,
        url.render_as_string(hide_password=True),
        url.render_as_string(hide_password=False),
    ]
    if url.password:
        secrets.append(url.password)
    for secret in secrets:
        if secret:
            message = message.replace(secret, "[DATABASE_URL]")
    return message


def main() -> int:
    load_dotenv()
    database_url = os.environ.get("DATABASE_URL")
    try:
        engine = get_engine()
        ensure_tracking_table(engine)
        applied = applied_migrations(engine)
        pending = [path for path in migration_files() if path.name not in applied]
        if not pending:
            print("no pending migrations")
            return 0
        for path in pending:
            apply_migration(engine, path)
        print(f"done: {len(pending)} migration(s) applied")
        return 0
    except Exception as exc:  # noqa: BLE001 - CLI boundary: report failure and exit 1
        message = redact(str(exc), database_url)
        print(f"migration failed: {type(exc).__name__}: {message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
