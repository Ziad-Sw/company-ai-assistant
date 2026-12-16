"""
POST /chat — سؤال الموظف → agent (LangGraph) → إجابة من OpenRouter بـstreaming (SSE).

الفلو جوه الـgraph (PRD قسم 6): تحديد الـcategory بقرار LLM (agentic) → فحص
صلاحية deterministic → retrieval بالصلاحيات → self-check إن الـchunks فيها
إجابة فعلية → إجابة grounded. الـcategory بتيجي من الـagent مش من الـrequest —
الـclient ملوش كلمة فيها خالص.

بروتوكول الـSSE — الـdata في كل event عبارة عن JSON، عشان الـnewlines جوه النص
ماتكسرش الـSSE framing:
    event: token   data: {"text": "..."}         مرة أو أكتر
    event: done    data: {"sources": [...], "answered_model": "..."}  آخر event في أي رد اتحفظ
                                                        (answered_model اختياري: الموديل اللي رد فعلاً)
    event: denied  data: {"message": "..."}      event واحد بس — رسالة الرفض نفسها
    event: error   data: {"message": "...", "code": "..."}  فشل داخلي أو فشل الموديل
                                                        (code من العقد الثابت في app/core/chat_errors.py)

الكتابة في الداتابيز (invariant):
- المحادثة الجديدة ورسالة الموظف بيتكتبوا **بعد ما مصير الطلب يتحسم** جوه
  الـgraph (رفض / مش لاقي / فيه إجابة) — مافيش أي استثناء غير متوقع يسيب
  محادثة ورسالة user من غير أي رد محفوظ.
- الرفض دلوقتي **بيتحفظ** كرد assistant بنص رسالة الرفض اللي ظهرت للموظف
  بالظبط (من غير الـcategory المقترحة ولا أي تفاصيل داخلية) — فمحادثة جديدة
  على الرفض بترجّع X-Conversation-Id برضه.
- الرد الجاهز "مش لاقي ده في بيانات الشركة" بيتحفظ برضه بـsources فاضية
  (رد حقيقي بعد بحث حصل فعلاً) — سواء الفشل من الـretrieval (مفيش chunks
  واقعة في النطاق) أو من الـself_check (فيه chunks بس مش فيها إجابة) أو من
  الـnot-found guard بعد إعادة المحاولة.
- المصادر المحفوظة/المبثة في done بتيجي من chunks الدور الحالي بس، وبتفضى
  للرد العام ولأي رد equals NOT_FOUND_MESSAGE ولأي outcome مش grounded.
  والـretrieval/الـagent فشل استثناءً = مفيش أي كتابة.
"""

import json
import logging
from collections.abc import AsyncGenerator, Iterable
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from langgraph.types import Command
from pydantic import BaseModel, StringConstraints
from sqlalchemy.exc import IntegrityError

from app.agent.graph import get_compiled_graph
from app.agent.nodes import EMPTY_ANSWER_MESSAGE
from app.agent.state import new_turn_state_defaults
from app.api.models import fetch_free_models_or_502
from app.auth.dependencies import AuthenticatedUser, get_current_user
from app.core.chat_errors import (
    ERROR_CODE_EMPTY_ANSWER,
    ERROR_CODE_INTERNAL_ERROR,
    ERROR_CODE_RETRIEVAL_FAILED,
)
from app.core.thread_locks import thread_lock
from app.db.conversation_store import (
    add_message,
    create_conversation,
    find_conversation,
)
from app.llm.prompts import NOT_FOUND_MESSAGE
from app.rag.retrieval import RetrievedChunk

logger = logging.getLogger(__name__)

router = APIRouter(tags=["chat"])

