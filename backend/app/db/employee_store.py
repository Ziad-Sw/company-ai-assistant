"""
قراية وكتابة صفوف الموظفين في public.profiles (نفس نمط document_store — bind params).

الإيميل **مش هنا**: عايش في auth.users بس (schema.sql قسم 2 — profiles مفيهوش
عمود إيميل بالتصميم)، فدمجه بيه بيحصل في طبقة الـAPI عبر admin API بتاع Supabase.

عمليات التعديل/الحذف بتاخد pg_advisory_xact_lock واحد لكل عمليات الموظفين:
فحص "آخر Admin" deterministic (Tech-Stack.md قسم 3)، والـguard والكتابة في نفس
الـtransaction — فمفيش طلبين متوازيين يعدّوا الفحص ويخلّوا النظام من غير admin.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import audit_store
from app.db.session import get_session_factory

__all__ = [
    "EmployeeNotFoundError",
    "EmployeeRow",
    "LastAdminError",
    "create_employee_profile",
    "delete_employee",
    "find_employee",
    "list_employees",
    "update_employee",
]

# مفتاح ثابت لأي عملية بتغيّر role/وجود موظف — بيسلسل فحص آخر Admin مع التنفيذ.
_ADMIN_GUARD_LOCK_KEY = 20261121


class EmployeeRow(BaseModel):
    id: UUID
    full_name: str
    role: str
    created_at: datetime


class EmployeeNotFoundError(LookupError):
    """الموظف مش موجود في profiles — الـAPI بيحوّلها 404."""


class LastAdminError(RuntimeError):
    """العملية هتخلّي النظام من غير admin — الـAPI بيحوّلها 409."""


_LIST_SQL = text(
    """
    SELECT id, full_name, role, created_at
    FROM public.profiles
    ORDER BY created_at ASC
    """
)

_LIST_BY_ROLE_SQL = text(
    """
    SELECT id, full_name, role, created_at
    FROM public.profiles
    WHERE role = :role
    ORDER BY created_at ASC
    """
)

_FIND_SQL = text(
    """
    SELECT id, full_name, role, created_at
    FROM public.profiles
    WHERE id = :user_id
    """
)

_LOCK_SQL = text("SELECT pg_advisory_xact_lock(:key)")

_COUNT_ADMINS_SQL = text("SELECT count(*) FROM public.profiles WHERE role = 'admin'")

_UPDATE_SQL = text(
    """
    UPDATE public.profiles
    SET full_name = COALESCE(:full_name, full_name),
        role = COALESCE(:role, role)
    WHERE id = :user_id
    RETURNING id, full_name, role, created_at
    """
)

_DELETE_SQL = text("DELETE FROM public.profiles WHERE id = :user_id")

_INSERT_PROFILE_SQL = text(
    """
    INSERT INTO public.profiles (id, full_name, role)
    VALUES (:user_id, :full_name, :role)
    """
)


def _row_from_mapping(row: Mapping[str, Any]) -> EmployeeRow:
    return EmployeeRow(
        id=row["id"],
        full_name=row["full_name"],
        role=row["role"],
        created_at=row["created_at"],
    )


def _lock_employee_mutations(session: Session) -> None:
    session.execute(_LOCK_SQL, {"key": _ADMIN_GUARD_LOCK_KEY})


def _admin_count(session: Session) -> int:
    return session.execute(_COUNT_ADMINS_SQL).scalar_one()


def _assert_not_last_admin(
    session: Session, current: EmployeeRow, *, keeps_admin: bool
) -> None:
    """الفحص الوحيد لآخر Admin — بيتنادى من UPDATE الـrole ومن DELETE."""
    if keeps_admin:
        return
    if current.role == "admin" and _admin_count(session) <= 1:
        raise LastAdminError(str(current.id))


def _find_in_session(session: Session, user_id: UUID) -> EmployeeRow | None:
    row = session.execute(_FIND_SQL, {"user_id": user_id}).mappings().one_or_none()
    return _row_from_mapping(row) if row is not None else None


def list_employees(role: str | None = None) -> list[EmployeeRow]:
    """كل الموظفين، أو حسب role واحد (فلتر الـAPI — بحث الاسم/الإيميل في الـAPI)."""
    with get_session_factory().begin() as session:
        if role is None:
            rows = session.execute(_LIST_SQL).mappings()
        else:
            rows = session.execute(_LIST_BY_ROLE_SQL, {"role": role}).mappings()
        employees = [_row_from_mapping(row) for row in rows]
    return employees


def find_employee(user_id: UUID) -> EmployeeRow | None:
    with get_session_factory().begin() as session:
        return _find_in_session(session, user_id)


def create_employee_profile(
    user_id: UUID,
    *,
    full_name: str,
    role: str,
    actor_id: UUID,
) -> None:
    """صف الـprofile + سطر audit في نفس الـtransaction.

    الـAPI بيدعوها بعد ما حساب auth.users اتعمل: لو الكتابة هنا فشلت، الـAPI
    بيمسح حساب الـAuth (compensating delete) — فالـaudit مايتسجلش لحساب مش
    موجود، ومايبقاش فيه موظف اتعمل من غير سطر سجل.
    """
    with get_session_factory().begin() as session:
        session.execute(
            _INSERT_PROFILE_SQL,
            {"user_id": user_id, "full_name": full_name, "role": role},
        )
        audit_store.insert_audit(session, actor_id, "add_employee", "employee", user_id)


def update_employee(
    user_id: UUID,
    *,
    full_name: str | None,
    role: str | None,
    actor_id: UUID,
) -> EmployeeRow:
    """تعديل الاسم و/أو الـrole + سطر audit في نفس الـtransaction.

    لو التعديل بيشيل صلاحية admin من آخر admin في النظام → LastAdminError
    (Tech-Stack.md قسم 3: الفحص مطلوب على UPDATE الـrole كمان، مش الحذف بس).
    """
    with get_session_factory().begin() as session:
        _lock_employee_mutations(session)
        current = _find_in_session(session, user_id)
        if current is None:
            raise EmployeeNotFoundError(str(user_id))
        _assert_not_last_admin(
            session, current, keeps_admin=role is None or role == "admin"
        )

        row = session.execute(
            _UPDATE_SQL,
            {"user_id": user_id, "full_name": full_name, "role": role},
        ).mappings().one()
        audit_store.insert_audit(session, actor_id, "edit_employee", "employee", user_id)
        return _row_from_mapping(row)


def delete_employee(user_id: UUID, *, actor_id: UUID) -> None:
    """حذف صف الـprofile + سطر audit في نفس الـtransaction.

    الـaudit بيتكتب **قبل** الحذف عشان الـactor_id يفضل موجود لو الـadmin بيحذف
    نفسه (الـFK الجديد ON DELETE SET NULL بيحوّله NULL بعد كده — migration 004).
    حذف حساب auth.users بيحصل بعد كده في طبقة الـAPI (profiles.id مرتبط بيه
    ON DELETE CASCADE، فمفيش صف profile يتيم لو الـauth اتمسح).
    """
    with get_session_factory().begin() as session:
        _lock_employee_mutations(session)
        current = _find_in_session(session, user_id)
        if current is None:
            raise EmployeeNotFoundError(str(user_id))
        _assert_not_last_admin(session, current, keeps_admin=False)

        audit_store.insert_audit(session, actor_id, "delete_employee", "employee", user_id)
        session.execute(_DELETE_SQL, {"user_id": user_id})
