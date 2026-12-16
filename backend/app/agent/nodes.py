"""
nodes الـagent (PRD قسم 6 — الفلو من السؤال للرد).

العقود الثابتة:
- rewrite_question بيحوّل سؤال متابع (ضمير/إشارة لدور سابق) لسؤال مستقل قبل
  أي routing. لو السؤال مستقل أصلاً (أو مفيش history) بيعدي زي ما هو — مش
  بيعيد صياغة اللي مش محتاج. فشل النداء = fail-open للسؤال الأصلي. الـnodes
  اللي بعد كده بتقرا `_effective_question(state)` بدل question — منطقها نفسه
  ما اتغيّرش، اللي اتغيّر بس النص اللي بيوصلها.
- check_permission كود ثابت (deterministic) مش قرار LLM — بتقرا **بس** role و
  decided_category من الـstate، ومابتشوفش السؤال ولا أي نص مولّد من الموديل،
  فمستحيل محتوى البرومبت يأثر عليها (Tech-Stack.md قسم 3 و5).
- select_action كود ثابت كمان: بيختار tool من سجل `app/agent/tools.py` بناءً
  على trigger keywords معلنة في الـToolSpec (مفيش LLM call إضافي — حد الـquota).
  طلب الإجراء الواضح بيتحدد في decide_category قبل نداء category LLM عشان
  مايبلعوش المسار العام، وcheck_permission بيفحص `allowed_roles` قبل أي approval.
  أي tool بـrequires_approval=True بيتنفذ **بس** عبر tool_gate، والـgate نفسه
  مش عارف أسماء الـtools — بيقرا الـflag من السجل.
- tool_gate بيعمل `interrupt()` (LangGraph) قبل تنفيذ أي tool محتاج موافقة،
  والـcheckpoint بيتخزن في الـcheckpointer المربوط على الـgraph (thread_id =
  conversation_id). الاستئناف عبر `Command(resume={"approved": bool})` من
  `POST /chat/{conversation_id}/approve`. الموافقة = تنفيذ + audit (جوه الـtool
  نفسه)؛ الإلغاء = مفيش تنفيذ ومفيش audit، ورسالة إلغاء بس.
- tool_gate هو الـnode الوحيد اللي بينفذ tool — ومفيش أي side effect قبله قبل
  `interrupt()` (الـnode بيتعاد من أوله عند الاستئناف).
- الفرق الحرج: category **معروفة ومش مسموحة** للـrole = رفض حقيقي (PermissionDeniedError
  برسالة بتسمّي السبب — PRD نقطة 5). category **مش معروفة أصلاً** (الـLLM اختلقها)
  = فشل توجيه مش طلب وصول — بنرجّعها None (scope كامل للـrole) ومفيش رسالة
  "مش مسموح" بتوصل للموظف لأنها أصلاً مش موجودة.
- decide_category بـprompt-then-parse مع allowlist صارم: أي parse فاشل أو output
  مش معروف = fallback لـNone، والسؤال بيكمّل عادي (ممنوع نمنع الموظف لأن نداء
  الـcategory باظ).
- retrieve_chunks بتتنادى زي ما هي من غير تعديل — والـre-check الداخلي بتاعها
  لـresolve_categories بيفضل طبقة حماية تانية (defense in depth) حتى لو الـnode
  لسه فحص برضه.
- self_check قرار **بين retrieve وrespond**: هل الـchunks فيها إجابة فعلية؟
  بيتنادى بس في نطاق الشك (needs_self_check) — فوق الحد الموثوق الثقة كافية
  وتحت حد الصلة الـretrieval أصلاً رد "مش لاقي"، فالـLLM call بيقتصر على
  الحالات الرمادية بدل ما يتضاعف استهلاك الـquota في كل رد. فشل النداء أو رد
  غير مفهوم = fail-open (بنكمّل للرد العادي ونسجّل السبب) — نفس فلسفة
  decide_category: مش بنمنع الموظف بسبب عطل تحتنا.
- الـstreaming: respond بيكتب على الـstream writer بتاع LangGraph بعقود payload
  ثابتة اللي chat.py بيحوّلها لـSSE حرفياً:
      {"type": "token", "text": ...}   مرة أو أكتر
      {"type": "answer_model", "model": ...}  مرة واحدة بعد نجاح الإجابة
      {"type": "error", "message": ..., "code": ...}  مرة واحدة كحد أقصى
- مفيش أي node بتكتب في الداتابيز — الكتابة كلها (محادثة/رسايل/رفض) في chat.py
  بعد ما مصير الطلب يتحسم، عشان الـnodes تفضل قابلة للاختبار من غير DB.
"""

