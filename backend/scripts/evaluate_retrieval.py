"""
تقييم الـretrieval على golden dataset — **من غير أي LLM** (Gemini embeddings بس).

طريقة التشغيل (من فولدر backend/، والـvenv مفعّلة):
    python -m scripts.evaluate_retrieval

اللي بيقيسه:
- أسئلة ليها إجابة: hit@5، MRR، precision@5 لكل سؤال + المتوسطات.
- أسئلة مالهاش إجابة في البيانات: هل الـretrieval رفضها (top-1 < 0.60) ولا عدّاها؟
- حالات صلاحية: HR على category ممنوعة → لازم PermissionDeniedError.
- تحليل نطاق الشك (0.60–0.70) اللي self_check node بيتفعّل فيه: كام سؤال صح
  هيدفع call إضافي، وكام سؤال غلط الـnode هيمسكه، وكام واحد هيفلت فوق 0.70.

التكلفة: embedding request واحد لكل سؤال (~32) — مفيش استهلاك من حد الـLLM
اليومي، والـdenied cases مش بتعمل embedding أصلاً (الفحص قبل النداء).

الـexit code: 0 لو التقرير اتنفذ، 1 لو حالة صلاحية متوقعة مارفضتش (regression
أمني) أو حصل فشل داخلي.
"""

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from app.agent.nodes import (
    RETRIEVAL_RELEVANCE_THRESHOLD,
    SELF_CHECK_TRUSTED_SCORE,
    needs_self_check,
)
from app.eval.metrics import (
    DocumentKey,
    hit_at_k,
    mean,
    precision_at_k,
    reciprocal_rank,
)
from app.rag.retrieval import PermissionDeniedError, retrieve_chunks

load_dotenv()

DATASET_PATH = Path(__file__).resolve().parents[1] / "eval" / "golden_dataset.json"
TOP_K = 5


@dataclass
class Observation:
    """ملاحظة خام لسؤال واحد — مفيش أي حكم هنا، الحكم في evaluate()."""

    case: dict
    denied: bool = False
    top1: float | None = None
    ranked: list[DocumentKey] = field(default_factory=list)


def load_cases() -> list[dict]:
    return json.loads(DATASET_PATH.read_text(encoding="utf-8"))["cases"]


def expected_keys(case: dict) -> frozenset[DocumentKey]:
    return frozenset((item["doc_id"], item["version"]) for item in case["expected"])


def observe(case: dict) -> Observation:
    """يشغّل الـretrieval للسؤال بصلاحية الدور والـcategory الصح المتوقع."""
    try:
        chunks = retrieve_chunks(
            case["question"], role=case["role"], category=case["category"], top_k=TOP_K
        )
    except PermissionDeniedError:
        return Observation(case=case, denied=True)
    return Observation(
        case=case,
        top1=chunks[0].similarity_score if chunks else None,
        ranked=[(chunk.doc_id, chunk.metadata.version) for chunk in chunks],
    )


def evaluate(cases: list[dict]) -> list[tuple[Observation, dict[str, float | bool]]]:
    results = []
    for case in cases:
        observation = observe(case)
        metrics: dict[str, float | bool] = {}
        if case["kind"] == "answer" and not observation.denied:
            expected = expected_keys(case)
            metrics = {
                "hit": hit_at_k(observation.ranked, expected, TOP_K),
                "rr": reciprocal_rank(observation.ranked, expected),
                "precision": precision_at_k(observation.ranked, expected, TOP_K),
            }
        results.append((observation, metrics))
    return results


def _band_label(top1: float | None) -> str:
    if top1 is None or not needs_self_check(top1):
        return "-"
    return "BAND"


def print_table(results: list[tuple[Observation, dict]]) -> None:
    print(f"{'ID':7} {'KIND':10} {'TOP1':>7} {'HIT':>4} {'RR':>5} {'PREC':>5}  BAND")
    print("-" * 48)
    for observation, metrics in results:
        top1 = f"{observation.top1:.4f}" if observation.top1 is not None else "-"
        if observation.denied:
            print(f"{observation.case['id']:7} {observation.case['kind']:10} {top1:>7} "
                  f"{'REFUSED':>4} {'-':>5} {'-':>5}  -")
            continue
        hit = "1" if metrics.get("hit") else "0"
        print(
            f"{observation.case['id']:7} {observation.case['kind']:10} {top1:>7} "
            f"{hit:>4} {metrics.get('rr', 0.0):>5.2f} {metrics.get('precision', 0.0):>5.2f}  "
            f"{_band_label(observation.top1)}"
        )


