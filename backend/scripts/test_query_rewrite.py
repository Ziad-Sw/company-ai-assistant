"""
اختبار أوفلاين لإعادة صياغة السؤال (query rewriting) + اختيار الـtool.

طريقة التشغيل (من فولدر backend/، والـvenv مفعّلة):
    python -m scripts.test_query_rewrite

كل فحوصات الـLLM بتتعمل patch بـAsyncMock — مفيش أي request حقيقي ولا DB ولا
quota. الـexit code: 0 لو كله نجح، 1 لو أي فحص فشل.
"""

import asyncio
import sys
from collections.abc import Callable
from unittest.mock import AsyncMock, patch

from openai import APIError

from app.agent.nodes import (
    REWRITE_MAX_CHARS,
    parse_rewritten_question,
    rewrite_question,
    select_action,
)
from app.agent.tools import cancelled_message, select_tool

ORIGINAL = "وكم سعرها؟"
REWRITTEN = "كم سعر أرخص فيلا في مارينا هايتس؟"
HISTORY = [
    {"role": "user", "content": "إيه أنواع الوحدات في مارينا هايتس؟"},
    {"role": "assistant", "content": "فيه شقق وفيلات بمساحات مختلفة."},
]


def check_parse_rewritten_question() -> bool:
    checks = [
        ("فاضي → الأصلي", parse_rewritten_question("", ORIGINAL) == ORIGINAL),
        ("ORIGINAL → الأصلي", parse_rewritten_question("ORIGINAL", ORIGINAL) == ORIGINAL),
        (
            "prefix + backticks + whitespace",
            parse_rewritten_question(f"  Rewritten Question: `{REWRITTEN}`\n", ORIGINAL) == REWRITTEN,
        ),
        ("سؤال مستقل → زي ما هو", parse_rewritten_question(REWRITTEN, ORIGINAL) == REWRITTEN),
        (
            "أطول من الحد → الأصلي",
            parse_rewritten_question("x" * (REWRITE_MAX_CHARS + 1), ORIGINAL) == ORIGINAL,
        ),
    ]
    return _report(checks)


def check_select_tool() -> bool:
    checks = [
        ("عربي: تذكرة", (select_tool("محتاج أعمل تذكرة IT") or None) is not None),
        ("إنجليزي: create a ticket", (select_tool("please create a ticket for my laptop") or None) is not None),
        ("سؤال عادي → None", select_tool("What is the ticket policy?") is None),
        ("سؤال طقس → None", select_tool("What's the weather like today?") is None),
        (
            "رسالة إلغاء عربي",
            cancelled_message("محتاج تذكرة") == "تم إلغاء العملية بناءً على طلبك.",
        ),
        ("رسالة إلغاء إنجليزي", cancelled_message("I need a ticket") == "Action cancelled at your request."),
    ]
    return _report(checks)


def check_select_action() -> bool:
    ticket = select_action({"question": "محتاج أعمل تذكرة IT"})
    normal = select_action({"question": "What's the weather like today?"})
    checks = [
        ("tool = create_it_ticket", ticket["pending_tool"] == "create_it_ticket"),
        ("arguments فيها subject/description", set(ticket["pending_tool_arguments"]) == {"subject", "description"}),
        ("سؤال عادي → None", normal["pending_tool"] is None and normal["pending_tool_arguments"] == {}),
    ]
    return _report(checks)


async def check_rewrite_question() -> bool:
    results = []

    # أول دور: مفيش history → مفيش LLM call خالص.
    with patch("app.agent.nodes.complete_chat", new=AsyncMock()) as complete:
        result = await rewrite_question({"question": ORIGINAL, "history": [], "model": "test-model"})
        results.append(("بدون history → الأصلي بدون LLM", result == {"standalone_question": ORIGINAL}))
        results.append(("complete_chat ماتناداش", complete.await_count == 0))

    # history + رد صالح → السؤال المعاد صياغته.
    with patch(
        "app.agent.nodes.complete_chat", new=AsyncMock(return_value=REWRITTEN)
    ) as complete:
        result = await rewrite_question({"question": ORIGINAL, "history": HISTORY, "model": "test-model"})
        results.append(("history + رد صالح → المعاد صياغته", result == {"standalone_question": REWRITTEN}))
        results.append(("complete_chat اتنادى مرة", complete.await_count == 1))

    # فشل النداء → fail-open للأصلي (مش استثناء بيوقف الموظف).
    with patch(
        "app.agent.nodes.complete_chat",
        new=AsyncMock(side_effect=APIError("boom", request=None, body=None)),
    ):
        result = await rewrite_question({"question": ORIGINAL, "history": HISTORY, "model": "test-model"})
        results.append(("فشل النداء → الأصلي", result == {"standalone_question": ORIGINAL}))

    return _report(results)


def _report(checks: list[tuple[str, bool]]) -> bool:
    for label, passed in checks:
        print(f"  [{'PASS' if passed else 'FAIL'}] {label}")
    return all(passed for _, passed in checks)


def run_cases() -> int:
    cases: list[tuple[str, Callable[[], bool]]] = [
        ("parse_rewritten_question", check_parse_rewritten_question),
        ("select_tool / cancelled_message", check_select_tool),
        ("select_action", check_select_action),
        ("rewrite_question (async, LLM patched)", lambda: asyncio.run(check_rewrite_question())),
    ]
    failed = 0
    for title, case in cases:
        print(f"\n=== {title} ===")
        passed = case()
        failed += not passed
        print(f"  → {'PASS' if passed else 'FAIL'}")
    print(f"\n{len(cases) - failed}/{len(cases)} passed")
    return failed


def main() -> None:
    # على Windows، لما الـoutput يتعمله redirect/pipe بيبقى cp1252 وبيقع مع العربي.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(1 if run_cases() else 0)


if __name__ == "__main__":
    main()