TITLE_MAX_CHARS = 50
MESSAGE_MAX_CHARS = 4000
RETRIEVAL_ERROR_MESSAGE = "حصل خطأ في البحث في بيانات الشركة — جرّب تاني."
NO_PENDING_APPROVAL_MESSAGE = "مفيش عملية معلّقة محتاجة موافقة في المحادثة دي."
PENDING_APPROVAL_MESSAGE = "فيه عملية معلّقة محتاجة موافقة — وافق أو الغِها الأول."
APPROVAL_FAILED_MESSAGE = "حصل خطأ أثناء تنفيذ العملية — جرّب تاني."

class ChatRequest(BaseModel):
    message: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MESSAGE_MAX_CHARS)
    ]
    conversation_id: UUID | None = None
    model: Annotated[str, StringConstraints(min_length=1)]

    # الـcategory مش مدخل من الـclient أصلاً — بتتحدد جوه الـagent، والـallowlist
    # بتاعتها في app/agent/nodes.py. الـuser_id والـrole بيجوا من الـJWT
    # المتحقق منه وprofiles على السيرفر (app/auth/dependencies.py).


class ApproveRequest(BaseModel):
    """قرار الموظف على العملية المعلّقة — approved=True ينفذ، False يلغي."""

    approved: bool


async def require_free_model(body: ChatRequest) -> ChatRequest:
    """
    الموديل لازم يكون في قائمة OpenRouter المجانية — غير كده الـclient يقدر
    يطلب موديل مدفوع على حساب الـAPI key بتاعنا.
    """
    free_ids = {model["id"] for model in await fetch_free_models_or_502()}
    if body.model not in free_ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"الموديل {body.model!r} مش من الموديلات المجانية المتاحة دلوقتي — راجع GET /models.",
        )
    return body


@router.post("/chat")
async def chat(
    # الترتيب مهم: التحقق من الهوية الأول — أي 401 يرجع قبل أي فحص تاني.
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    body: Annotated[ChatRequest, Depends(require_free_model)],
) -> StreamingResponse:
    """سؤال → agent → حفظ → رد streaming (راجع بروتوكول الـSSE وinvariant الكتابة فوق)."""
    await _require_owned_conversation(user.user_id, body.conversation_id)

    # الـid بيتولّد قبل تشغيل الـgraph عشان يبقى نفس thread_id بتاع الـcheckpointer
    # (interrupt/resume). لسه مفيش صف في الداتابيز — بيتكتب بس لما مصير الطلب يتحسم.
    conversation_id = body.conversation_id or uuid4()
    await _reject_if_pending_approval(conversation_id)
    stream = _start_agent_stream(user, body, conversation_id)
    state = await _await_outcome(stream)
    if state is None:
        # فشل قبل الحسم: مفيش كتابة خالص — بنرجّع body.conversation_id (None للمحادثة
        # الجديدة) عشان مانكشفش id محادثة مش موجودة.
        return _sse_response(
            body.conversation_id,
            [
                _sse_event(
                    "error",
                    {"message": RETRIEVAL_ERROR_MESSAGE, "code": ERROR_CODE_RETRIEVAL_FAILED},
                )
            ],
        )
    if state.get("__interrupt__"):
        # الـgraph وقف على interrupt والـstream مش هيتقرأ تاني — نقفله عشان مايفضلش
        # async generator معلّق على الـpool (الـcheckpoint اتكتب خلاص).
        await stream.aclose()
        return await _approval_required_response(user, body, conversation_id, state["__interrupt__"])
    if state.get("is_general"):
        # سؤال عام: مفيش retrieval ولا صلاحية — الرد بيتبعت من general_response.
        # بنحفظ السؤال دلوقتي والرد بيتحفظ بعد الـstream (زي أي رد عادي).
        await _persist_turn(user, body, conversation_id=conversation_id)
        return _sse_response(conversation_id, _forward_answer(stream, conversation_id, state))
    if state.get("permission_result") == "denied":
        return await _denied_response(user, body, conversation_id, state.get("denial_message") or "")
    if not _has_grounded_answer(state):
        return await _not_found_response(user, body, conversation_id)
    await _persist_turn(user, body, conversation_id=conversation_id)
    return _sse_response(conversation_id, _forward_answer(stream, conversation_id, state))


