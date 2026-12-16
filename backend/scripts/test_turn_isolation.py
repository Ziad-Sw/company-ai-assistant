"""
اختبارات أوفلاين لعزل حالة كل turn + not-found guard + مصادر الرد.

طريقة التشغيل (من فولدر backend/، والـvenv مفعّلة):
    python -m scripts.test_turn_isolation

بيغطي: reset_turn_state بيمسح حقول الدور المؤقتة ويسيب حقول الإدخال، ترابط
الـgraph (START → reset_turn_state → load_history)، إن دور تاني على نفس الـthread
مابيشوفش outcome/chunks من الدور الأول، retry الـnot-found مرة واحدة ببرومبت
أشد، وإن المصادر بتفضى للردود غير الـgrounded ولرد الـnot-found.
"""

import asyncio
import json
import sys
from datetime import datetime, timezone
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver
from openai import APIError

import app.agent.graph as graph_mod
from app.agent import nodes
from app.agent.nodes import EMPTY_ANSWER_MESSAGE, reset_turn_state
from app.agent.state import new_turn_state_defaults
from app.api import chat
from app.llm.prompts import NOT_FOUND_MESSAGE
from app.rag.retrieval import ChunkMetadata, RetrievedChunk

failures = 0


def check(condition: bool, message: str) -> None:
    global failures
    if not condition:
        failures += 1
        print(f"[FAIL] {message}")


def _chunk() -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=uuid4(),
        content="## خطط السداد\n| Plan A | 10% | 8 سنوات |",
        doc_id="payment-policies",
        doc_title="Payment Plans & Policies — Current / خطط السداد الحالية",
        category="payment_policies",
        similarity_score=0.9,
        metadata=ChunkMetadata(
            section={"h2": "خطط السداد القياسية (الوحدات السكنية)"},
            page=None,
            version="2026.1",
            updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            language="mixed",
        ),
    )


def check_reset_turn_state() -> None:
    input_fields = {
        "user_id": uuid4(),
        "role": "sales",
        "question": "new question",
        "conversation_id": uuid4(),
        "model": "test/model:free",
    }
    stale_state = {
        **input_fields,
        "history": [{"role": "user", "content": "old"}],
        "standalone_question": "old standalone",
        "decided_category": "payment_policies",
        "is_general": True,
        "permission_result": "denied",
        "denial_message": "old denial",
        "retrieved_chunks": [_chunk()],
        "retrieval_ok": True,
        "answerable": True,
        "pending_tool": "create_it_ticket",
        "pending_tool_arguments": {"subject": "old"},
        "action_result": "created",
        "action_message": "old action",
        "action_data": {"ticket_id": "old"},
    }
    expected = {
        "history": [],
        "standalone_question": None,
        "decided_category": None,
        "is_general": False,
        "permission_result": None,
        "denial_message": None,
        "retrieved_chunks": [],
        "retrieval_ok": False,
        "answerable": False,
        "pending_tool": None,
        "pending_tool_arguments": {},
        "action_result": None,
        "action_message": None,
        "action_data": {},
    }
    result = reset_turn_state(stale_state)
    check(result == expected, f"reset_turn_state result = {result!r}")
    check(not set(input_fields) & set(result), "reset_turn_state must keep input fields untouched")
    second = reset_turn_state(stale_state)
    check(result["retrieved_chunks"] is not second["retrieved_chunks"], "retrieved_chunks must be a fresh list")
    check(result["pending_tool_arguments"] is not second["pending_tool_arguments"], "arguments must be fresh dicts")
    check(result["action_data"] is not second["action_data"], "action_data must be a fresh dict")
    print("[PASS] reset_turn_state")


def check_graph_wiring() -> None:
    edges = {(edge.source, edge.target) for edge in graph_mod.build_graph().get_graph().edges}
    check(("__start__", "reset_turn_state") in edges, "START -> reset_turn_state missing")
    check(("reset_turn_state", "load_history") in edges, "reset_turn_state -> load_history missing")
    check(("load_history", "rewrite_question") in edges, "load_history -> rewrite_question missing")
    print("[PASS] graph wiring")


