"""تنظيف مشترك بين سكربتات الاختبار: صفوف LangGraph checkpointer لمحادثة.

الـthread_id في الـcheckpointer = conversation_id (راجع app/agent/graph.py).
سكربتات الاختبار بتحذف المحادثة في الآخر، فلازم تمسح الـcheckpoints بتاعتها كمان
عشان مايفضلش صفوف يتيمة في Supabase.
"""

from sqlalchemy import text

from app.db.session import get_session_factory


def delete_checkpoints(thread_id: str) -> None:
    """يمسح صفوف الـcheckpointer الثلاثة لمحادثة (الـmigrations table مش بتتمسح)."""
    with get_session_factory().begin() as session:
        session.execute(
            text("DELETE FROM public.checkpoint_writes WHERE thread_id = :thread_id"),
            {"thread_id": thread_id},
        )
        session.execute(
            text("DELETE FROM public.checkpoint_blobs WHERE thread_id = :thread_id"),
            {"thread_id": thread_id},
        )
        session.execute(
            text("DELETE FROM public.checkpoints WHERE thread_id = :thread_id"),
            {"thread_id": thread_id},
        )
