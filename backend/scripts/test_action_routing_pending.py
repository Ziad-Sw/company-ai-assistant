"""
اختبارات أوفلاين لطلب الإجراء (tool intent) + حالة الموافقة المعلّقة + الدور الناقص.

طريقة التشغيل (من فولدر backend/، والـvenv مفعّلة):
    python -m scripts.test_action_routing_pending

الـgraph الحقيقي بيتشغّل بـInMemorySaver؛ الـLLM والـretriever والـtool run
متعمولهم patch بس. مفيش DB ولا شبكة ولا quota.

بيغطي:
  - طلب تذكرة إنجليزي/عربي طبيعي → interrupt حقيقي من tool_gate (بدون category LLM call).
  - سؤال معلومات عن التذكرة → general، من غير tool ولا interrupt.
  - approve ينفّذ الـtool مرة واحدة بهوية الـuser من الـauth، وapprove تاني → 409.
  - cancel ماينفّذش الـtool.
  - role غير مسموح للـtool → رفض واضح قبل أي approval.
  - GET /conversations/{id}: pending فقط من interrupt حقيقي؛ incomplete للدور
    اللي آخره user ومفيش pending؛ 404 لغير المالك.
"""

import asyncio
import sys
from dataclasses import replace
from datetime import datetime, timezone
from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi import HTTPException
from langgraph.checkpoint.memory import InMemorySaver

import app.agent.graph as graph_mod
from app.agent import nodes, tools
from app.agent.state import new_turn_state_defaults
from app.agent.tools import CREATE_IT_TICKET, ToolResult
from app.api import chat, conversations
from app.auth.dependencies import AuthenticatedUser
from app.db.conversation_store import ConversationSummary, StoredMessage

failures = 0
MODEL = "test/model:free"
EN_ACTION = "I need an IT ticket because my laptop will not connect"
AR_ACTION = "محتاج أعمل تذكرة IT للابتوب بتاعي"
EN_INFO = "How do I open an IT ticket?"
AR_INFO = "إزاي أفتح تذكرة IT؟"


def check(condition: bool, message: str) -> None:
    global failures
    if not condition:
        failures += 1
        print(f"[FAIL] {message}")


def _state(question: str, role: str, user_id) -> dict:
    return {
        **new_turn_state_defaults(),
        "user_id": user_id,
        "role": role,
        "question": question,
        "conversation_id": None,
        "model": MODEL,
    }


async def _run_turn(graph, question: str, role: str, user_id, thread_id) -> tuple[dict, object]:
    config = {"configurable": {"thread_id": str(thread_id)}}
    async for _mode, _chunk in graph.astream(
        _state(question, role, user_id), config=config, stream_mode=["values"]
    ):
        pass
    snapshot = await graph.aget_state(config)
    return snapshot.values, snapshot


def _install_fakes():
    calls = {"complete": 0, "tool": []}

    async def fake_complete(_model, _messages):
        calls["complete"] += 1
        return "general"

    async def fake_stream(_model, _messages):
        yield "Hello"

    def fake_run(state, arguments):
        calls["tool"].append((state["user_id"], arguments))
        return ToolResult(message="ticket created", data={"ticket_id": "test-ticket"})

    old_complete = nodes.complete_chat
    old_stream = nodes.stream_chat_completion
    old_tools = dict(tools.TOOLS)
    nodes.complete_chat = fake_complete  # type: ignore[assignment]
    nodes.stream_chat_completion = fake_stream  # type: ignore[assignment]
    tools.TOOLS["create_it_ticket"] = replace(CREATE_IT_TICKET, run=fake_run)

    def restore():
        nodes.complete_chat = old_complete
        nodes.stream_chat_completion = old_stream
        tools.TOOLS.clear()
        tools.TOOLS.update(old_tools)

    return calls, restore


