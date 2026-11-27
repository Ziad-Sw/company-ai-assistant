"""
اختبار أوفلاين لمسار السؤال العام (general) — من غير DB ولا شبكة ولا quota.

طريقة التشغيل (من فولدر backend/، والـvenv مفعّلة):
    python -m scripts.test_general_query

بيغطي: parse الـcategory مع "general"، الـrouting (general → general_response)،
رد القدرات role-aware لكل الأدوار (مايسرّبش category ممنوعة)، رد التحية عبر LLM
مُmock، وترابط الـgraph، وإن general بيتخطّى check_permission وretrieve فعلاً.

الـexit code: 0 لو كله عدّى، 1 لو أي حالة فشلت.
"""

import asyncio
import sys

import app.agent.graph as graph_mod
from app.agent import nodes
from app.agent.nodes import (
    parse_category_decision,
    parse_decided_category,
    route_after_category,
)
from app.rag.retrieval import ALL_CATEGORIES, resolve_categories

failures = 0


def check(condition: bool, message: str) -> None:
    global failures
    if not condition:
        failures += 1
        print(f"❌ {message}")


def check_parse() -> None:
    cases = [
        ("general", (None, True)),
        ("  general.\n", (None, True)),
        ("Answer: general", (None, True)),
        ("none", (None, False)),
        ("property_listings", ("property_listings", False)),
        ("payment_policies", ("payment_policies", False)),
        ("villa_specs", (None, False)),
        ("", (None, False)),
    ]
    for raw, expected in cases:
        check(parse_category_decision(raw) == expected, f"parse_category_decision({raw!r}) = {parse_category_decision(raw)} متوقع {expected}")
    # العقد القديم: parse_decided_category بيرجع الـcategory بس (general/none → None).
    check(parse_decided_category("general") is None, "parse_decided_category('general') لازم يكون None")
    check(parse_decided_category("property_listings") == "property_listings", "parse_decided_category('property_listings')")
    print("✅ parse (general/none/categories)")


def check_routing() -> None:
    check(route_after_category({"is_general": True}) == "general", "route_after_category(is_general=True) لازم 'general'")
    check(route_after_category({"is_general": False}) == "check_permission", "route_after_category(is_general=False) لازم 'check_permission'")
    print("✅ routing (general → general_response)")


def _capture_writer(store: list) -> None:
    nodes.get_stream_writer = lambda: store.append  # type: ignore[assignment]


async def _run_general(state: dict) -> str:
    tokens: list = []
    _capture_writer(tokens)
    await nodes.general_response(state)
    return "".join(t["text"] for t in tokens if t.get("type") == "token")


def check_capability_role_aware() -> None:
    """لكل دور: رد القدرات بيسرد بس الـcategories المسموحة — مفيش تسريب لممنوعة."""
    question_en = "What can you help me with?"
    question_ar = "إيه اللي تقدر تساعدني فيه؟"
    for role in ("sales", "hr", "admin"):
        allowed = set(resolve_categories(role, None))
        for question, arabic in ((question_en, False), (question_ar, True)):
            text = asyncio.run(_run_general({
                "user_id": "00000000-0000-0000-0000-000000000000", "role": role,
                "question": question, "history": [], "model": "x", "is_general": True,
            }))
            for category in ALL_CATEGORIES:
                label = nodes._CATEGORY_LABELS[category][1 if arabic else 0]
                if category in allowed:
                    check(label in text, f"[{role}/{arabic}] الـlabel '{label}' لازم يظهر (مسموح)")
                else:
                    check(label not in text, f"[{role}/{arabic}] الـlabel '{label}' اتسرّب (ممنوع على {role})")
    print("✅ رد القدرات role-aware (sales/hr/admin، عربي+إنجليزي، بدون تسريب)")


async def _fake_stream(model, messages):
    for piece in ("Hello", " there", "!"):
        yield piece


def check_greeting_uses_llm() -> None:
    nodes.stream_chat_completion = _fake_stream  # type: ignore[assignment]
    text = asyncio.run(_run_general({
        "user_id": "00000000-0000-0000-0000-000000000000", "role": "sales",
        "question": "Good morning", "history": [], "model": "x", "is_general": True,
    }))
    check(text == "Hello there!", f"رد التحية = {text!r} متوقع 'Hello there!'")
    print("✅ رد التحية عبر LLM (stream)")


def check_graph_wiring() -> None:
    edges = {(e.source, e.target) for e in graph_mod.build_graph().get_graph().edges}
    check(("decide_category", "general_response") in edges, "حافة decide_category → general_response ناقصة")
    check(("decide_category", "check_permission") in edges, "حافة decide_category → check_permission ناقصة")
    check(("general_response", "__end__") in edges, "حافة general_response → END ناقصة")
    print("✅ ترابط الـgraph (decide_category → general_response/check_permission)")


def check_general_bypasses_permission_and_retrieve() -> None:
    """تشغيل فعلي: decide_category عام + check_permission/retrieve بيرموا لو اتندوا."""
    async def fake_decide(state):
        return {"decided_category": None, "is_general": True}

    def boom(*args, **kwargs):
        raise AssertionError("check_permission/retrieve ماينفعش يتندوا في المسار العام")

    graph_mod.decide_category = fake_decide  # type: ignore[assignment]
    graph_mod.check_permission = boom  # type: ignore[assignment]
    graph_mod.retrieve = boom  # type: ignore[assignment]
    nodes.stream_chat_completion = _fake_stream  # type: ignore[assignment]

    writer_payloads: list = []
    stream_text: list = []
    _capture_writer(writer_payloads)

    async def run_stream():
        graph = graph_mod.build_graph(None)
        state = {
            "user_id": "00000000-0000-0000-0000-000000000000", "role": "hr",
            "question": "Good morning", "conversation_id": None, "model": "x",
        }
        async for mode, chunk in graph.astream(state, stream_mode=["custom"]):
            if mode == "custom" and chunk.get("type") == "token":
                stream_text.append(chunk["text"])

    try:
        asyncio.run(run_stream())
        # الـwriter مُmock (بيكتب لـwriter_payloads مش للـstream)، فالـtokens هنا.
        ok = "".join(p["text"] for p in writer_payloads if p.get("type") == "token") == "Hello there!"
    except AssertionError as exc:
        ok = False
        print(f"  الـboom اتندى: {exc}")
    check(ok, "المسار العام لازم يعدّي من غير ما يلمس check_permission/retrieve")
    print("✅ general بيتخطّى check_permission وretrieve (end-to-end)")


def main() -> int:
    check_parse()
    check_routing()
    check_capability_role_aware()
    check_greeting_uses_llm()
    check_graph_wiring()
    check_general_bypasses_permission_and_retrieve()
    if failures:
        print(f"\n❌ {failures} فشل.")
        return 1
    print("\n✅ كله عدّى.")
    return 0


if __name__ == "__main__":
    sys.exit(main())