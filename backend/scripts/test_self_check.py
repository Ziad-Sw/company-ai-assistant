"""
اختبار أوفلاين لـself-check node (هل الـchunks فيها إجابة فعلية) — من غير DB ولا شبكة.

طريقة التشغيل (من فولدر backend/، والـvenv مفعّلة):
    python -m scripts.test_self_check

اللي بيغطيه: نطاق الشك اللي بيتدفع فيه LLM call (حد الصلة 0.60 → الثقة 0.70)،
parse رد الموديل (YES/NO/غير مفهوم)، الـrouting بعد الـnode، وترابط الـgraph
إن self_check بين retrieve وrespond فعلًا.

الـexit code: 0 لو كله عدّى، 1 لو أي حالة فشلت.
"""

import sys

from app.agent.graph import build_graph
from app.agent.nodes import (
    RETRIEVAL_RELEVANCE_THRESHOLD,
    SELF_CHECK_TRUSTED_SCORE,
    needs_self_check,
    parse_answerable,
    route_after_retrieve,
    route_after_self_check,
)

# (الدرجة، هل محتاج self-check؟) — النطاق [0.60, 0.70) بس.
BAND_CASES = [
    (0.5113, False),  # off-topic ≤ الحد الأدنى المقاس → الـretrieval أصلاً "مش لاقي"
    (0.5999, False),
    (RETRIEVAL_RELEVANCE_THRESHOLD, True),  # عند الحد بالظبط → نشك
    (0.6275, True),  # الحالة المسجّلة (عقارات تجارية) — سبب وجود الـnode
    (0.6999, True),
    (SELF_CHECK_TRUSTED_SCORE, False),  # عند الثقة → مش محتاج تحقق
    (0.7074, False),  # أول درجة on-topic في القياس
    (0.95, False),
]

# (رد الموديل، المتوقع) — None = غير مفهوم (الكولر بيعمل fail-open).
PARSE_CASES = [
    ("YES", True),
    ("yes", True),
    ("YES.", True),
    (" `YES` ", True),
    ("NO", False),
    ("no.", False),
    ("NO!", False),
    ("", None),
    ("MAYBE", None),
    ("مش متأكد", None),
]


def fail(message: str) -> None:
    print(f"❌ {message}")


def check_band() -> int:
    """حد الصلة والثقة هما اللي بيحددوا استهلاك الـquota — أي انحراف هنا مكلف."""
    failures = 0
    for score, expected in BAND_CASES:
        actual = needs_self_check(score)
        if actual != expected:
            fail(f"needs_self_check({score}) = {actual} متوقع {expected}")
            failures += 1
    if failures == 0:
        print(f"✅ {len(BAND_CASES)} حالة نطاق")
    return failures


def check_parse() -> int:
    failures = 0
    for raw, expected in PARSE_CASES:
        actual = parse_answerable(raw)
        if actual != expected:
            fail(f"parse_answerable({raw!r}) = {actual} متوقع {expected}")
            failures += 1
    if failures == 0:
        print(f"✅ {len(PARSE_CASES)} حالة parse")
    return failures


def check_routing() -> int:
    """مخرج كل حافة شرطية — الـlabel لازم يطابق الـmapping في graph.py."""
    failures = 0
    if route_after_retrieve({"retrieval_ok": True}) != "verify":
        fail("route_after_retrieve(retrieval_ok=True) مش 'verify'")
        failures += 1
    if route_after_retrieve({"retrieval_ok": False}) != "not_found":
        fail("route_after_retrieve(retrieval_ok=False) مش 'not_found'")
        failures += 1
    if route_after_self_check({"answerable": True}) != "respond":
        fail("route_after_self_check(answerable=True) مش 'respond'")
        failures += 1
    if route_after_self_check({"answerable": False}) != "not_found":
        fail("route_after_self_check(answerable=False) مش 'not_found'")
        failures += 1
    if failures == 0:
        print("✅ 4 حالات routing")
    return failures


def check_graph_wiring() -> int:
    """self_check لازم يقع بين retrieve وrespond — ولو الشبك اتغيّر الاختبار يفشل."""
    drawable = build_graph().get_graph()
    edges = {(edge.source, edge.target) for edge in drawable.edges}
    failures = 0
    for source, target in (("retrieve", "self_check"), ("self_check", "respond")):
        if (source, target) not in edges:
            fail(f"حافة ناقصة في الـgraph: {source} → {target}")
            failures += 1
    if failures == 0:
        print("✅ ترابط الـgraph (retrieve → self_check → respond)")
    return failures


def main() -> int:
    failures = check_band() + check_parse() + check_routing() + check_graph_wiring()
    if failures:
        print(f"\n❌ {failures} حالة فشلت.")
        return 1
    print("\n✅ كله عدّى.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