def check_action_requests_reach_gate() -> None:
    calls, restore = _install_fakes()
    graph = graph_mod.build_graph(InMemorySaver())
    user_id = uuid4()
    try:
        for question in (EN_ACTION, AR_ACTION):
            thread_id = uuid4()
            values, snapshot = asyncio.run(_run_turn(graph, question, "sales", user_id, thread_id))
            check(values.get("pending_tool") == "create_it_ticket", f"tool intent lost: {question!r}")
            check(bool(snapshot.next), f"graph did not pause for approval: {question!r}")
            check(bool(getattr(snapshot, "interrupts", ())), f"no real interrupt: {question!r}")
            check(not calls["tool"], "tool executed before approval")
        check(calls["complete"] == 0, f"action requests made {calls['complete']} category LLM calls")
    finally:
        restore()
    print("[PASS] action requests reach approval gate without extra LLM call")


def check_informational_questions_do_not_use_tool() -> None:
    calls, restore = _install_fakes()
    graph = graph_mod.build_graph(InMemorySaver())
    user_id = uuid4()
    try:
        for question in (EN_INFO, AR_INFO):
            thread_id = uuid4()
            values, snapshot = asyncio.run(_run_turn(graph, question, "sales", user_id, thread_id))
            check(values.get("pending_tool") is None, f"informational question selected a tool: {question!r}")
            check(not snapshot.next, f"informational question paused: {question!r}")
            check(not calls["tool"], f"informational question executed tool: {question!r}")
        check(calls["complete"] == 2, f"informational questions should use category LLM twice, got {calls['complete']}")
    finally:
        restore()
    print("[PASS] informational ticket questions stay on general path")


def check_approve_and_cancel() -> None:
    calls, restore = _install_fakes()
    graph = graph_mod.build_graph(InMemorySaver())
    user_id = uuid4()
    user = AuthenticatedUser(user_id=user_id, role="sales", full_name="Sales Demo")
    saved: list[tuple] = []

    async def fake_require_owned(*_args, **_kwargs):
        return None

    old_graph = chat.get_compiled_graph
    old_require = chat._require_owned_conversation
    old_add_message = chat.add_message
    chat.get_compiled_graph = lambda: graph  # type: ignore[assignment]
    chat._require_owned_conversation = fake_require_owned  # type: ignore[assignment]
    chat.add_message = lambda *args, **kwargs: saved.append(args)  # type: ignore[assignment]
    try:
        approve_thread = uuid4()
        asyncio.run(_run_turn(graph, EN_ACTION, "sales", user_id, approve_thread))
        result = asyncio.run(
            chat.approve(approve_thread, chat.ApproveRequest(approved=True), user)
        )
        check(len(calls["tool"]) == 1, f"approve tool calls = {len(calls['tool'])}")
        check(calls["tool"][0][0] == user_id, "tool did not receive the authenticated user id")
        check(result["message"] == "ticket created", f"approve response = {result!r}")
        check(len(saved) == 1 and saved[0][1] == "assistant", f"approve saved messages = {saved!r}")

        try:
            asyncio.run(chat.approve(approve_thread, chat.ApproveRequest(approved=True), user))
        except HTTPException as exc:
            check(exc.status_code == 409, f"second approve status = {exc.status_code}")
        else:
            check(False, "second approve did not raise 409")
        check(len(calls["tool"]) == 1, "second approve executed the tool again")

        cancel_thread = uuid4()
        asyncio.run(_run_turn(graph, AR_ACTION, "sales", user_id, cancel_thread))
        result = asyncio.run(
            chat.approve(cancel_thread, chat.ApproveRequest(approved=False), user)
        )
        check(len(calls["tool"]) == 1, "cancel executed the tool")
        check("إلغاء" in result["message"], f"cancel response = {result!r}")
    finally:
        chat.get_compiled_graph = old_graph
        chat._require_owned_conversation = old_require
        chat.add_message = old_add_message
        restore()
    print("[PASS] approve executes once with auth identity; cancel executes nothing")


