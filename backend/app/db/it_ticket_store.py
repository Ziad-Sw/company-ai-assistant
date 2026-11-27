"""
تذاكر الدعم الفني (it_tickets) — أول tool محتاج موافقة بشرية (HITL).

الـtool بيكتب التذكرة **وسطر الـaudit في transaction واحدة** (نفس نمط عمليات
الموظفين): لو أي insert فشل، الاتنين بيترجعوا مع بعض — مفيش تذكرة من غير سجل
ولا سجل من غير تذكرة. الـemployee_id بيتاخد من الـstate الموثّق (JWT)، مش من
arguments الـtool، فالموظف مايقدرش ينشئ تذكرة باسم موظف تاني.

الـaudit: action='create_it_ticket' (اسم صريح جديد)، target_type='it_ticket'،
target_id=id التذكرة. الـtarget_id من غير FK عمداً زي باقي الـaudit — السجل
يفضل موجود حتى لو التذكرة اتمسحت.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import text

from app.db.audit_store import insert_audit
from app.db.session import get_session_factory

__all__ = [
    "CREATE_IT_TICKET_ACTION",
    "CreatedTicket",
    "IT_TICKET_TARGET_TYPE",
    "create_ticket_with_audit",
]

CREATE_IT_TICKET_ACTION = "create_it_ticket"
IT_TICKET_TARGET_TYPE = "it_ticket"


class CreatedTicket(BaseModel):
    id: UUID
    employee_id: UUID
    subject: str
    description: str
    created_at: datetime


def create_ticket_with_audit(employee_id: UUID, subject: str, description: str) -> CreatedTicket:
    """
    ينشئ تذكرة دعم IT + سطر audit_logs في transaction واحدة ويرجّع التذكرة.

    Raises:
        sqlalchemy.exc.IntegrityError: الـemployee_id مش موجود في profiles (FK).
    """
    with get_session_factory().begin() as session:
        row = session.execute(
            text(
                """
                INSERT INTO public.it_tickets (employee_id, subject, description)
                VALUES (:employee_id, :subject, :description)
                RETURNING id, employee_id, subject, description, created_at
                """
            ),
            {"employee_id": employee_id, "subject": subject, "description": description},
        ).mappings().one()
        insert_audit(
            session,
            actor_id=employee_id,
            action=CREATE_IT_TICKET_ACTION,
            target_type=IT_TICKET_TARGET_TYPE,
            target_id=row["id"],
        )
        return CreatedTicket(**row)
