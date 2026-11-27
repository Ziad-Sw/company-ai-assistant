"""
سجل الـtools بتاع الـagent + أول tool محتاج موافقة بشرية.

كل tool بيعلن عن نفسه في `ToolSpec`:
- `requires_approval=True` → الـgraph بيمرره على `tool_gate` اللي بيعمل
  `interrupt()` قبل التنفيذ (مش hardcoded لاسم tool معين — الـgate بيقرا
  الـflag من السجل).
- `trigger_keywords` + `build_arguments` → اختيار الـtool وبناء arguments بتاعته
  deterministic من غير LLM call إضافي (حد OpenRouter اليومي 50 request — قرار
  مقصود). أي tool جديد بيعلن نفس الحاجات ويدخل نفس المسار تلقائياً.
- `run(state, arguments)` → التنفيذ. الـemployee_id بيتاخد من `state["user_id"]`
  (الموثّق من الـJWT) مش من arguments، فالـmodel مايقدرش يختار موظف تاني.

مفيش هنا أي أداة بتتنفذ قبل الـgate — `create_it_ticket` هو أول tool في السجل،
وليه `requires_approval=True` صريح.
"""

import re
from dataclasses import dataclass
from typing import Callable

from app.agent.state import AgentState
from app.db.it_ticket_store import create_ticket_with_audit

__all__ = [
    "ToolResult",
    "ToolSpec",
    "TOOLS",
    "cancelled_message",
    "get_tool",
    "is_arabic",
    "select_tool",
]

SUBJECT_MAX_CHARS = 200
DESCRIPTION_MAX_CHARS = 2000

_ARABIC_RE = re.compile(r"[\u0600-\u06FF]")

# كلمات trigger قوية (مش كلمة "ticket" لوحدها — عشان سؤال عادي عن سياسة تذاكر
# مايتحوّلش لإجراء). الـmatch على النص كله بـlower() للاتنين عربي/إنجليزي.
_TICKET_TRIGGER_KEYWORDS = (
    "تذكرة",
    "تيكت",
    "it ticket",
    "support ticket",
    "create a ticket",
    "open a ticket",
    "raise a ticket",
)


def is_arabic(text: str) -> bool:
    """فيه حرف عربي واحد على الأقل — عشان رسالة التأكيد/الإلغاء تبقى بنفس لغة السؤال."""
    return bool(_ARABIC_RE.search(text))


def cancelled_message(question: str) -> str:
    """رسالة الإلغاء الموحّدة لأي tool — بتتحفظ كرد assistant عادي."""
    if is_arabic(question):
        return "تم إلغاء العملية بناءً على طلبك."
    return "Action cancelled at your request."


@dataclass(frozen=True)
class ToolResult:
    """نتيجة تنفيذ tool: النص اللي بيتحفظ كرد assistant + بيانات إضافية للـAPI."""

    message: str
    data: dict


@dataclass(frozen=True)
class ToolSpec:
    """تعريف tool: الوصف، هل محتاج موافقة، إزاي يتختار/تتبني arguments، وإزاي يتنفذ."""

    name: str
    description: str
    requires_approval: bool
    trigger_keywords: tuple[str, ...]
    build_arguments: Callable[[str], dict[str, str]]
    run: Callable[[AgentState, dict[str, str]], ToolResult]

    def matches(self, question: str) -> bool:
        lowered = question.lower()
        return any(keyword in lowered for keyword in self.trigger_keywords)


def _ticket_arguments(question: str) -> dict[str, str]:
    """arguments التذكرة من السؤال المستقل (الـsubject عنوان قصير، والـdescription النص الكامل)."""
    text = question.strip()
    return {
        "subject": text[:SUBJECT_MAX_CHARS],
        "description": text[:DESCRIPTION_MAX_CHARS],
    }


def _create_it_ticket(state: AgentState, arguments: dict[str, str]) -> ToolResult:
    """ينفذ التذكرة (mock) + الـaudit في transaction واحدة، ويصيغ رسالة بلغة السؤال."""
    ticket = create_ticket_with_audit(
        employee_id=state["user_id"],
        subject=arguments["subject"],
        description=arguments["description"],
    )
    question = state.get("standalone_question") or state["question"]
    if is_arabic(question):
        message = f"تم إنشاء تذكرة دعم IT برقم {ticket.id}."
    else:
        message = f"IT support ticket created successfully (ID: {ticket.id})."
    return ToolResult(message=message, data={"ticket_id": str(ticket.id)})


CREATE_IT_TICKET = ToolSpec(
    name="create_it_ticket",
    description="Create an internal IT support ticket for the current employee.",
    requires_approval=True,
    trigger_keywords=_TICKET_TRIGGER_KEYWORDS,
    build_arguments=_ticket_arguments,
    run=_create_it_ticket,
)

# الـregistry: أي tool جديد بيتضاف هنا وبياخد نفس المسار (selection + gate) تلقائياً.
TOOLS: dict[str, ToolSpec] = {tool.name: tool for tool in (CREATE_IT_TICKET,)}


def get_tool(name: str) -> ToolSpec | None:
    """الـtool بالاسم، أو None لو مش مسجّل (الـgate بيعتبر ده خطأ برمجي)."""
    return TOOLS.get(name)


def select_tool(question: str) -> ToolSpec | None:
    """أول tool في السجل الـtrigger keywords بتاعته موجودة في السؤال — غير كده None."""
    return next((tool for tool in TOOLS.values() if tool.matches(question)), None)