import logging
import re
from typing import Literal

from langgraph.config import get_stream_writer
from langgraph.types import interrupt
from openai import APIError

from app.agent.prompts import (
    build_answerability_prompt,
    build_category_decision_prompt,
    build_general_system_prompt,
    build_query_rewrite_prompt,
)
from app.agent.state import AgentState, new_turn_state_defaults
from app.agent.tools import (
    cancelled_message,
    check_tool_permission,
    get_tool,
    is_arabic,
    select_tool,
)
from app.core.chat_errors import ERROR_CODE_EMPTY_ANSWER, error_code_for_api_error
from app.db.conversation_store import list_messages
from app.llm.openrouter_client import complete_chat, stream_chat_completion
from app.llm.prompts import NOT_FOUND_MESSAGE, build_grounded_system_prompt
from app.rag.retrieval import (
    ALL_CATEGORIES,
    PermissionDeniedError,
    resolve_categories,
    retrieve_chunks,
)

logger = logging.getLogger(__name__)

TOP_K = 5
HISTORY_MAX_MESSAGES = 10
_CATEGORY_TOKENS = ("property_listings", "payment_policies", "company_info_support", "general", "none")

# 0.60 من قياس فعلي لتوزيع الدرجات (scripts/measure_similarity.py على الداتابيز
# الحقيقية)، مش رقم متخمين: off-topic بتقف عند ≤0.5113، وon-topic بتبدأ من ≥0.7074،
# والـborderline الغير مغطى في البيانات (إيجار/تمويل) 0.525–0.565. بيتطبق على
# الـtop-1 بس (مش كل الـchunks — رتب 2-5 في الأسئلة الصحيحة بينزلوا تحت الـ0.60
# عادي).
RETRIEVAL_RELEVANCE_THRESHOLD = 0.60

# 0.70 = أول درجة اتشافت لسؤال on-topic (0.7074) بهامش أمان. النطاق
# [0.60, 0.70) هو **نطاق الشك**: عدّى حد الصلة بس مش على ثقة كافية، وهنا بس
# self_check بيسأل الـLLM. الحالة اللي دفعته: سؤال العقارات التجارية طلع 0.6275
# وعدّى الـthreshold وهو مش إجابة حقيقية — فبدل ما نرفع الحد (ونخسر أسئلة صح
# واقعة في 0.60–0.70) بنتحقق من الحالة نفسها.
SELF_CHECK_TRUSTED_SCORE = 0.70

MODEL_ERROR_MESSAGE = "الموديل مارجّعش رد — جرّب تاني أو اختار موديل تاني."
EMPTY_ANSWER_MESSAGE = "الموديل رجّع رد فاضي — جرّب تاني أو اختار موديل تاني."


def _error_payload(message: str, code: str) -> dict[str, str]:
    return {"type": "error", "message": message, "code": code}


def _write_answer_model(writer, model: object) -> None:
    if isinstance(model, str) and model:
        writer({"type": "answer_model", "model": model})


# محاولات respond الإجمالية — الأولى + إعادة واحدة (stream فاضي أو not-found guard).
_EMPTY_STREAM_MAX_ATTEMPTS = 2

# أقصى طول لسؤال معاد صياغته — نص أطول من كده (أو فاضي) = fallback للسؤال الأصلي.
REWRITE_MAX_CHARS = 2000
_REWRITE_PREFIXES = (
    "rewritten question:",
    "standalone question:",
    "question:",
    "السؤال المعاد صياغته:",
    "السؤال:",
)