@router.post("/chat/{conversation_id}/approve")
async def approve(
    conversation_id: UUID,
    body: ApproveRequest,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> dict:
    """
    يستأنف graph معلّق على موافقة بشرية (HITL) — Command(resume={"approved": ...}).

    - ملكية المحادثة بتتحقق الأول (404 لو مش بتاعة الموظف) — نفس /chat، عشان
      حد مايقدرش يوافق على عملية في محادثة حد تاني.
    - لازم يكون فيه interrupt معلّق فعلاً (snapshot.next/interrupts من الـcheckpointer):
      مفيش pending (اتنفذت خلاص / replay / restart) → 409 واضح، مش no-op ناجح.
    - approved=true: الـtool بيتنفذ (تذكرة + audit في transaction واحدة).
      approved=false: مفيش تنفيذ ومفيش audit، ورسالة إلغاء بس.
    - الرد JSON (مش stream): نتيجة الإجراء قصيرة وحتمية، وبتتحفظ كرد assistant عادي.
    """
    await _require_owned_conversation(user.user_id, conversation_id)
    final_state = await _resume_pending_approval(conversation_id, body.approved)
    message = final_state.get("action_message")
    if not message:
        logger.error("Approval finished without action_message (conversation=%s)", conversation_id)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=APPROVAL_FAILED_MESSAGE)

    await run_in_threadpool(add_message, conversation_id, "assistant", message, sources=[])
    return {"message": message, "sources": []}


async def _resume_pending_approval(conversation_id: UUID, approved: bool) -> dict:
    """يستأنف الـinterrupt المعلّق تحت lock لكل محادثة — 409 لو مفيش pending فعلاً."""
    graph = get_compiled_graph()
    config = {"configurable": {"thread_id": str(conversation_id)}}
    async with thread_lock(str(conversation_id)):
        snapshot = await graph.aget_state(config)
        if not snapshot.next or not getattr(snapshot, "interrupts", ()):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=NO_PENDING_APPROVAL_MESSAGE
            )
        try:
            return await graph.ainvoke(Command(resume={"approved": approved}), config)
        except Exception as exc:
            logger.exception("Approval resume failed (conversation=%s)", conversation_id)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=APPROVAL_FAILED_MESSAGE
            ) from exc


async def _require_owned_conversation(user_id: UUID, conversation_id: UUID | None) -> None:
    # قراية بس عشان الـ404 يرجع قبل ما نصرف embedding أو LLM request على request هيترفض عادي.
    if conversation_id is None:
        return
    found = await run_in_threadpool(find_conversation, conversation_id, user_id)
    if found is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="المحادثة مش موجودة.")


async def _reject_if_pending_approval(conversation_id: UUID) -> None:
    """سؤال جديد على thread معلّق بيكتب فوق الـcheckpoint — نرفضه بدل ما نضيّع الموافقة."""
    snapshot = await get_compiled_graph().aget_state(
        {"configurable": {"thread_id": str(conversation_id)}}
    )
    if snapshot.next and getattr(snapshot, "interrupts", ()):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=PENDING_APPROVAL_MESSAGE)


def _start_agent_stream(
    user: AuthenticatedUser, body: ChatRequest, conversation_id: UUID
) -> AsyncGenerator:
    # conversation_id هو نفسه thread_id — عشان /approve يلاقي نفس الـcheckpoint.
    return get_compiled_graph().astream(
        {
            **new_turn_state_defaults(),
            "user_id": user.user_id,
            "role": user.role,
            "question": body.message,
            "conversation_id": conversation_id,
            "model": body.model,
        },
        config={"configurable": {"thread_id": str(conversation_id)}},
        stream_mode=["custom", "values"],
    )


