"""
الـstate المشترك بين nodes الـagent (Tech-Stack.md قسم 5 — structured state، مش نص في الـprompt).

TypedDict بـtotal=False عشان كل node يرجّع تحديث جزئي بالحقول اللي غيّرها بس —
LangGraph بيدمج الـupdates على نفس المفاتيح، فمفيش حاجة تتكتب فوق عن طريق الغلط.

الـrole بيدخل الـstate من أول خطوة كقيمة structured، والـLLM ماليش أي طريق
يعدّلها (الـnodes بتقراها بس). حقول الإدخال (user_id, role, question,
conversation_id, model) بتتحدد مرة واحدة في /chat ومحدش بيعدّلها.

كل قرار بيتاخد في node بيتكتب في الـstate كـقيمة منطقية/مُعرّف — الـrouting
بيقرا الحقول دي بس، مش نص مولّد من الموديل. الحقول المؤقتة لكل دور بتتصفّر في
reset_turn_state أول أي /chat جديد قبل load_history.
"""

from typing import TypedDict
from uuid import UUID

from app.rag.retrieval import RetrievedChunk


def new_turn_state_defaults() -> dict:
    """القيم الابتدائية لحقول الدور المؤقتة — مصدر واحد للـreset ولـinput /chat."""
    return {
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


class AgentState(TypedDict, total=False):
    # إدخال — بيتحدد من /chat قبل تشغيل الـgraph
    user_id: UUID
    role: str
    question: str
    conversation_id: UUID | None
    model: str

    # load_history
    history: list[dict[str, str]]  # {"role": "user"|"assistant", "content": ...}

    # rewrite_question — السؤال بعد ما يتحوّل لصيغة مستقلة (أو نفسه لو مستقل أصلاً).
    # كل الـnodes اللي بعد كده بتقرا دي بدل question، عشان الـreference يتحل مرة واحدة.
    standalone_question: str | None

    # decide_category — None = سؤال عام/ملوش category واضحة (بحث في كل scope الـrole)
    decided_category: str | None
    # decide_category — True = سؤال عام (تحية/قدرات/شكر/كلام صغير) مش عن بيانات
    # الشركة → مسار مباشر بدون صلاحية ولا retrieval (PRD §6).
    is_general: bool

    # check_permission
    permission_result: str | None  # "allowed" | "denied"
    denial_message: str | None

    # retrieve
    retrieved_chunks: list[RetrievedChunk]
    retrieval_ok: bool  # فيه chunks وtop-1 عدّى حد الصلة — غير كده الرد الجاهز "مش لاقي"

    # self_check
    answerable: bool  # الـchunks فيها إجابة فعلية — False = الرد الجاهز "مش لاقي"

    # select_action — tool اختاره الـagent (None = سؤال معرفة عادي → retrieve)
    pending_tool: str | None
    pending_tool_arguments: dict[str, str]

    # tool_gate — نتيجة التنفيذ بعد الموافقة/الإلغاء (بتتحفظ كرد assistant في chat.py)
    action_result: str | None  # "created" | "cancelled"
    action_message: str | None
    action_data: dict