def reset_turn_state(_state: AgentState) -> dict:
    """يفرّغ كل حقول الدور المؤقتة قبل بداية أي /chat جديد.

    حقول الإدخال (user_id, role, question, conversation_id, model) وحدها بتفضل؛
    أي outcome أو chunks أو tool من الدور اللي فات ماينفعش تسرّب للدور الجديد.
    الاستئناف من /approve بيبدأ من tool_gate مش من START، فمابيعدّيش من هنا
    وبيحافظ على pending_tool المعلّق.
    """
    return new_turn_state_defaults()


def load_history(state: AgentState) -> dict:
    """آخر 10 رسايل من المحادثة (جدول messages هو مصدر الحقيقة — من غير checkpointer)."""
    if state["conversation_id"] is None:
        return {"history": []}
    messages = list_messages(state["conversation_id"])[-HISTORY_MAX_MESSAGES:]
    return {"history": [{"role": message.role, "content": message.content} for message in messages]}


def _effective_question(state: AgentState) -> str:
    """السؤال اللي الـnodes بتقراه: المعاد صياغته لو موجود، وإلا الأصلي."""
    return state.get("standalone_question") or state["question"]


def parse_rewritten_question(raw: str, original: str) -> str:
    """
    يستخرج السؤال المعاد صياغته من رد الموديل — أو الأصلي لو الرد فاضي/غامض/طويل.

    الـfallback للأصلي مقصود: إعادة الصياغة تحسين مش شرط، وفشلها مايمنعش الموظف
    (نفس فلسفة decide_category وself_check). "ORIGINAL" marker اختياري لو الموديل
    قرر إن السؤال مستقل.
    """
    text = raw.strip()
    lowered = text.lower()
    for prefix in _REWRITE_PREFIXES:
        if lowered.startswith(prefix):
            text = text[len(prefix):]
            break
    # الـstrip التاني بعد شيل الـprefix: الموديل ممكن يلفّ السؤال في backticks/علامات
    # تنصيص (زي "Rewritten Question: `...`") — الـprefix بيتشال الأول بعدين الزيادة.
    text = text.strip().strip("`'\"")
    if not text or text.upper() == "ORIGINAL" or len(text) > REWRITE_MAX_CHARS:
        return original
    return text


async def rewrite_question(state: AgentState) -> dict:
    """
    يحوّل سؤال المتابع لسؤال مستقل قبل الـcategory routing.

    مفيش history (أول دور) = مفيش حاجة تتحل، فبنعدي من غير LLM call أصلاً.
    فشل النداء = fail-open للسؤال الأصلي — إعادة الصياغة مش بوابة صلاحية.
    """
    question = state["question"]
    history = state.get("history") or []
    if not history:
        return {"standalone_question": question}

    prompt = build_query_rewrite_prompt(question, history)
    try:
        raw = await complete_chat(state["model"], [{"role": "user", "content": prompt}])
    except APIError as exc:
        logger.warning("Query rewrite call failed (model=%s): %r", state["model"], exc)
        return {"standalone_question": question}
    return {"standalone_question": parse_rewritten_question(raw, question)}


async def decide_category(state: AgentState) -> dict:
    """قرار الـagent: أنهي category ليها السؤال — LLM بـprompt-then-parse وallowlist صارم.

    قبل نداء الـLLM: طلب الإجراء الواضح (زي "محتاج تذكرة IT") بيتحسم deterministic
    من سجل الـtools، عشان المسار العام مايبلعوش. ده بيوفّر نداء الـcategory
    (quota) وبيضمن إن الطلب يعدّي على check_permission وselect_action وtool_gate.
    """
    question = _effective_question(state)
    tool = select_tool(question)
    if tool is not None:
        return {
            "decided_category": None,
            "is_general": False,
            "pending_tool": tool.name,
            "pending_tool_arguments": {},
        }

    prompt = build_category_decision_prompt(question, state["history"])
    try:
        raw = await complete_chat(state["model"], [{"role": "user", "content": prompt}])
    except APIError as exc:
        # فشل النداء نفسه (network/rate limit): نفس فلسفة الـparse الفاشل — fallback
        # آمن لـNone (scope كامل للـrole) بدل ما نمنع الموظف. الباقي (bug) بيرمى عادي.
        logger.warning("Category decision call failed (model=%s): %r", state["model"], exc)
        return {"decided_category": None, "is_general": False}
    category, is_general = parse_category_decision(raw)
    return {"decided_category": category, "is_general": is_general}