def check_role_denied_before_approval() -> None:
    calls, restore = _install_fakes()
    tools.TOOLS["create_it_ticket"] = replace(
        CREATE_IT_TICKET, run=tools.TOOLS["create_it_ticket"].run, allowed_roles=("admin",)
    )
    graph = graph_mod.build_graph(InMemorySaver())
    try:
        values, snapshot = asyncio.run(_run_turn(graph, EN_ACTION, "sales", uuid4(), uuid4()))
        check(values.get("permission_result") == "denied", f"restricted tool result = {values!r}")
        check(bool(values.get("denial_message")), "restricted tool denied without a message")
        check(not snapshot.next, "restricted tool still paused for approval")
        check(not calls["tool"], "restricted tool executed")
    finally:
        restore()
    print("[PASS] role without tool permission is denied before approval")


def _summary(conversation_id):
    return ConversationSummary(
        id=conversation_id, title="test", created_at=datetime.now(timezone.utc)
    )


def _message(role: str, content: str) -> StoredMessage:
    return StoredMessage(
        id=uuid4(),
        role=role,
        content=content,
        sources=[],
        created_at=datetime.now(timezone.utc),
    )


def check_conversation_detail_pending_and_incomplete() -> None:
    calls, restore = _install_fakes()
    graph = graph_mod.build_graph(InMemorySaver())
    owner_id = uuid4()
    pending_thread = uuid4()
    finished_thread = uuid4()
    failed_thread = uuid4()
    user = AuthenticatedUser(user_id=owner_id, role="sales", full_name="Sales Demo")

    old_graph = conversations.get_compiled_graph
    old_find = conversations.find_conversation
    old_messages = conversations.list_messages
    conversations.get_compiled_graph = lambda: graph  # type: ignore[assignment]
    try:
        asyncio.run(_run_turn(graph, EN_ACTION, "sales", owner_id, pending_thread))
        conversations.find_conversation = lambda *_args: _summary(pending_thread)  # type: ignore[assignment]
        conversations.list_messages = lambda _cid: [_message("user", EN_ACTION)]  # type: ignore[assignment]
        pending = asyncio.run(conversations.get_conversation(pending_thread, user))
        check(pending.has_pending_approval is True, f"pending flag = {pending!r}")
        check(pending.pending_approval is not None, "pending payload missing")
        check(
            pending.pending_approval.tool == "create_it_ticket"
            and "subject" in pending.pending_approval.arguments,
            f"pending payload = {pending.pending_approval!r}",
        )
        check(pending.last_turn_incomplete is False, "pending approval marked incomplete")

        conversations.find_conversation = lambda *_args: _summary(finished_thread)  # type: ignore[assignment]
        conversations.list_messages = lambda _cid: [  # type: ignore[assignment]
            _message("user", "hello"),
            _message("assistant", "hi"),
        ]
        finished = asyncio.run(conversations.get_conversation(finished_thread, user))
        check(finished.has_pending_approval is False, "finished chat marked pending")
        check(finished.last_turn_incomplete is False, "finished chat marked incomplete")

        conversations.find_conversation = lambda *_args: _summary(failed_thread)  # type: ignore[assignment]
        conversations.list_messages = lambda _cid: [_message("user", "hello")]  # type: ignore[assignment]
        failed = asyncio.run(conversations.get_conversation(failed_thread, user))
        check(failed.has_pending_approval is False, "failed turn marked pending")
        check(failed.last_turn_incomplete is True, "failed turn not marked incomplete")

        conversations.find_conversation = lambda *_args: None  # type: ignore[assignment]
        try:
            asyncio.run(conversations.get_conversation(uuid4(), user))
        except HTTPException as exc:
            check(exc.status_code == 404, f"foreign conversation status = {exc.status_code}")
        else:
            check(False, "foreign conversation did not raise 404")
    finally:
        conversations.get_compiled_graph = old_graph
        conversations.find_conversation = old_find
        conversations.list_messages = old_messages
        restore()
    print("[PASS] conversation detail exposes real pending approval and incomplete turn")


def main() -> int:
    check_action_requests_reach_gate()
    check_informational_questions_do_not_use_tool()
    check_approve_and_cancel()
    check_role_denied_before_approval()
    check_conversation_detail_pending_and_incomplete()
    if failures:
        print(f"\n{failures} failure(s).")
        return 1
    print("\nAll checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
