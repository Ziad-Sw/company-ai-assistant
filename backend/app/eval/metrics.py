"""
مقاييس تقييم الاسترجاع — دوال خالصة (من غير DB ولا شبكة) عشان تتختبر أوفلاين.

الهوية المستخدمة هي (doc_id, version) مش doc_id لوحده: نفس المستند ليه نسخ
متعددة، والنسخة القديمة في الـretrieval تعتبر **غير ذات صلة** — ده بالظبط
سيناريو تضارب النسخ اللي PRD قسم 7 بيطلبه.

الـranked هو ترتيب الأحداثيات زي ما رجعت من الـretrieval (الأقرب الأول).
"""

from __future__ import annotations

# هوية مستند: (doc_id, version) — النسخة جزء من الهوية مش تفصيلة عرض.
DocumentKey = tuple[str, str]


def hit_at_k(ranked: list[DocumentKey], expected: frozenset[DocumentKey], k: int) -> bool:
    """هل فيه chunk واحد على الأقل من مستند متوقع ضمن أول k نتائج؟"""
    return any(item in expected for item in ranked[:k])


def reciprocal_rank(ranked: list[DocumentKey], expected: frozenset[DocumentKey]) -> float:
    """1/ترتيب أول نتيجة صحيحة (0 لو مفيش) — بيعاقب المستند الصح اللي رجع متأخر."""
    for position, item in enumerate(ranked, start=1):
        if item in expected:
            return 1 / position
    return 0.0


def precision_at_k(ranked: list[DocumentKey], expected: frozenset[DocumentKey], k: int) -> float:
    """نسبة النتائج الصحيحة من اللي رجع فعلاً — بتكشف نسخة قديمة أو chunks مالها علاقة."""
    window = ranked[:k]
    if not window:
        return 0.0
    return sum(1 for item in window if item in expected) / len(window)


def recall_at_k(ranked: list[DocumentKey], expected: frozenset[DocumentKey], k: int) -> float:
    """نسبة المستندات المتوقعة اللي ظهرت (مهم للسؤال اللي محتاج أكتر من مستند)."""
    if not expected:
        return 0.0
    found = {item for item in ranked[:k] if item in expected}
    return len(found) / len(expected)


def mean(values: list[float]) -> float:
    """المتوسط — 0.0 على القايمة الفاضية بدل ZeroDivisionError."""
    return sum(values) / len(values) if values else 0.0