def parse_category_decision(raw: str) -> tuple[str | None, bool]:
    """يطلّع (category، is_general) من رد الموديل.

    category: واحدة معروفة أو None (fallback آمن دايماً — None = بحث في كل scope
    الـrole المسموح). is_general: True لو الموديل صنّف السؤال كعام (تحية/قدرات/شكر)
    → مسار مباشر بدون صلاحية ولا retrieval.
    """
    reply = raw.strip().strip("`'\" .").lower()
    if reply in _CATEGORY_TOKENS:
        return _category_from_token(reply), reply == "general"
    # الموديل ممكن يضيف كلام حوالين الـtoken — أول token معروف يظهر بنص الرد يحسم.
    for token in _CATEGORY_TOKENS:
        if re.search(rf"\b{re.escape(token)}\b", reply):
            return _category_from_token(token), token == "general"
    return None, False


def _category_from_token(token: str) -> str | None:
    """general/none = مفيش category (None)؛ غير كده الـtoken نفسه."""
    return None if token in ("general", "none") else token


def parse_decided_category(raw: str) -> str | None:
    """category واحدة معروفة من رد الموديل، أو None (fallback آمن دايماً).

    بترجع الـcategory بس (مش is_general) — الفضل في العقد القديم بتاع الاختبارات.
    """
    return parse_category_decision(raw)[0]


def check_permission(state: AgentState) -> dict:
    """فحص الصلاحية — كود ثابت، بيتكلف عن resolve_categories (مصدر الحقيقة الواحد).

    لو فيه tool اتحدد deterministic في decide_category، بنفحص صلاحية الـrole
    على الـtool الأول (لو الـToolSpec عنده allowed_roles) قبل أي approval.
    """
    tool_name = state.get("pending_tool")
    if tool_name:
        tool = get_tool(tool_name)
        if tool is not None:
            denial = check_tool_permission(state["role"], tool)
            if denial is not None:
                return {
                    "decided_category": None,
                    "permission_result": "denied",
                    "denial_message": denial,
                }

    decided = state["decided_category"]
    if decided is not None and decided not in ALL_CATEGORIES:
        # category مختلقة: مش طلب وصول، دي فشل توجيه — بنرجّعها None عشان
        # retrieve يبحث في scope الـrole كله، ونثبّت القيمة النضيفة في الـstate.
        decided = None
    try:
        resolve_categories(state["role"], decided)
    except PermissionDeniedError as exc:
        return {"decided_category": None, "permission_result": "denied", "denial_message": str(exc)}
    return {"decided_category": decided, "permission_result": "allowed", "denial_message": None}


def select_action(state: AgentState) -> dict:
    """يختار tool من السجل (أو اللي decide_category حدده deterministic) — None = RAG."""
    question = _effective_question(state)
    tool = get_tool(state["pending_tool"]) if state.get("pending_tool") else select_tool(question)
    if tool is None:
        return {"pending_tool": None, "pending_tool_arguments": {}}
    return {"pending_tool": tool.name, "pending_tool_arguments": tool.build_arguments(question)}


def tool_gate(state: AgentState) -> dict:
    """
    البوابة الوحيدة لتنفيذ أي tool: interrupt() قبل التنفيذ لو requires_approval.

    بيتعاد من أوله عند الاستئناف، فمفيش أي side effect قبل interrupt() — الـtool
    نفسه هو أول حاجة بتتكتب (وهو اللي بيكتب التذكرة + الـaudit atomic).
    """
    tool = get_tool(state["pending_tool"]) if state.get("pending_tool") else None
    if tool is None:
        raise ValueError(f"tool مش مسجّل: {state.get('pending_tool')!r}")
    arguments = state.get("pending_tool_arguments") or {}
    question = _effective_question(state)

    if tool.requires_approval:
        decision = interrupt({"tool": tool.name, "arguments": arguments})
        # أي رد غير {"approved": True} = إلغاء (fail-safe) — مش تنفيذ.
        if not isinstance(decision, dict) or not decision.get("approved"):
            return {
                "action_result": "cancelled",
                "action_message": cancelled_message(question),
                "action_data": {},
            }

    result = tool.run(state, arguments)
    return {"action_result": "created", "action_message": result.message, "action_data": result.data}