def check_multiturn_state_reset() -> None:
    names = (
        "load_history",
        "rewrite_question",
        "decide_category",
        "check_permission",
        "select_action",
        "retrieve",
        "self_check",
        "respond",
    )
    originals = {name: getattr(graph_mod, name) for name in names}

    async def fake_load_history(_state):
        return {"history": []}

    async def fake_rewrite(state):
        return {"standalone_question": state["question"]}

    async def fake_decide(_state):
        return {"decided_category": None, "is_general": False}

    def fake_permission(_state):
        return {"decided_category": None, "permission_result": "allowed", "denial_message": None}

    def fake_select(_state):
        return {"pending_tool": None, "pending_tool_arguments": {}}

    def fake_retrieve(state):
        if state["question"] == "first":
            return {"retrieved_chunks": [{"turn": 1}], "retrieval_ok": True}
        return {"retrieved_chunks": [], "retrieval_ok": False}

    async def fake_self_check(_state):
        return {"answerable": True}

    async def fake_respond(_state):
        return {}

    patched = {
        "load_history": fake_load_history,
        "rewrite_question": fake_rewrite,
        "decide_category": fake_decide,
        "check_permission": fake_permission,
        "select_action": fake_select,
        "retrieve": fake_retrieve,
        "self_check": fake_self_check,
        "respond": fake_respond,
    }
    try:
        for name, value in patched.items():
            setattr(graph_mod, name, value)
        graph = graph_mod.build_graph(InMemorySaver())
        thread_id = str(uuid4())
        base_state = {
            "user_id": uuid4(),
            "role": "sales",
            "conversation_id": uuid4(),
            "model": "test/model:free",
        }

        async def run_turn(question: str) -> list[dict]:
            events: list[dict] = []
            async for mode, chunk in graph.astream(
                {**new_turn_state_defaults(), **base_state, "question": question},
                config={"configurable": {"thread_id": thread_id}},
                stream_mode=["values"],
            ):
                if mode == "values":
                    events.append(chunk)
            return events

        first_events = asyncio.run(run_turn("first"))
        check(
            any(event.get("retrieval_ok") and event.get("answerable") for event in first_events),
            f"first turn did not produce a grounded outcome: {first_events!r}",
        )
        check(first_events[-1].get("retrieved_chunks") == [{"turn": 1}], "first turn chunks missing")
        second_events = asyncio.run(run_turn("second"))
        first_second = second_events[0]
        check(first_second.get("question") == "second", "second turn question not applied")
        check(first_second.get("retrieval_ok") is False, "second turn inherited retrieval_ok=True")
        check(first_second.get("answerable") is False, "second turn inherited answerable=True")
        check(first_second.get("retrieved_chunks") == [], "second turn inherited previous chunks")
        check(first_second.get("is_general") is False, "second turn inherited is_general")
        check(first_second.get("pending_tool") is None, "second turn inherited pending_tool")
        check(first_second.get("action_message") is None, "second turn inherited action_message")
    finally:
        for name, value in originals.items():
            setattr(graph_mod, name, value)
    print("[PASS] second turn starts from clean state")


def check_await_outcome_skips_initial_snapshot() -> None:
    async def fake_stream():
        yield (
            "values",
            {
                "question": "new",
                "is_general": True,
                "retrieval_ok": True,
                "answerable": True,
                "retrieved_chunks": [{"turn": "stale"}],
            },
        )
        yield (
            "values",
            {
                "question": "new",
                "is_general": False,
                "retrieval_ok": True,
                "answerable": True,
                "retrieved_chunks": [{"turn": 2}],
            },
        )
        yield ("custom", {"type": "token", "text": "tail"})

    state = asyncio.run(chat._await_outcome(fake_stream()))
    check(state.get("is_general") is False, "initial values snapshot triggered early general return")
    check(state.get("retrieved_chunks") == [{"turn": 2}], "initial values snapshot leaked stale chunks")
    print("[PASS] await_outcome skips initial snapshot")


