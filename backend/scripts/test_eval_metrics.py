"""
اختبار أوفلاين لمقاييس التقييم (app/eval/metrics.py) — من غير DB ولا شبكة.

طريقة التشغيل (من فولدر backend/، والـvenv مفعّلة):
    python -m scripts.test_eval_metrics

اللي بيغطيه: حساب hit/MRR/precision/recall على حالات حدّية (قايمة فاضية،
مستند صح في الآخر، k أكبر من عدد النتايج، مستندين متوقعين). أي خطأ هنا بيطلع
أرقام تقييم غلط من غير ما حد ياخد باله.

الـexit code: 0 لو كله عدّى، 1 لو أي حالة فشلت.
"""

import sys

from app.eval.metrics import (
    hit_at_k,
    mean,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)

RIGHT = ("property-listings", "1.0")
OTHER = ("company-info-support", "1.0")
# هوية نسخة قديمة اصطناعية (مش موجودة في الداتابيز) — عشان الاختبار يفضل مستقل عن البيانات.
OLD_VERSION = ("payment-policies", "1999.1")
EXPECTED = frozenset({RIGHT})

# (اسم الحالة، دالة، المتوقع) — الدالة بتستقبل ranked وترجّع رقم/بوليان.
CASES: list[tuple[str, object, object]] = [
    ("hit: المستند الصح في المركز الأول", hit_at_k([RIGHT, OTHER], EXPECTED, 5), True),
    ("hit: المستند الصح في المركز التالت", hit_at_k([OTHER, OTHER, RIGHT], EXPECTED, 5), True),
    ("hit: المستند الصح بعد حدود k", hit_at_k([OTHER, OTHER, RIGHT], EXPECTED, 2), False),
    ("hit: قايمة فاضية", hit_at_k([], EXPECTED, 5), False),
    ("hit: نسخة قديمة مش بديل عن الجديدة", hit_at_k([OLD_VERSION], frozenset({("payment-policies", "2026.1")}), 5), False),

    ("rr: المركز الأول", reciprocal_rank([RIGHT, OTHER], EXPECTED), 1.0),
    ("rr: المركز التاني", reciprocal_rank([OTHER, RIGHT], EXPECTED), 0.5),
    ("rr: مفيش نتيجة صحيحة", reciprocal_rank([OTHER, OTHER], EXPECTED), 0.0),
    ("rr: قايمة فاضية", reciprocal_rank([], EXPECTED), 0.0),

    ("precision: كل النتايج صح", precision_at_k([RIGHT, RIGHT], EXPECTED, 5), 1.0),
    ("precision: نص النتايج", precision_at_k([RIGHT, OTHER], EXPECTED, 5), 0.5),
    ("precision: مفيش نتايج", precision_at_k([], EXPECTED, 5), 0.0),
    ("precision: القسمة على اللي رجع فعلاً مش على k", precision_at_k([RIGHT], EXPECTED, 5), 1.0),

    ("recall: مستند واحد مطلوب", recall_at_k([RIGHT, OTHER], EXPECTED, 5), 1.0),
    ("recall: مستندين مطلوبين وواحد رجع", recall_at_k([RIGHT, OTHER], frozenset({RIGHT, OTHER}), 5), 1.0),
    ("recall: مفيش مستندات متوقعة", recall_at_k([RIGHT], frozenset(), 5), 0.0),

    ("mean: قايمة فاضية", mean([]), 0.0),
    ("mean: متوسط عادي", mean([1.0, 0.0]), 0.5),
]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    failures = 0
    for name, actual, expected in CASES:
        if actual != expected:
            print(f"❌ {name}: النتيجة {actual!r} متوقع {expected!r}")
            failures += 1
    if failures:
        print(f"\n❌ {failures} من {len(CASES)} حالة فشلت.")
        return 1
    print(f"✅ {len(CASES)} حالة في مقاييس التقييم")
    return 0


if __name__ == "__main__":
    sys.exit(main())