def retrieve(state: AgentState) -> dict:
    """retrieval بالصلاحيات + تطبيق حد الصلة على الـtop-1 (منقول من chat.py زي ما هو)."""
    chunks = retrieve_chunks(
        query=_effective_question(state), role=state["role"], category=state["decided_category"], top_k=TOP_K
    )
    retrieval_ok = bool(chunks) and chunks[0].similarity_score >= RETRIEVAL_RELEVANCE_THRESHOLD
    return {"retrieved_chunks": chunks, "retrieval_ok": retrieval_ok}


def needs_self_check(top_similarity: float) -> bool:
    """هل درجة أفضل chunk في نطاق الشك؟ (عدّت حد الصلة بس مش على الثقة الكافية).

    الحافة السفلى مضمونة أصلاً من retrieve، لكن بنكتبها هنا صريحة عشان الدالة
    تفضل صح لو اتندت من مكان تاني، وتفضل مفهومة كـ"تعريف النطاق" في الاختبار.
    """
    return RETRIEVAL_RELEVANCE_THRESHOLD <= top_similarity < SELF_CHECK_TRUSTED_SCORE


def parse_answerable(raw: str) -> bool | None:
    """YES/NO من رد الموديل، أو None لو الرد مش مفهوم (الكولر بيقرر fail-open)."""
    reply = raw.strip().strip("`'\" .!").upper()
    if reply.startswith("NO"):
        return False
    if reply.startswith("YES"):
        return True
    return None


async def self_check(state: AgentState) -> dict:
    """تتحقق إن الـchunks فيها إجابة فعلية قبل ما نصرف رد (بين retrieve وrespond).

    بره نطاق الشك مش بنصرف LLM call خالص: فوق 0.70 الثقة كافية، وتحت 0.60
    الـretrieval أصلاً رجّع "مش لاقي". الـfail-open مقصود: عطل في النداء أو رد
    مش مفهوم مايمنعش الموظف — بيرجع للحالة اللي كانت قبل الـnode وبيتسجل في اللوج.
    """
    chunks = state["retrieved_chunks"]
    if not needs_self_check(chunks[0].similarity_score):
        return {"answerable": True}

    prompt = build_answerability_prompt(_effective_question(state), chunks)
    try:
        raw = await complete_chat(state["model"], [{"role": "user", "content": prompt}])
    except APIError as exc:
        logger.warning("Self-check call failed (model=%s): %r", state["model"], exc)
        return {"answerable": True}

    verdict = parse_answerable(raw)
    if verdict is None:
        logger.warning("Unparseable self-check reply (model=%s): %r", state["model"], raw)
        return {"answerable": True}
    return {"answerable": verdict}


