"""
اختبار rollback: فشل معالجة نسخة جديدة لازم يسيب النسخة القديمة Active.

بيصنع نسخة مؤقتة (status=processing) لنفس doc_id بتاع مستند حقيقي، بيحقن فشل في
عملية المعالجة/الـembedding، بينادي **مسار الاستبدال الحقيقي**
(`_run_replace_processing`)، وبيتأكد إن:

  1. النسخة الجديدة بقت `failed` — يعني `activate_document_version` ماتنادتش خالص.
  2. النسخة القديمة لسه `active`.
  3. المستند عنده نسخة `active` واحدة بالظبط (مفيش لحظة وصلت لصفر نسخ).
  4. مفيش chunks اتكتبت للنسخة الفاشلة (فشل نظيف، مش نصف معالجة).

وبعدين بيمسح النسخة المؤقتة في `finally` — فالداتابيز بترجع لحالتها.

الخطر اللي الاختبار ده بيحميه: لو التفعيل اتنادى في مسار الفشل، أو لو التعطيل
والتفعيل اتفصلوا، المستند كان ممكن يفضل **من غير أي مصدر Active** — أسوأ من
تضارب النسخ نفسه.

طريقة التشغيل (من فولدر backend/، والـvenv مفعّلة):
    python -m scripts.test_activation_rollback

الـexit code: 0 لو كله صح، 1 لو أي شرط فشل، 2 لو الداتابيز مش متاحة.
"""

import sys
from uuid import UUID

from dotenv import load_dotenv
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.api import admin_documents
from app.db import document_store
from app.db.session import get_session_factory

load_dotenv()

TARGET_DOC_ID = "property-listings"
KEEP_VERSION = "1.0"  # النسخة Active الحالية اللي المفروض تفضل زي ما هي
PROBE_VERSION = "rollback-probe"
PROBE_CATEGORY = "property_listings"


def delete_probe() -> None:
    """ينضّف أي بقايا من تشغيل سابق (أو من التشغيل الحالي) — idempotent."""
    with get_session_factory().begin() as session:
        session.execute(
            text("DELETE FROM public.documents WHERE doc_id = :doc_id AND version = :version"),
            {"doc_id": TARGET_DOC_ID, "version": PROBE_VERSION},
        )


def any_profile_id() -> UUID:
    with get_session_factory().begin() as session:
        return session.execute(text("SELECT id FROM public.profiles LIMIT 1")).scalar_one()


def snapshot(doc_id: str) -> list[tuple[str, str]]:
    with get_session_factory().begin() as session:
        rows = session.execute(
            text("SELECT version, status FROM public.documents WHERE doc_id = :doc_id ORDER BY version"),
            {"doc_id": doc_id},
        ).all()
    return [(row.version, row.status) for row in rows]


def activate_with_broken_processing(probe_id: UUID) -> None:
    """بيشغّل مسار المعالجة/التفعيل الحقيقي بمعالجة مكسورة عمدًا."""

    def processing_that_fails(*_args, **_kwargs) -> None:
        raise RuntimeError("محاكاة فشل الـembedding أثناء المعالجة")

    original = admin_documents.process_document
    admin_documents.process_document = processing_that_fails
    try:
        admin_documents._process_and_activate(probe_id, PROBE_CATEGORY, "محتوى تجريبي")
    finally:
        admin_documents.process_document = original


def run() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    before = snapshot(TARGET_DOC_ID)
    print(f"قبل: {before}\n")
    if (KEEP_VERSION, "active") not in before:
        print(f"❌ {TARGET_DOC_ID} نسخته {KEEP_VERSION} مش Active — مش هينفع نقيس عليها")
        return 1

    delete_probe()
    probe_id = document_store.create_document(
        doc_id=TARGET_DOC_ID,
        title="Rollback probe",
        category=PROBE_CATEGORY,
        version=PROBE_VERSION,
        language="en",
        source_path="test/rollback.md",
        uploaded_by=any_profile_id(),
        status="processing",
    )

    failures = 0
    try:
        activate_with_broken_processing(probe_id)
        after = snapshot(TARGET_DOC_ID)
        print(f"بعد: {after}\n")

        probe_status = dict(after).get(PROBE_VERSION)
        if probe_status != "failed":
            print(f"❌ النسخة الجديدة حالتها {probe_status!r} — المفروض failed (يعني التفعيل اتنادى!)")
            failures += 1
        if dict(after).get(KEEP_VERSION) != "active":
            print(f"❌ النسخة القديمة {KEEP_VERSION} مابقتش Active")
            failures += 1
        active_versions = [version for version, status in after if status == "active"]
        if len(active_versions) != 1:
            print(f"❌ عدد النسخ Active = {len(active_versions)} ({active_versions}) — المفروض 1")
            failures += 1
        with get_session_factory().begin() as session:
            chunks = session.execute(
                text("SELECT count(*) FROM public.chunks WHERE document_id = :document_id"),
                {"document_id": probe_id},
            ).scalar_one()
        if chunks:
            print(f"❌ اتكتبت {chunks} chunk للنسخة الفاشلة — المفروض صفر")
            failures += 1
    finally:
        delete_probe()

    restored = snapshot(TARGET_DOC_ID)
    if restored != before:
        print(f"❌ الداتابيز مارجعتش لحالتها: {restored}")
        failures += 1

    if failures:
        print(f"\n❌ {failures} شرط فشل.")
        return 1
    print("✅ فشل المعالجة ساب النسخة القديمة Active، ومفيش لحظة صفر-نسخ، والتنضيف تم.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(run())
    except OperationalError as exc:
        print(f"❌ الداتابيز مش متاحة: {exc!r}")
        sys.exit(2)