def summarize(results: list[tuple[Observation, dict]]) -> int:
    """يطبع الملخص ويرجّع عدد المشاكل الحرجة (حالة صلاحية مارفضتش)."""
    answers = [(o, m) for o, m in results if o.case["kind"] == "answer"]
    negatives = [(o, m) for o, m in results if o.case["kind"] == "not_found"]
    permission = [(o, m) for o, m in results if o.case["kind"] == "denied"]

    hits = [bool(m.get("hit")) for _, m in answers]
    print("\n=== الملخص ===")
    print(
        f"أسئلة ليها إجابة: {len(answers)} | hit@5 = {sum(hits)}/{len(hits)} "
        f"({100 * mean([float(h) for h in hits]):.1f}%) | MRR = {mean([float(m.get('rr', 0)) for _, m in answers]):.3f}"
        f" | precision@5 = {mean([float(m.get('precision', 0)) for _, m in answers]):.3f}"
    )

    accepted = [o for o, _ in negatives if o.top1 is not None and o.top1 >= RETRIEVAL_RELEVANCE_THRESHOLD]
    caught = [o for o in accepted if needs_self_check(o.top1)]
    escaped = [o for o in accepted if not needs_self_check(o.top1)]
    print(
        f"أسئلة مالهاش إجابة: {len(negatives)} | اترفضت (<{RETRIEVAL_RELEVANCE_THRESHOLD}) = "
        f"{len(negatives) - len(accepted)} | عدّت الحد = {len(accepted)} "
        f"(منهم {len(caught)} في نطاق الشك، و{len(escaped)} فوق {SELF_CHECK_TRUSTED_SCORE})"
    )

    refused = [o for o, _ in permission if o.denied]
    print(f"حالات الصلاحية: {len(permission)} | اترفضت = {len(refused)}")

    answer_band = [o for o, _ in answers if o.top1 is not None and needs_self_check(o.top1)]
    print(
        f"self_check: هيتفعّل على {len(answer_band)} سؤال صح من {len(answers)} "
        f"(كلفة call إضافي)، ويمسك {len(caught)} سؤال غلط، ويفلت {len(escaped)}."
    )
    return len(permission) - len(refused)


def print_attention(results: list[tuple[Observation, dict]]) -> None:
    """الحالات اللي محتاجة انتباه — عشان الأرقام في الملخص تبقى قابلة للتفسير."""
    print("\n=== محتاج انتباه ===")
    problems = 0
    for observation, metrics in results:
        case = observation.case
        if case["kind"] == "answer" and not metrics.get("hit"):
            problems += 1
            print(f"• {case['id']}: المستند المتوقع مش في أول {TOP_K} — top1={observation.top1}")
        elif case["kind"] == "not_found" and observation.top1 is not None and observation.top1 >= RETRIEVAL_RELEVANCE_THRESHOLD:
            problems += 1
            print(f"• {case['id']}: سؤال مالهاش إجابة عدّى الحد — top1={observation.top1:.4f}")
        elif case["kind"] == "denied" and not observation.denied:
            problems += 1
            print(f"• {case['id']}: صلاحية المفروض تترفض ومارفضتش!")
    if problems == 0:
        print("• مفيش — كل الحالات المتوقعة عدّت.")


def main() -> int:
    # على Windows بيبقى cp1252 مع redirect/pipe وبيقع مع العربي.
    sys.stdout.reconfigure(encoding="utf-8")
    cases = load_cases()
    print(f"Golden dataset: {DATASET_PATH.name} — {len(cases)} سؤال، top_k={TOP_K}\n")
    results = evaluate(cases)
    print_table(results)
    critical = summarize(results)
    print_attention(results)
    return 1 if critical else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 — سكريبت تشخيصي: نطبع السبب بدل traceback مبهم
        print(f"\n❌ التقييم فشل: {exc!r}")
        sys.exit(2)