async def respond(state: AgentState) -> dict:
    """الإجابة من الـcontext المفلتر بالصلاحيات — مع guard حتمي لرد "مش لاقي".

    لو الموديل رجّع NOT_FOUND_MESSAGE بالظبط رغم إن الـchunks عدّت الـrelevance
    gate، بنعمل إعادة واحدة ببرومبت أشد (بدون ما نبعت الـnot-found للـstream)،
    ولو الإعادة برضه not-found بنبعت الرسالة الحتمية مرة واحدة وبدون مصادر.
    الحد الأقصى محاولتين إجمالاً (الأولى + واحدة) عشان الـquota.

    الإعادة على الـstream الفاضي لسه موجودة لنفس سببها القديم: موديلات
    الـreasoning المجانية بتسحب ميزانية الـtokens وتسيّب الـcontent فاضي.
    """
    writer = get_stream_writer()
    chunks = state["retrieved_chunks"]
    history = state["history"]
    question = _effective_question(state)
    retry_with_stricter_prompt = False

    for attempt in range(_EMPTY_STREAM_MAX_ATTEMPTS):
        messages = [
            {
                "role": "system",
                "content": build_grounded_system_prompt(chunks, retry=retry_with_stricter_prompt),
            },
            *history,
            {"role": "user", "content": question},
        ]
        try:
            outcome, answer_model = await _stream_grounded_answer(
                state["model"], messages, writer
            )
        except APIError as exc:
            logger.warning("OpenRouter streaming failed (model=%s): %r", state["model"], exc)
            writer(_error_payload(MODEL_ERROR_MESSAGE, error_code_for_api_error(exc)))
            return {}

        if outcome == "answer":
            _write_answer_model(writer, answer_model)
            return {}
        if outcome == "not_found":
            logger.info(
                "Grounded answer returned not-found (model=%s, attempt=%d/%d)",
                state["model"], attempt + 1, _EMPTY_STREAM_MAX_ATTEMPTS,
            )
            retry_with_stricter_prompt = True
            if attempt + 1 < _EMPTY_STREAM_MAX_ATTEMPTS:
                continue
            writer({"type": "token", "text": NOT_FOUND_MESSAGE})
            return {}

        logger.warning(
            "Empty answer stream (model=%s, attempt=%d/%d)",
            state["model"], attempt + 1, _EMPTY_STREAM_MAX_ATTEMPTS,
        )
        retry_with_stricter_prompt = False

    writer(_error_payload(EMPTY_ANSWER_MESSAGE, ERROR_CODE_EMPTY_ANSWER))
    return {}


async def _stream_grounded_answer(
    model: str, messages: list[dict], writer
) -> tuple[Literal["answer", "empty", "not_found"], str | None]:
    """يبثّ tokens مع تأخير الجزء اللي لسه ممكن يكون NOT_FOUND_MESSAGE.

    لو الرد بدأ بنفس بادئة رسالة not-found بنستنى لحد ما يختلف أو يخلص؛ كده
    مانبعتش not-found للمستخدم قبل ما نعرف هل محتاج retry. أول ما يختلف
    النص بنبعت الـbuffer كله ونكمّل streaming عادي. بيرجّع كمان الموديل اللي
    بعت الإجابة فعلاً (لو الـstream المتعمول patch مابيرجّعوش، يبقى None).
    """
    buffered_parts: list[str] = []
    flushed = False
    stream = stream_chat_completion(model, messages)
    async for text in stream:
        if flushed:
            writer({"type": "token", "text": text})
            continue
        buffered_parts.append(text)
        if NOT_FOUND_MESSAGE.startswith("".join(buffered_parts).strip()):
            continue
        writer({"type": "token", "text": "".join(buffered_parts)})
        flushed = True

    model_used = getattr(stream, "model_used", None)
    answer_model = model_used if isinstance(model_used, str) and model_used else None
    if flushed:
        return "answer", answer_model
    answer = "".join(buffered_parts)
    if not answer.strip():
        return "empty", answer_model
    if answer.strip() == NOT_FOUND_MESSAGE:
        return "not_found", answer_model
    writer({"type": "token", "text": answer})
    return "answer", answer_model


# كلمات اكتشاف سؤال القدرات (meta) — عربي/إنجليزي. الـmatch على النص كله بـlower().
_CAPABILITY_KEYWORDS = (
    "what can you",
    "what can i ask",
    "what can you help",
    "help me with",
    "your capabilities",
    "what do you do",
    "what are you",
    "who are you",
    "ماذا يمكنك",
    "ممكن تساعدني",
    "تقدر تساعدني",
    "تقدر تفعل",
    "إيه اللي تقدر",
    "ايه اللي تقدر",
    "اللي تقدر",
    "تقدر تعمل",
    "قدراتك",
    "بتقدم ايه",
)

# أسماء الـcategories المعروضة في رد القدرات — مفاتيحها هي الـtokens الفعلية.
_CATEGORY_LABELS = {
    "property_listings": ("Property Listings", "العقارات المتاحة"),
    "payment_policies": ("Payment Policies", "سياسات الدفع والتقسيط"),
    "company_info_support": ("Company Info & Support", "معلومات الشركة والدعم"),
}