def _run_respond(outputs_per_attempt: list[tuple[str, ...]]) -> tuple[list[dict], list[list[dict]]]:
    payloads: list[dict] = []
    prompts: list[list[dict]] = []

    async def fake_stream(_model, messages):
        prompts.append(messages)
        for piece in outputs_per_attempt[len(prompts) - 1]:
            yield piece

    old_writer = nodes.get_stream_writer
    old_stream = nodes.stream_chat_completion
    try:
        nodes.get_stream_writer = lambda: payloads.append  # type: ignore[assignment]
        nodes.stream_chat_completion = fake_stream  # type: ignore[assignment]
        state = {
            "model": "test/model:free",
            "history": [],
            "question": "What are the available payment plan options?",
            "standalone_question": "What are the available payment plan options?",
            "retrieved_chunks": [_chunk()],
        }
        asyncio.run(nodes.respond(state))
    finally:
        nodes.get_stream_writer = old_writer
        nodes.stream_chat_completion = old_stream
    return payloads, prompts


def _token_text(payloads: list[dict]) -> str:
    return "".join(payload["text"] for payload in payloads if payload.get("type") == "token")


def check_respond_not_found_guard() -> None:
    payloads, prompts = _run_respond([("The ", "answer")])
    check(_token_text(payloads) == "The answer", "normal answer stream changed")
    check(len(prompts) == 1, f"normal answer made {len(prompts)} calls")

    payloads, prompts = _run_respond([(NOT_FOUND_MESSAGE,), ("Grounded ", "answer")])
    check(_token_text(payloads) == "Grounded answer", "retry answer tokens wrong")
    check(len(prompts) == 2, f"not-found retry calls = {len(prompts)}")
    check("Retry instructions" not in prompts[0][0]["content"], "first prompt should not be the retry prompt")
    check("Retry instructions" in prompts[1][0]["content"], "second prompt should include stricter retry rules")

    split_not_found = ("مش ", "لاقي ده في ", "بيانات الشركة")
    check("".join(split_not_found) == NOT_FOUND_MESSAGE, "split fixture must equal NOT_FOUND_MESSAGE")
    payloads, prompts = _run_respond([split_not_found, ("إجابة ", "مؤكدة")])
    check(_token_text(payloads) == "إجابة مؤكدة", "split not-found was not detected before retry")
    check(len(prompts) == 2, "split not-found did not retry once")

    payloads, prompts = _run_respond([(NOT_FOUND_MESSAGE,), (NOT_FOUND_MESSAGE,)])
    token_payloads = [p for p in payloads if p.get("type") == "token"]
    check(token_payloads == [{"type": "token", "text": NOT_FOUND_MESSAGE}], "final not-found must be emitted once")
    check(len(prompts) == 2, "double not-found must make at most two calls")
    check(not any(p.get("type") == "error" for p in payloads), "double not-found should not emit error")

    payloads, prompts = _run_respond([("",), (NOT_FOUND_MESSAGE,)])
    check(_token_text(payloads) == NOT_FOUND_MESSAGE, "empty then not-found must emit deterministic message")
    check(len(prompts) == 2, "empty then not-found must not make a third call")

    payloads, prompts = _run_respond([("",), ("",)])
    errors = [p for p in payloads if p.get("type") == "error"]
    check(
        errors == [{"type": "error", "message": EMPTY_ANSWER_MESSAGE, "code": "empty_answer"}],
        "double empty must emit one error",
    )
    check(len(prompts) == 2, "double empty must make at most two calls")

    async def failing_stream(_model, _messages):
        if False:
            yield ""
        raise APIError("boom", request=None, body=None)

    old_writer = nodes.get_stream_writer
    old_stream = nodes.stream_chat_completion
    try:
        error_payloads: list[dict] = []
        nodes.get_stream_writer = lambda: error_payloads.append  # type: ignore[assignment]
        nodes.stream_chat_completion = failing_stream  # type: ignore[assignment]
        asyncio.run(
            nodes.respond(
                {
                    "model": "test/model:free",
                    "history": [],
                    "question": "q",
                    "standalone_question": "q",
                    "retrieved_chunks": [_chunk()],
                }
            )
        )
        check(
            error_payloads == [
                {"type": "error", "message": nodes.MODEL_ERROR_MESSAGE, "code": "model_failed"}
            ],
            f"APIError handling changed: {error_payloads!r}",
        )
    finally:
        nodes.get_stream_writer = old_writer
        nodes.stream_chat_completion = old_stream
    print("[PASS] respond not-found guard")