async def _await_outcome(stream: AsyncGenerator) -> dict | None:
    """
    مرحلة الحسم: بتسحب الـstream لحد ما مصير الطلب يتحسم (denied / مش لاقي /
    فيه إجابة). مافيش tokens جايين قبل كده — respond هو أول من يكتب على الـstream
    وبييجي بعد الـretrieval والـself-check، فمافيش حاجة بتضيع من التخطي ده.
    None = فشل داخلي.
    """
    state: dict = {}
    initial_values_seen = False
    try:
        async for mode, chunk in stream:
            if mode != "values":
                continue
            state = chunk
            # LangGraph بيبعت values snapshot أول قبل أي node (بيضم الـinput على
            # الـcheckpoint القديم). لو الدور اللي فات كان grounded/عام، الـsnapshot
            # ده ممكن يبان كأنه outcome للدور الجديد — فبنتخطاه ونستنى الـnodes.
            if not initial_values_seen:
                initial_values_seen = True
                continue
            # HITL: الـgraph وقف على interrupt — مفيش tokens جاية، والـresponse
            # بيتبعت من /approve. بنرجع فوراً قبل أي فحص تاني.
            if chunk.get("__interrupt__"):
                return state
            # سؤال عام: مفيش retrieval/answerable — الـtokens جاية من general_response.
            # بنرجع فوراً عشان الـstream يفضل للـresponse تحت.
            if chunk.get("is_general"):
                return state
            # بنكمل لحد ما يتحسم إن فيه **إجابة فعلية**: retrieval_ok لوحده مش
            # كفاية، لأن self_check ممكن يقرر إن مفيش إجابة والـgraph يخلص من غير
            # ولا token. لو وقفنا عند retrieval_ok كان الرد طلع فاضي للموظف.
            if chunk.get("retrieval_ok") and chunk.get("answerable"):
                break  # فيه إجابة جاية — باقي الـstream (tokens) للـresponse تحت
    except Exception:
        logger.exception("Agent failed before retrieval outcome (role=%s)", state.get("role"))
        return None
    return state


def _approval_payload(interrupts: tuple) -> dict:
    """يحوّل الـinterrupt المعلّق لحمولة SSE للـfrontend: اسم الـtool + arguments."""
    value = interrupts[0].value if interrupts else {}
    return {"tool": value.get("tool"), "arguments": value.get("arguments", {})}


def _has_grounded_answer(state: dict) -> bool:
    """الـretrieval لقى chunks **و** الـself-check أكّد إن فيها إجابة (PRD نقطة 6)."""
    return bool(state.get("retrieval_ok")) and state.get("answerable") is True


async def _approval_required_response(
    user: AuthenticatedUser, body: ChatRequest, conversation_id: UUID, interrupts: tuple
) -> StreamingResponse:
    """بيحفظ سؤال الموظف بس، والرد بيتحفظ بعد /approve — مش دلوقتي."""
    await _persist_turn(user, body, conversation_id=conversation_id)
    return _sse_response(
        conversation_id,
        [_sse_event("approval_required", _approval_payload(interrupts))],
    )


async def _denied_response(
    user: AuthenticatedUser, body: ChatRequest, conversation_id: UUID, denial_message: str
) -> StreamingResponse:
    await _persist_turn(user, body, conversation_id=conversation_id, assistant_reply=denial_message)
    return _sse_response(conversation_id, [_sse_event("denied", {"message": denial_message})])


async def _not_found_response(
    user: AuthenticatedUser, body: ChatRequest, conversation_id: UUID
) -> StreamingResponse:
    await _persist_turn(user, body, conversation_id=conversation_id, assistant_reply=NOT_FOUND_MESSAGE)
    return _sse_response(
        conversation_id,
        [_sse_event("token", {"text": NOT_FOUND_MESSAGE}), _sse_event("done", {"sources": []})],
    )