def _is_capability_question(question: str) -> bool:
    lowered = question.lower()
    return any(keyword in lowered for keyword in _CAPABILITY_KEYWORDS)


def _capability_message(role: str, arabic: bool) -> str:
    """رد قدرات role-aware: بيسرد بس الـcategories المسموحة للـrole (من resolve_categories)."""
    labels = [_CATEGORY_LABELS[category][1 if arabic else 0] for category in resolve_categories(role, None)]
    if arabic:
        return "أنا المساعد الداخلي لـReel Estate. أقدر أساعدك في: " + "، ".join(labels) + "."
    return "I'm the Reel Estate internal assistant. I can help you with: " + ", ".join(labels) + "."


async def general_response(state: AgentState) -> dict:
    """رد مباشر خفيف لسؤال عام — بدون صلاحية ولا retrieval ولا tool (PRD §6).

    سؤال القدرات = قائمة role-aware من resolve_categories (مضمون مايجرّبش category
    ممنوعة). تحية/شكر/كلام صغير = رد LLM قصير بنفس لغة الرسالة. نفس فلسفة respond
    في الـretry على الـstream الفاضي.
    """
    writer = get_stream_writer()
    question = _effective_question(state)

    if _is_capability_question(question):
        writer({"type": "token", "text": _capability_message(state["role"], is_arabic(question))})
        return {}

    messages = [
        {"role": "system", "content": build_general_system_prompt(question)},
        *state["history"],
        {"role": "user", "content": question},
    ]
    for attempt in range(_EMPTY_STREAM_MAX_ATTEMPTS):
        answer_parts: list[str] = []
        stream = stream_chat_completion(state["model"], messages)
        try:
            async for text in stream:
                answer_parts.append(text)
                writer({"type": "token", "text": text})
        except APIError as exc:
            logger.warning("General reply streaming failed (model=%s): %r", state["model"], exc)
            writer(_error_payload(MODEL_ERROR_MESSAGE, error_code_for_api_error(exc)))
            return {}
        if "".join(answer_parts).strip():
            _write_answer_model(writer, getattr(stream, "model_used", None))
            return {}
        logger.warning(
            "Empty general reply stream (model=%s, attempt=%d/%d)",
            state["model"], attempt + 1, _EMPTY_STREAM_MAX_ATTEMPTS,
        )
    writer(_error_payload(EMPTY_ANSWER_MESSAGE, ERROR_CODE_EMPTY_ANSWER))
    return {}


def route_after_category(state: AgentState) -> Literal["general", "check_permission"]:
    """سؤال عام → رد مباشر؛ غير كده → فحص الصلاحية زي المعتاد."""
    return "general" if state.get("is_general") else "check_permission"


def route_after_permission(state: AgentState) -> Literal["denied", "select_action"]:
    return "denied" if state["permission_result"] == "denied" else "select_action"


def route_after_action(state: AgentState) -> Literal["tool", "retrieve"]:
    return "tool" if state.get("pending_tool") else "retrieve"


def route_after_retrieve(state: AgentState) -> Literal["verify", "not_found"]:
    return "verify" if state["retrieval_ok"] else "not_found"


def route_after_self_check(state: AgentState) -> Literal["respond", "not_found"]:
    return "respond" if state["answerable"] else "not_found"


# __all__: اللي بيستهلكه graph.py واختبارات الـrouting/rewrite أوفلاين.
__all__ = [
    "HISTORY_MAX_MESSAGES",
    "RETRIEVAL_RELEVANCE_THRESHOLD",
    "REWRITE_MAX_CHARS",
    "SELF_CHECK_TRUSTED_SCORE",
    "check_permission",
    "decide_category",
    "general_response",
    "load_history",
    "needs_self_check",
    "reset_turn_state",
    "parse_answerable",
    "parse_category_decision",
    "parse_decided_category",
    "parse_rewritten_question",
    "respond",
    "retrieve",
    "rewrite_question",
    "route_after_action",
    "route_after_category",
    "route_after_permission",
    "route_after_retrieve",
    "route_after_self_check",
    "select_action",
    "self_check",
    "tool_gate",
]