def _parse_sse(events: list[str]) -> list[tuple[str, dict]]:
    parsed: list[tuple[str, dict]] = []
    for block in "".join(events).strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        parsed.append((fields["event"], json.loads(fields["data"])))
    return parsed


async def _forward(state: dict, pieces: list[str]) -> tuple[list[tuple[str, dict]], list[tuple]]:
    saved: list[tuple] = []

    async def fake_stream():
        for piece in pieces:
            yield ("custom", {"type": "token", "text": piece})

    async def fake_run_in_threadpool(func, *args, **kwargs):
        return func(*args, **kwargs)

    old_add_message = chat.add_message
    old_run_in_threadpool = chat.run_in_threadpool
    try:
        chat.add_message = lambda *args, **kwargs: saved.append(args)  # type: ignore[assignment]
        chat.run_in_threadpool = fake_run_in_threadpool  # type: ignore[assignment]
        events = [event async for event in chat._forward_answer(fake_stream(), uuid4(), state)]
    finally:
        chat.add_message = old_add_message
        chat.run_in_threadpool = old_run_in_threadpool
    return _parse_sse(events), saved


def check_source_isolation() -> None:
    chunk = _chunk()
    grounded = {
        "is_general": False,
        "retrieval_ok": True,
        "answerable": True,
        "retrieved_chunks": [chunk],
    }
    events, saved = asyncio.run(_forward(grounded, ["The answer"]))
    done = events[-1][1]["sources"]
    check(len(done) == 1 and done[0]["chunk_id"] == str(chunk.chunk_id), "grounded sources missing")
    check(saved == [(saved[0][0], "assistant", "The answer", done)], "saved sources differ from streamed done")

    events, saved = asyncio.run(_forward(grounded, [NOT_FOUND_MESSAGE]))
    check(events[-1] == ("done", {"sources": []}), "not-found final answer must stream empty sources")
    check(saved[0][3] == [], "not-found final answer must persist empty sources")

    general_with_stale_chunks = {
        "is_general": True,
        "retrieval_ok": True,
        "answerable": True,
        "retrieved_chunks": [chunk],
    }
    events, saved = asyncio.run(_forward(general_with_stale_chunks, ["Hello"]))
    check(events[-1] == ("done", {"sources": []}), "general reply must not stream sources")
    check(saved[0][3] == [], "general reply must not persist sources")

    ungrounded = {
        "is_general": False,
        "retrieval_ok": False,
        "answerable": False,
        "retrieved_chunks": [chunk],
    }
    events, saved = asyncio.run(_forward(ungrounded, ["Should not happen"]))
    check(events[-1] == ("done", {"sources": []}), "ungrounded reply must not stream sources")
    check(saved[0][3] == [], "ungrounded reply must not persist sources")
    print("[PASS] sources are current-turn/grounded only")


def main() -> int:
    check_reset_turn_state()
    check_graph_wiring()
    check_multiturn_state_reset()
    check_await_outcome_skips_initial_snapshot()
    check_respond_not_found_guard()
    check_source_isolation()
    if failures:
        print(f"\n{failures} failure(s).")
        return 1
    print("\nAll checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
