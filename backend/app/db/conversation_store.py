"""
قراية وكتابة المحادثات والرسايل (conversations / messages) بـSQL مباشر على session.py.

كل دالة بتفتح transaction لوحدها وبتعمل commit في الآخر (sessionmaker.begin()).
"""

import json
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import text

from app.db.session import get_session_factory


class ConversationSummary(BaseModel):
    id: UUID
    title: str | None
    created_at: datetime
    pinned: bool = False


class StoredMessage(BaseModel):
    id: UUID
    role: Literal["user", "assistant"]
    content: str
    sources: list[dict]
    created_at: datetime


def list_conversations(user_id: UUID) -> list[ConversationSummary]:
    """محادثات الموظف: المثبّتة الأول (الأحدث تثبيتاً)، وبعدها الأحدث إنشاءً."""
    with get_session_factory().begin() as session:
        rows = session.execute(
            text(
                "SELECT id, title, created_at, (pinned_at IS NOT NULL) AS pinned "
                "FROM public.conversations "
                "WHERE user_id = :user_id "
                "ORDER BY pinned_at DESC NULLS LAST, created_at DESC, id DESC"
            ),
            {"user_id": user_id},
        ).mappings()
        return [ConversationSummary(**row) for row in rows]


def find_conversation(conversation_id: UUID, user_id: UUID) -> ConversationSummary | None:
    """المحادثة لو موجودة **وبتاعة الموظف ده** — غير كده None (من غير ما نفرّق بين الحالتين)."""
    with get_session_factory().begin() as session:
        row = session.execute(
            text(
                "SELECT id, title, created_at, (pinned_at IS NOT NULL) AS pinned "
                "FROM public.conversations "
                "WHERE id = :conversation_id AND user_id = :user_id"
            ),
            {"conversation_id": conversation_id, "user_id": user_id},
        ).mappings().one_or_none()
        return ConversationSummary(**row) if row else None


def update_conversation(
    conversation_id: UUID,
    user_id: UUID,
    *,
    title: str | None = None,
    pinned: bool | None = None,
) -> ConversationSummary | None:
    """تعديل عنوان و/أو تثبيت المحادثة للمالك في UPDATE واحدة.

    title=None معناها سيب العنوان الحالي (الـendpoint بيمنع null صريح).
    pinned=None معناها سيب حالة التثبيت؛ True = ثبّت من غير ما تغيّر وقت التثبيت
    لو كانت مثبّتة؛ False = افصل. None = مش موجودة أو مش بتاعة الموظف.
    """
    with get_session_factory().begin() as session:
        row = session.execute(
            text(
                "UPDATE public.conversations "
                "SET title = CASE WHEN :update_title THEN :title ELSE title END, "
                "pinned_at = CASE "
                "WHEN CAST(:pinned AS boolean) IS NULL THEN pinned_at "
                "WHEN CAST(:pinned AS boolean) THEN COALESCE(pinned_at, now()) "
                "ELSE NULL END "
                "WHERE id = :conversation_id AND user_id = :user_id "
                "RETURNING id, title, created_at, (pinned_at IS NOT NULL) AS pinned"
            ),
            {
                "conversation_id": conversation_id,
                "user_id": user_id,
                "update_title": title is not None,
                "title": title,
                "pinned": pinned,
            },
        ).mappings().one_or_none()
        return ConversationSummary(**row) if row else None


def delete_conversation(conversation_id: UUID, user_id: UUID) -> bool:
    """حذف نهائي للمالك: المحادثة + رسايلها (cascade) + checkpoints الـthread.

    كل الـdeletes في transaction واحدة (sessionmaker.begin): لو أي statement فشل
    بيحصل rollback للمحادثة/الرسايل/الـcheckpoints مع بعض. الـownership في شرط
    الـDELETE نفسه، فمحادثة مش بتاعة الموظف بترجع False من غير أي حذف.
    """
    with get_session_factory().begin() as session:
        deleted_id = session.execute(
            text(
                "DELETE FROM public.conversations "
                "WHERE id = :conversation_id AND user_id = :user_id RETURNING id"
            ),
            {"conversation_id": conversation_id, "user_id": user_id},
        ).scalar_one_or_none()
        if deleted_id is None:
            return False

        params = {"thread_id": str(conversation_id)}
        session.execute(text("DELETE FROM public.checkpoint_writes WHERE thread_id = :thread_id"), params)
        session.execute(text("DELETE FROM public.checkpoint_blobs WHERE thread_id = :thread_id"), params)
        session.execute(text("DELETE FROM public.checkpoints WHERE thread_id = :thread_id"), params)
        return True


def list_messages(conversation_id: UUID) -> list[StoredMessage]:
    """رسايل المحادثة بالترتيب الزمني."""
    with get_session_factory().begin() as session:
        rows = session.execute(
            text(
                "SELECT id, role, content, sources, created_at FROM public.messages "
                "WHERE conversation_id = :conversation_id ORDER BY created_at"
            ),
            {"conversation_id": conversation_id},
        ).mappings()
        return [StoredMessage(**row) for row in rows]


def create_conversation(user_id: UUID, title: str, conversation_id: UUID | None = None) -> UUID:
    """
    ينشئ محادثة جديدة ويرجّع الـid بتاعها.

    `conversation_id` اختياري: /chat بيولّد الـid قبل تشغيل الـgraph عشان يبقى
    نفس الـthread_id بتاع الـcheckpointer (interrupt/resume)، وبعدين بيمرره
    هنا عشان صف المحادثة في الداتابيز يطابق نفس الـid. None = الداتابيز تولّد id.

    Raises:
        sqlalchemy.exc.IntegrityError: الـuser_id مش موجود في profiles (foreign key).
    """
    with get_session_factory().begin() as session:
        return session.execute(
            text(
                "INSERT INTO public.conversations (id, user_id, title) "
                "VALUES (COALESCE(CAST(:conversation_id AS uuid), gen_random_uuid()), :user_id, :title) "
                "RETURNING id"
            ),
            {"conversation_id": conversation_id, "user_id": user_id, "title": title},
        ).scalar_one()


def add_message(
    conversation_id: UUID,
    role: Literal["user", "assistant"],
    content: str,
    sources: list[dict],
) -> None:
    """يضيف رسالة للمحادثة. sources بتتخزن jsonb (فاضية لرسايل الـuser)."""
    with get_session_factory().begin() as session:
        session.execute(
            text(
                "INSERT INTO public.messages (conversation_id, role, content, sources) "
                "VALUES (:conversation_id, :role, :content, CAST(:sources AS jsonb))"
            ),
            {
                "conversation_id": conversation_id,
                "role": role,
                "content": content,
                "sources": json.dumps(sources, ensure_ascii=False),
            },
        )
