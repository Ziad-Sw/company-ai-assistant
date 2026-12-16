"""
تقييم RAGAS على golden dataset (PRD §9 / Tech-Stack §7).

يقيس أربع مقاييس: faithfulness، answer relevancy، context precision، context recall.

منهجية العمل:
- يُشغَّل كل سؤال من الـgolden dataset عبر مسار الاسترجاع+tوليد الفعلي للـagent
  (`build_graph(None)` puis `astream`) لالتقاط الرد المولَّد والسياقات المسترجعة فعلاً.
- تُثبّت الـcategory المتوقعة من الـdataset في الـstate (عبر تعديل `decide_category`)
  لعزل جودة الـRAG عن دقة التوجيه — نفس الفلسفة المتّبعة في `scripts/evaluate_retrieval.py`
  (الـcategory هنا هي الصح المتوقع، مش قرار الموديل).
- التوليد (respond) يستخدم موديل مجاني على OpenRouter (يُحسب من الحد اليومي).
- القاضي (RAGAS judge) يستخدم موديل مجاني منفصل على OpenRouter أيضًا.
- المقاييس التي تحتاج مرجع (context precision/recall) تُستمد من `backend/eval/ragas_references.json`.

مفاتيح البيئة المطلوبة: OPENROUTER_API_KEY (في backend/.env).

طريقة التشغيل (من فولدر backend/):
    python -m scripts.evaluate_ragas [--limit N]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

import httpx
import openai
from openai import RateLimitError

from app.agent.graph import build_graph
import app.agent.graph as graph_mod
from app.llm.openrouter_client import choose_default_model, list_free_models

from ragas.dataset_schema import SingleTurnSample
from ragas.embeddings import embedding_factory
from ragas.metrics.collections import (
    AnswerRelevancy,
    ContextPrecision,
    ContextRecall,
    Faithfulness,
)
from ragas.llms import llm_factory

BACKEND = Path(__file__).resolve().parents[1]
DATASET_PATH = BACKEND / "eval" / "golden_dataset.json"
REFERENCES_PATH = BACKEND / "eval" / "ragas_references.json"

# القاضي عبر Gemini (free tier منفصل، لا يُحسب من حد OpenRouter) لتوفير الحصة.
# موديل التوليد بيتختار من نفس فلتر المنتج (مجاني فعلاً + tools + نص + context
# كافي) وبيستخدم نفس fallback/quarantine بتاع الـruntime — مش اسم ثابت ممكن
# يختفي من قائمة الموديلات المجانية.
JUDGE_MODEL = "gemini-3.8-flash"

SUBSET_IDS = ["PP-01", "PP-03", "CI-01"]

# الأعمدة التي يتوقعها كل مقياس من RAGAS v2 (بناءً على required_columns لكل مقياس).
_METRIC_COLUMNS = {
    "faithfulness": ["user_input", "response", "retrieved_contexts"],
    "answer_relevancy": ["user_input", "response"],
    "context_precision": ["user_input", "retrieved_contexts", "reference"],
    "context_recall": ["user_input", "retrieved_contexts", "reference"],
}


def openrouter_used() -> int:
    with httpx.Client(timeout=20) as c:
        r = c.get(
            "https://openrouter.ai/api/v1/key",
            headers={"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}"},
        )
        r.raise_for_status()
        return r.json()["data"]["free_model_daily_requests"]["used"]


async def retry_async(fn, attempts: int = 6, base_delay: float = 8.0, label: str = "call"):
    """يُعيد النداء عند تقنين المعدل (429) من الموديلات المجانية المشتركة."""
    last_exc = None
    for attempt in range(1, attempts + 1):
        try:
            return await fn()
        except (RateLimitError, httpx.HTTPStatusError) as exc:
            last_exc = exc
            if attempt < attempts:
                wait = base_delay * attempt
                print(f"  [{label}] معدل مُقتنّى (429)، إعادة المحاولة بعد {wait}s (محاولة {attempt}/{attempts})")
                await asyncio.sleep(wait)
    raise last_exc


def load_cases() -> list[dict]:
    return json.loads(DATASET_PATH.read_text(encoding="utf-8"))["cases"]


def load_references() -> dict[str, str]:
    return json.loads(REFERENCES_PATH.read_text(encoding="utf-8"))


def patch_decide_category(golden_category: str) -> None:
    """يعدّل decide_category ليُرجّع المرحلة المتوقعة من الـdataset (عزل الاسترجاع عن التوجيه)."""
    async def _patched(state) -> dict:
        return {"decided_category": golden_category}
    graph_mod.decide_category = _patched  # type: ignore[assignment]


async def select_generation_model() -> str:
    """يختار موديل التوليد من نفس قائمة/فلتر المنتج — ويفشل بوضوح لو مفيش مؤهل."""
    model = choose_default_model(await list_free_models())
    if model is None:
        raise RuntimeError("مفيش موديل OpenRouter مجاني مؤهل للتوليد دلوقتي — راجع GET /models.")
    return model


async def run_agent(
    question: str, role: str, category: str | None, model: str
) -> tuple[str, list[str]]:
    """يוצר رد + سياقات عبر مسار الـagent الفعلي (بدون write للداتابيز)."""
    patch_decide_category(category if category else "property_listings")
    graph = build_graph(None)
    state: dict = {
        "user_id": "00000000-0000-0000-0000-000000000000",
        "role": role,
        "question": question,
        "conversation_id": None,
        "model": model,
        "_golden_category": category,
    }
    answer_parts: list[str] = []
    final_state: dict = {}

    async def _run_stream():
        nonlocal final_state
        async for mode, chunk in graph.astream(
            state,
            config={"configurable": {"thread_id": "eval-" + os.urandom(8).hex()}},
            stream_mode=["custom", "values"],
        ):
            if mode == "values":
                final_state = chunk
            elif mode == "custom" and chunk.get("type") == "token":
                answer_parts.append(chunk["text"])

    await retry_async(_run_stream, label="generation")
    answer = "".join(answer_parts).strip()
    contexts = [c.content for c in final_state.get("retrieved_chunks", [])]
    return answer, contexts


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=len(SUBSET_IDS),
                        help="أقصى عدد أسئلة يُشغَّل (يُقلل استهلاك quota)")
    parser.add_argument("--ids", type=str, default=None,
                        help="قائمة معرّفات محددة مفصولة بفاصلة (تتجاوز --limit، مثال: PP-03,CI-01)")
    args = parser.parse_args()

    cases = {c["id"]: c for c in load_cases()}
    references = load_references()
    if args.ids:
        ids = [i.strip() for i in args.ids.split(",") if i.strip() in cases]
    else:
        ids = [i for i in SUBSET_IDS if i in cases][: args.limit]

    # القاضي (RAGAS judge) عبر Gemini free tier — منفصل تماماً عن حد OpenRouter،
    # فالتكلفة الوحيدة على OpenRouter هي التوليد (1 طلب/سؤال).
    gemini_client = openai.AsyncOpenAI(
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        api_key=os.environ["GEMINI_API_KEY"],
    )
    judge = llm_factory(model=JUDGE_MODEL, provider="openai", client=gemini_client)
    judge_embeddings = embedding_factory(
        model="gemini-embedding-001", provider="openai", client=gemini_client, interface="modern"
    )

    metrics = [
        Faithfulness(llm=judge),
        AnswerRelevancy(llm=judge, embeddings=judge_embeddings),
        ContextPrecision(llm=judge),
        ContextRecall(llm=judge),
    ]

    generation_model = await select_generation_model()
    print(f"Generation model: {generation_model}")

    before = openrouter_used()
    print(f"OpenRouter free-model requests used BEFORE: {before}")

    rows = []
    for case_id in ids:
        case = cases[case_id]
        print(f"\n=== {case_id} ({case['category']}) ===")
        print(f"Q: {case['question']}")
        answer, contexts = await run_agent(
            case["question"], case["role"], case["category"], generation_model
        )
        print(f"A: {answer[:200]}")
        print(f"contexts: {len(contexts)}")
        sample = SingleTurnSample(
            user_input=case["question"],
            response=answer,
            retrieved_contexts=contexts,
            reference=references.get(case_id, ""),
        )
        sample_dict = {
            "user_input": sample.user_input,
            "response": sample.response,
            "retrieved_contexts": sample.retrieved_contexts,
            "reference": sample.reference,
        }
        scores = {}
        for metric in metrics:
            name = metric.name
            cols = _METRIC_COLUMNS.get(name, list(sample_dict.keys()))
            kwargs = {k: v for k, v in sample_dict.items() if k in cols}

            async def _score(m=metric, kw=kwargs):
                return await m.ascore(**kw)

            try:
                mr = await retry_async(_score, label=name)
                scores[name] = float(getattr(mr, "value", mr))
            except Exception as exc:  # noqa: BLE001 — مقياس واحد لا يفسد الجلسة
                scores[name] = None
                print(f"  [{name}] خطأ: {exc!r}")
        rows.append({"id": case_id, "question": case["question"], **scores})
        print("scores:", {k: (round(v, 3) if isinstance(v, float) else v) for k, v in scores.items()})

    after = openrouter_used()
    print(f"\nOpenRouter free-model requests used AFTER: {after} (delta={after - before})")

    # دمج مع نتائج التشغيلات السابقة (نفس الـid يتحدّث، الجديد يتضاف) عشان
    # كل تشغيل جزئي يبني عليه بدل ما يمسح اللي قبله.
    out_path = BACKEND / "eval" / "ragas_results.json"
    merged_rows: dict[str, dict] = {}
    if out_path.exists():
        try:
            for prev in json.loads(out_path.read_text(encoding="utf-8")).get("results", []):
                merged_rows[prev["id"]] = prev
        except (json.JSONDecodeError, KeyError):
            pass
    for row in rows:
        merged_rows[row["id"]] = row

    out = {
        "judge_model": JUDGE_MODEL,
        "generation_model": generation_model,
        "openrouter_used_before": before,
        "openrouter_used_after": after,
        "openrouter_calls_used": after - before,
        "questions": len(merged_rows),
        "results": list(merged_rows.values()),
    }
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nتم حفظ النتائج في {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