async def _persist_turn(
    user: AuthenticatedUser,
    body: ChatRequest,
    conversation_id: UUID,
    assistant_reply: str | None = None,
) -> UUID:
    """رسالة الموظف + الرد الجاهز لو فيه. المحادثة بتتنشئ لو الطلب ده بدأ محادثة جديدة."""
    if body.conversation_id is None:
        await _create_conversation(user, body, conversation_id)
    await run_in_threadpool(add_message, conversation_id, "user", body.message, sources=[])
    if assistant_reply is not None:
        await run_in_threadpool(add_message, conversation_id, "assistant", assistant_reply, sources=[])
    return conversation_id


async def _create_conversation(user: AuthenticatedUser, body: ChatRequest, conversation_id: UUID) -> UUID:
    try:
        return await run_in_threadpool(
            create_conversation, user.user_id, body.message[:TITLE_MAX_CHARS], conversation_id
        )
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="الموظف ده مش موجود."
        ) from exc


async def _forward_answer(
    stream: AsyncGenerator, conversation_id: UUID, state: dict
) -> AsyncGenerator[str, None]:
    """يكمل الـgraph stream: tokens من respond → SSE، وبعد ما يخلص يحفظ الرد بالمصادر."""
    answer_parts: list[str] = []
    answer_model: str | None = None
    try:
        async for mode, chunk in stream:
            if mode != "custom":
                continue
            if chunk.get("type") == "token":
                answer_parts.append(chunk["text"])
                yield _sse_event("token", {"text": chunk["text"]})
            elif chunk.get("type") == "answer_model":
                model = chunk.get("model")
                if isinstance(model, str) and model:
                    answer_model = model
            elif chunk.get("type") == "error":
                code = chunk.get("code")
                yield _sse_event(
                    "error",
                    {
                        "message": chunk["message"],
                        "code": code if isinstance(code, str) else ERROR_CODE_INTERNAL_ERROR,
                    },
                )
                return
    except Exception:
        logger.exception("Agent streaming failed (role=%s)", state.get("role"))
        yield _sse_event(
            "error",
            {"message": RETRIEVAL_ERROR_MESSAGE, "code": ERROR_CODE_INTERNAL_ERROR},
        )
        return

    answer = "".join(answer_parts)
    # حماية زيادة: stream خلص من غير token ولا error (مش المفروض يحصل —
    # respond بيكتب error event في الحالتين) — مايحفظش رد فاضي أصلاً.
    if not answer.strip():
        yield _sse_event(
            "error",
            {"message": EMPTY_ANSWER_MESSAGE, "code": ERROR_CODE_EMPTY_ANSWER},
        )
        return

    sources = _sources_for_answer(state, answer)
    await run_in_threadpool(add_message, conversation_id, "assistant", answer, sources)
    done_payload = {"sources": sources}
    if answer_model is not None:
        done_payload["answered_model"] = answer_model
    yield _sse_event("done", done_payload)


def _sources_for_answer(state: dict, answer: str) -> list[dict]:
    """المصادر بتتحدد من الدور الحالي بس، وبتفضى مع كل رد مش grounded."""
    if state.get("is_general") or answer.strip() == NOT_FOUND_MESSAGE:
        return []
    if not _has_grounded_answer(state):
        return []
    return [_source_entry(chunk) for chunk in state.get("retrieved_chunks", [])]


def _source_entry(chunk: RetrievedChunk) -> dict:
    return {
        "chunk_id": str(chunk.chunk_id),
        "doc_id": chunk.doc_id,
        "doc_title": chunk.doc_title,
        "version": chunk.metadata.version,
        "section": chunk.metadata.section,
        "similarity_score": round(chunk.similarity_score, 4),
    }


def _sse_event(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _sse_response(
    conversation_id: UUID | None, events: Iterable[str] | AsyncGenerator[str, None]
) -> StreamingResponse:
    headers = {"Cache-Control": "no-cache"}
    if conversation_id is not None:
        headers["X-Conversation-Id"] = str(conversation_id)
    return StreamingResponse(events, media_type="text/event-stream", headers=headers)
