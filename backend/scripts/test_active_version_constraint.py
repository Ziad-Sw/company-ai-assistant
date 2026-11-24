"""
اختبار قيد «نسخة Active واحدة» (migration 005) — من غير ما يسيب أي أثر.

بيشتغل جوه **transaction واحدة**: بينفّذ SQL الـmigration كامل (إصلاح البيانات +
الـpartial unique index) على الداتابيز الحقيقية، وبيتأكد إن الداتابيز بترفض
تفعيل نسخة تانية لنفس الـdoc_id (UPDATE أو INSERT مباشر)، وبعدين بيعمل rollback
— فالداتابيز بتفضل زي ما كانت بالحرف.

يعني الاختبار ده بيثبت إن ملف الـmigration سليم **قبل** ما يتنفّذ فعليًا،
وبيشتغل على داتابيز لسه مطبّقش عليها القيد.

طريقة التشغيل (من فولدر backend/، والـvenv مفعّلة):
    python -m scripts.test_active_version_constraint

الـexit code: 0 لو الداتابيز رفضت التكرار، 1 لو التكرار عدّى (الـmigration فيه
مشكلة)، 2 لو الداتابيز مش متاحة.
"""

import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError, OperationalError

from app.db.session import get_engine

load_dotenv()

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1] / "app" / "db" / "migrations" / "005_single_active_version.sql"
)
INDEX_NAME = "documents_doc_id_active_unique"
PROBE_VERSION = "constraint-probe"


def migration_statements() -> list[str]:
    """يقسّم ملف الـmigration لـstatements: يشيل تعليقات -- ويقطع على ;"""
    sql_lines = [
        line
        for line in MIGRATION_PATH.read_text(encoding="utf-8").splitlines()
        if not line.strip().startswith("--")
    ]
    return [statement.strip() for statement in "\n".join(sql_lines).split(";") if statement.strip()]


def create_probe_version(conn: Connection) -> tuple[str, object]:
    """صف مؤقت Inactive على نفس doc_id بتاع مستند حقيقي — عشان نحاول نفعّله ونترفض."""
    doc_id = conn.execute(
        text("SELECT doc_id FROM public.documents GROUP BY doc_id ORDER BY count(*) ASC LIMIT 1")
    ).scalar_one()
    probe_id = conn.execute(
        text(
            """
            INSERT INTO public.documents
              (doc_id, title, category, version, language, status, source_path)
            VALUES
              (:doc_id, 'Constraint probe', 'property_listings', :version, 'en', 'inactive', 'test/probe.md')
            RETURNING id
            """
        ),
        {"doc_id": doc_id, "version": PROBE_VERSION},
    ).scalar_one()
    return doc_id, probe_id


def is_rejected(conn: Connection, statement, params: dict) -> bool:
    """ينفّذ المحاولة جوه SAVEPOINT — True لو الداتابيز رفضتها (عشان نكمل بعدها)."""
    try:
        with conn.begin_nested():
            conn.execute(statement, params)
    except IntegrityError:
        return True
    return False


def run() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    statements = migration_statements()
    print(f"الـmigration: {MIGRATION_PATH.name} — {len(statements)} statement\n")

    engine = get_engine()
    with engine.connect() as conn:
        try:
            probe_doc_id, probe_id = create_probe_version(conn)

            for statement in statements:
                conn.execute(text(statement))

            index_found = conn.execute(
                text("SELECT indexname FROM pg_indexes WHERE tablename = 'documents' AND indexname = :name"),
                {"name": INDEX_NAME},
            ).scalar_one_or_none()
            if index_found is None:
                print("❌ الـindex ماتعملش — الـmigration ناقص")
                return 1

            active_count = conn.execute(
                text("SELECT count(*) FROM public.documents WHERE doc_id = :doc_id AND status = 'active'"),
                {"doc_id": probe_doc_id},
            ).scalar_one()
            if active_count != 1:
                print(f"❌ إصلاح البيانات ساب {active_count} نسخة Active للمستند {probe_doc_id} — المفروض 1")
                return 1
            print(f"✅ إصلاح البيانات: {probe_doc_id} بقى له نسخة Active واحدة")

            update_rejected = is_rejected(
                conn,
                text("UPDATE public.documents SET status = 'active' WHERE id = :probe_id"),
                {"probe_id": probe_id},
            )
            insert_rejected = is_rejected(
                conn,
                text(
                    """
                    INSERT INTO public.documents
                      (doc_id, title, category, version, language, status, source_path)
                    VALUES
                      (:doc_id, 'Manual duplicate', 'property_listings', 'manual-dup', 'en', 'active', 'test/dup.md')
                    """
                ),
                {"doc_id": probe_doc_id},
            )

            if update_rejected and insert_rejected:
                print("✅ الداتابيز رفضت التفعيل المكرر (UPDATE وINSERT)")
                return 0
            print(f"❌ التكرار عدّى — UPDATE مرفوض؟ {update_rejected} | INSERT مرفوض؟ {insert_rejected}")
            return 1
        finally:
            # كل اللي فوق (بما فيه إنشاء الـindex والصف المؤقت) بيترجع زي ما كان.
            conn.rollback()


if __name__ == "__main__":
    try:
        sys.exit(run())
    except OperationalError as exc:
        print(f"❌ الداتابيز مش متاحة: {exc!r}")
        sys.exit(2)
