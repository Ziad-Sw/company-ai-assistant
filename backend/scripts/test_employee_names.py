"""
اختبار أوفلاين لتوليد إيميل الموظف من الاسم (PRD 10.6-ب) — من غير DB ولا شبكة.

طريقة التشغيل (من فولدر backend/، والـvenv مفعّلة):
    python -m scripts.test_employee_names

اللي بيغطيه: تطبيع الاسم لإيميل صالح (نقط متكررة/طرفية من مسافات وترقيم)،
ورفض الأسماء اللي مالهاش local-part أو أطول من حد RFC 5322 — الحالات دي كانت
بتوصل لـSupabase كإيميل غير صالح فيرجع 502 مضلل للـadmin.

الـexit code: 0 لو كله عدّى، 1 لو أي حالة فشلت.
"""

import sys

from fastapi import HTTPException

from app.api.admin_employees import (
    _EMAIL_LOCAL_MAX_LEN,
    _email_local_from_full_name,
    _validated_full_name,
    generate_employee_email,
)

# (الاسم المدخل، الـlocal-part المتوقع) — النقط المتكررة والطرفية بتتشال.
EMAIL_CASES = [
    ("Ahmed Ali", "ahmed.ali"),
    ("Ahmed  Ali", "ahmed.ali"),
    ("Ahmed . Ali", "ahmed.ali"),
    ("Ahmed - Ali", "ahmed.ali"),
    ("Ahmed.", "ahmed"),
    (".Ahmed", "ahmed"),
    ("..Ahmed Ali..", "ahmed.ali"),
    ("O'Brien", "obrien"),
    ("Ziad-Sw", "ziadsw"),
    ("123", "123"),
]

# أسماء لازم تترفض بـ400 بدل ما توصل لـSupabase.
REJECTED_NAMES = [
    "",              # فاضي
    "   ",           # مسافات بس
    "...",           # ترقيم بس — مفيش local-part
    "!!!",
    "أحمد علي",      # عربي
    "Ahmed\nAli",    # control char
    "a" * (_EMAIL_LOCAL_MAX_LEN + 1),
]


def fail(message: str) -> None:
    print(f"❌ {message}")


def check_email_generation() -> int:
    """كل حالة: الـlocal-part والـemail الكامل لازم يطابقوا المتوقع."""
    failures = 0
    for full_name, expected_local in EMAIL_CASES:
        actual_local = _email_local_from_full_name(full_name)
        actual_email = generate_employee_email(full_name)
        if actual_local != expected_local:
            fail(f"{full_name!r}: local={actual_local!r} متوقع {expected_local!r}")
            failures += 1
        elif actual_email != f"{expected_local}@reelestate.demo":
            fail(f"{full_name!r}: email={actual_email!r} غير متوقع")
            failures += 1
    if failures == 0:
        print(f"✅ {len(EMAIL_CASES)} حالة توليد إيميل")
    return failures


def check_name_rejection() -> int:
    """الأسماء غير الصالحة لازم تترمي HTTPException بـ400 من _validated_full_name."""
    failures = 0
    for full_name in REJECTED_NAMES:
        try:
            _validated_full_name(full_name)
        except HTTPException as exc:
            if exc.status_code != 400:
                fail(f"{full_name!r}: status={exc.status_code} متوقع 400")
                failures += 1
        else:
            fail(f"{full_name!r}: اتقبل وهو المفروض يترفض")
            failures += 1
    if failures == 0:
        print(f"✅ {len(REJECTED_NAMES)} حالة رفض اسم")
    return failures


def check_length_boundary() -> int:
    """حد الـ64: عند الحد يعدي، وقبله وبعده الفرق واضح (off-by-one guard)."""
    failures = 0
    try:
        _validated_full_name("a" * _EMAIL_LOCAL_MAX_LEN)
    except HTTPException:
        fail(f"اسم بطول {_EMAIL_LOCAL_MAX_LEN} اترفض وهو عند الحد المسموح")
        failures += 1
    try:
        _validated_full_name("a" * (_EMAIL_LOCAL_MAX_LEN + 1))
    except HTTPException:
        pass
    else:
        fail(f"اسم بطول {_EMAIL_LOCAL_MAX_LEN + 1} اتقبل وهو فوق الحد")
        failures += 1
    if failures == 0:
        print("✅ حد الطول (64 يعدي / 65 يترفض)")
    return failures


def main() -> int:
    failures = check_email_generation() + check_name_rejection() + check_length_boundary()
    if failures:
        print(f"\n❌ {failures} حالة فشلت.")
        return 1
    print("\n✅ كله عدّى.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
