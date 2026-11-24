"""
اختبار rollback لإعادة المعالجة (reprocess) على **نفس الصف** Active.

بعكس مسار الاستبدال (test_activation_rollback.py) اللي بيضيف نسخة جديدة والقديمة
تفضل Active، إعادة المعالجة بتشتغل على نفس الصف: لو الصف كان Active واتحوّل
`processing` ثم فشلت المعالجة، رجوعه لـ`failed` كان هيسيب المستند من غير أي نسخة
Active خالص — أسوأ من تضارب النسخ نفسه.

الاختبار بيمر بالـendpoint الحقيقي `reprocess_document` (بـmocks لقراءة الملف
والـembedding والـaudit) على صف probe مستقل، وبيتأكد إن:

  1. الحالة رجعت `active` بعد فشل المعالجة (مش `failed`).
  2. المستند عنده نسخة `active` واحدة بالظبط.
  3. الـchunks ماتلمستش (فشل نظيف، مش نصف معالجة).

وبعدين بيمسح الصف في `finally` — فالداتابيز بترجع لحالتها.

طريقة التشغيل (من فولدر backend/، والـvenv مفعّلة):
    python -m scripts.test_reprocess_rollback

الـexit code: 0 لو الحالة رجعت Active، 1 لو أي شرط فشل، 2 لو الداتابيز مش متاحة.
"""

import asyncio
import sys
from uuid import UUID

from dotenv import load_dotenv
from fastapi import BackgroundTasks
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.api import admin_documents
from app.auth.dependencies import AuthenticatedUser
from app.db import document_store
from app.db.session import get_session_factory

load_dotenv()

PROBE_DOC_ID = "reprocess-rollback-probe"
PROBE_VERSION = "probe-1"
PROBE_CATEGORY = "property_listings"
MINIMAL_MARKDOWN = (
    b"---\ndoc_id: reprocess-rollback-probe\ntitle: Reprocess probe\n"
    b"version: probe-1\n---\nbody\n"
)


def delete_probe() -> None:
    """ينضّف أي بقايا من تشغيل سابق (أو من التشغيل الحالي) — idempotent."""
    with get_session_factory().begin() as session:
        session.execute(
            text("DELETE FROM public.documents WHERE doc_id = :doc_id"),
            {"doc_id": PROBE_DOC_ID},
        )


def any_profile_id() -> UUID:
    with get_session_factory().begin() as session:
        return session.execute(text("SELECT id FROM public.profiles LIMIT 1")).scalar_one()


def probe_versions() -> dict[str, str]:
    with get_session_factory().begin() as session:
        rows = session.execute(
            text("SELECT version, status FROM public.documents WHERE doc_id = :doc_id"),
            {"doc_id": PROBE_DOC_ID},
        ).all()
    return {row.version: row.status for row in rows}


def seed_chunk(document_id: UUID) -> None:
    """بيزرع chunk موجود قبل إعادة المعالجة — عشان نتأكد إنه مااتمسحش بالفشل."""
    with get_session_factory().begin() as session:
        session.execute(
            text(
                """
                INSERT INTO public.chunks (document_id, content, embedding, metadata)
                VALUES (
                  :document_id,
                  'seed chunk',
                  ('[' || array_to_string(array_fill(0, ARRAY[768]), ',') || ']')::vector,
                  '{}'::jsonb
                )
                """
            ),
            {"document_id": document_id},
        )


def chunk_count(document_id: UUID) -> int:
    with get_session_factory().begin() as session:
        return session.execute(
            text("SELECT count(*) FROM public.chunks WHERE document_id = :document_id"),
            {"document_id": document_id},
        ).scalar_one()


def processing_that_fails(*_args, **_kwargs) -> None:
    raise RuntimeError("محاكاة فشل الـembedding أثناء إعادة المعالجة")


def run() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    delete_probe()
    probe_id = document_store.create_document(
        doc_id=PROBE_DOC_ID,
        title="Reprocess probe",
        category=PROBE_CATEGORY,
        version=PROBE_VERSION,
        language="en",
        source_path="test/reprocess.md",
        uploaded_by=any_profile_id(),
        status="active",
    )
    seed_chunk(probe_id)
    before = probe_versions()
    chunks_before = chunk_count(probe_id)
    print(f"قبل: {before} | chunks={chunks_before}\n")

    original_process = admin_documents.process_document
    original_read = admin_documents.read_document_file
    original_audit = admin_documents.audit_store.record_audit
    failures = 0
    try:
        admin_documents.process_document = processing_that_fails
        admin_documents.read_document_file = lambda *_a, **_k: MINIMAL_MARKDOWN
        admin_documents.audit_store.record_audit = lambda *_a, **_k: None

        background_tasks = BackgroundTasks()
        admin = AuthenticatedUser(user_id=any_profile_id(), role="admin", full_name="Test Admin")
        admin_documents.reprocess_document(admin, background_tasks, probe_id)
        asyncio.run(background_tasks())

        after = probe_versions()
        chunks_after = chunk_count(probe_id)
        print(f"بعد: {after} | chunks={chunks_after}\n")

        if after.get(PROBE_VERSION) != "active":
            print(
                f"❌ النسخة رجعت {after.get(PROBE_VERSION)!r} — المفروض active بعد فشل المعالجة"
            )
            failures += 1
        active_versions = [version for version, status in after.items() if status == "active"]
        if len(active_versions) != 1:
            print(f"❌ عدد النسخ Active = {len(active_versions)} ({active_versions}) — المفروض 1")
            failures += 1
        if chunks_after != chunks_before:
            print(f"❌ الـchunks اتغيرت ({chunks_before} → {chunks_after}) — المفروض ماتتلمسش")
            failures += 1
    finally:
        admin_documents.process_document = original_process
        admin_documents.read_document_file = original_read
        admin_documents.audit_store.record_audit = original_audit
        delete_probe()

    if failures:
        print(f"\n❌ {failures} شرط فشل.")
        return 1
    print("✅ فشل إعادة المعالجة رجّع النسخة Active، ومفيش حالة نهائية بصفر نسخ، والتنضيف تم.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(run())
    except OperationalError as exc:
        print(f"❌ الداتابيز مش متاحة: {exc!r}")
        sys.exit(2)
