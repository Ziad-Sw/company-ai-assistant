"""إدارة المحادثات للـsidebar (PRD 10.3).

- GET /conversations و GET /conversations/{id}: القراءة.
- PATCH /conversations/{id}: إعادة تسمية و/أو تثبيت/فك تثبيت.
- DELETE /conversations/{id}: حذف نهائي (المحادثة + الرسايل + checkpoints).

الـuser_id بيجي من الـJWT المتحقق منه (app/auth/dependencies.py) — مش من
الـclient — فكل موظف شايف/معدّل/حاذف محادثاته هو بس.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, StringConstraints, model_validator

from app.agent.graph import get_compiled_graph
from app.auth.dependencies import AuthenticatedUser, get_current_user
from app.core.thread_locks import thread_lock
from app.db.conversation_store import (
    ConversationSummary,
    StoredMessage,
    delete_conversation,
    find_conversation,
    list_conversations,
    list_messages,
    update_conversation,
)

router = APIRouter(prefix="/conversations", tags=["conversations"])


class PendingApproval(BaseModel):
    """حمولة الـinterrupt المعلّق — نفس شكل event approval_required."""

    tool: str
    arguments: dict[str, str]


CONVERSATION_TITLE_MAX_CHARS = 200


class ConversationUpdate(BaseModel):
    """تعديل جزئي: عنوان غير فاضي و/أو حالة تثبيت — لازم واحد على الأقل."""

    title: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=CONVERSATION_TITLE_MAX_CHARS,
        ),
    ] | None = None
    pinned: bool | None = None

    @model_validator(mode="after")
    def _validate_fields(self) -> "ConversationUpdate":
        if not self.model_fields_set:
            raise ValueError("Provide at least one of title or pinned.")
        if "title" in self.model_fields_set and self.title is None:
            raise ValueError("title cannot be null.")
        if "pinned" in self.model_fields_set and self.pinned is None:
            raise ValueError("pinned cannot be null.")
        return self


class ConversationDetail(ConversationSummary):
    messages: list[StoredMessage]
    # object = فيه pending interrupt حقيقي في الـcheckpointer؛ None = مفيش.
    pending_approval: PendingApproval | None = None
    # boolean صريح للعميل القديم/الجديد عشان مايحتاجش يفسر None.
    has_pending_approval: bool = False
    # آخر رسالة user من غير رد assistant، ومفيش pending approval = دور فشل/انقطع.
    last_turn_incomplete: bool = False


@router.get("", response_model=list[ConversationSummary])
def get_conversations(
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> list[ConversationSummary]:
    """محادثات الموظف الحالي: المثبّتة الأول، ثم الأحدث إنشاءً."""
    return list_conversations(user.user_id)


@router.patch("/{conversation_id}", response_model=ConversationSummary)
def patch_conversation(
    conversation_id: UUID,
    body: ConversationUpdate,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> ConversationSummary:
    """إعادة تسمية و/أو تثبيت/فك تثبيت محادثة يملكها الموظف."""
    updated = update_conversation(
        conversation_id,
        user.user_id,
        title=body.title,
        pinned=body.pinned,
    )
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="المحادثة مش موجودة.")
    return updated


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation_endpoint(
    conversation_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> None:
    """حذف نهائي لمحادثة الموظف وكل رسايلها وcheckpoints الـthread."""
    async with thread_lock(str(conversation_id)):
        deleted = await run_in_threadpool(delete_conversation, conversation_id, user.user_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="المحادثة مش موجودة.")


async def _pending_approval(conversation_id: UUID) -> PendingApproval | None:
    """يقرا الـinterrupt الحقيقي من checkpointer الـthread — مش تخمين من الرسايل."""
    snapshot = await get_compiled_graph().aget_state(
        {"configurable": {"thread_id": str(conversation_id)}}
    )
    interrupts = getattr(snapshot, "interrupts", ())
    if not snapshot.next or not interrupts:
        return None
    value = interrupts[0].value if interrupts else {}
    if not isinstance(value, dict):
        return None
    tool = value.get("tool")
    arguments = value.get("arguments", {})
    if not isinstance(tool, str) or not isinstance(arguments, dict):
        return None
    return PendingApproval(
        tool=tool,
        arguments={str(key): str(item) for key, item in arguments.items()},
    )


@router.get("/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(
    conversation_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> ConversationDetail:
    """
    المحادثة بكل رسايلها بالترتيب الزمني.

    الـownership بيتحقق هنا كمان عشان موظف مايقدرش يفتح محادثة حد تاني بالـid
    بتاعها. 404 سواء المحادثة مش موجودة أو بتاعة حد تاني (مانكشفش إنها موجودة).

    pending_approval/has_pending_approval مصدرهم الـcheckpointer، وlast_turn_incomplete
    مشتق من الرسايل (آخر رسالة user ومفيش pending) — عشان الرد الفاشل مايتقرأش
    غلط كأنه موافقة معلّقة.
    """
    conversation = await run_in_threadpool(find_conversation, conversation_id, user.user_id)
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="المحادثة مش موجودة.")
    messages = await run_in_threadpool(list_messages, conversation_id)
    pending_approval = await _pending_approval(conversation_id)
    return ConversationDetail(
        **conversation.model_dump(),
        messages=messages,
        pending_approval=pending_approval,
        has_pending_approval=pending_approval is not None,
        last_turn_incomplete=pending_approval is None
        and bool(messages)
        and messages[-1].role == "user",
    )
