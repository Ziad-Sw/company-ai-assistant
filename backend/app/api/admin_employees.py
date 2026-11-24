"""
Endpoints إدارة الموظفين (Phase 3 — PRD 10.6) — للـadmin بس عبر require_admin.

- GET: قائمة الموظفين من profiles + الإيميل مدموج من auth.users عبر admin API
  (الإيميل عايش في auth.users بس — employee_store مش بيلمسه)، مع فلترة role
  وبحث نصي حر في الاسم/الإيميل.
- POST: إنشاء موظف — الـadmin بيكتب الاسم الإنجليزي + الـrole، والسيرفر
  بيولّد الإيميل تلقائياً من الاسم (`ahmed.ali@reelestate.demo`، وبرقم
  تسلسلي عند التكرار) + password مؤقت قوي يرجّعه **مرة واحدة** في الـresponse —
  مش بيتخزن صريح في أي حتة (hash بس جوه auth.users) ولا بيتسجل في اللوج.
- PATCH: تعديل الاسم و/أو الـrole — الـrole ساري فوراً لأن كل request بيقراه
  من profiles. في guard deterministic على آخر Admin (Tech-Stack.md قسم 3).
- POST /reset-password: password مؤقت جديد عبر admin API، بيتعرض مرة واحدة.
- DELETE: حذف نهائي — guard آخر Admin، والسجل بيتكتب قبل الحذف في نفس الـtransaction.
- GET /{id}/audit: سجل العمليات على الموظف (PRD 10.6-و) — لسه شغال بعد حذفه.

الفشل بعد إنشاء حساب الـAuth (مثلاً insert الـprofile) بيمسح حساب الـAuth
تاني (compensating delete) — مفيش حسابات يتيمة من غير profile.
"""

from __future__ import annotations

import logging
import re
import secrets
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import AliasChoices, BaseModel, Field, field_validator, model_validator
from supabase import Client
from supabase_auth.errors import AuthApiError
from supabase_auth.types import User

from app.auth.dependencies import AuthenticatedUser, require_admin
from app.db import audit_store, employee_store
from app.db.supabase_client import get_supabase

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/employees", tags=["admin-employees"])

EMAIL_DOMAIN = "reelestate.demo"

# أقصى عدد محاولات لتوليد إيميل فريد — نظرياً سقف حماية من loop لا نهائي.
_MAX_EMAIL_SUFFIX_ATTEMPTS = 50

# حد الـlocal-part في RFC 5322 (قبل @) — اسم أطول من كده بيعمل إيميل GoTrue بيرفضه.
_EMAIL_LOCAL_MAX_LEN = 64

_AUTH_FAILED_MESSAGE = "فشل إنشاء حساب الـAuth — جرب تاني."
_PROFILE_FAILED_MESSAGE = "اتعمل حساب الـAuth بس فشل ربطه بصف الموظف — التغييرات اترجعت، جرب تاني."
_NOT_FOUND_MESSAGE = "الموظف ده مش موجود."
_LAST_ADMIN_MESSAGE = "لازم يفضل Admin واحد على الأقل في النظام."
_RESET_FAILED_MESSAGE = "فشل تعيين الباسورد المؤقت — جرب تاني."
_ENGLISH_NAME_MESSAGE = "الاسم لازم يكون بحروف إنجليزية بس — الإيميل بيتولّد من الاسم ده."
_NAME_TOO_LONG_MESSAGE = "الاسم طويل جدًا للإيميل — جرّب اسم أقصر (الحد 64 حرف قبل @)."
_EMAIL_GENERATION_FAILED_MESSAGE = "مش قادرين نولّد إيميل فريد للموظف ده — جرب اسم تاني."

# الأدوار المسموحة (CHECK constraint في schema.sql) — مصدر واحد للـtype alias.
EmployeeRole = Literal["sales", "hr", "admin"]


class EmployeeSummary(BaseModel):
    id: UUID
    full_name: str
    role: str
    email: str | None
    created_at: datetime


class EmployeeCreate(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    role: EmployeeRole


class EmployeeUpdate(BaseModel):
    """PATCH — حقل واحد على الأقل. بيقبل "name" كـalias للـfull_name
    (PRD 10.6-ج بيسّميه "الاسم"، وعمود الداتابيز full_name)."""

    full_name: str | None = Field(
        default=None,
        max_length=120,
        validation_alias=AliasChoices("full_name", "name"),
    )
    role: EmployeeRole | None = None

    @field_validator("full_name")
    @classmethod
    def _strip_full_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("الاسم مينفعش يبقى فاضي.")
        return stripped

    @model_validator(mode="after")
    def _require_a_field(self) -> "EmployeeUpdate":
        if self.full_name is None and self.role is None:
            raise ValueError("لازم full_name أو role على الأقل.")
        return self


class EmployeeCredentials(BaseModel):
    """الكريدنشيالز المؤقتة — بتظهر مرة واحدة في الـresponse دي بس."""

    id: UUID
    email: str
    full_name: str
    role: EmployeeRole
    temp_password: str


def _iter_auth_users(sb: Client):
    """كل مستخدمي auth.users صفحة صفحة (نفس نمط seed_demo_accounts — العدد متوقع صغير)."""
    page = 1
    while True:
        users = sb.auth.admin.list_users(page=page, per_page=50)
        yield from users
        if len(users) < 50:
            return
        page += 1


def _find_auth_user_by_email(sb: Client, email: str) -> User | None:
    target = email.lower()
    for user in _iter_auth_users(sb):
        if (user.email or "").lower() == target:
            return user
    return None


def _email_map(sb: Client) -> dict[UUID, str]:
    # supabase-py بيرجّع user.id كنص (مش UUID) — بتحوّل هنا عشان مفتاح الـlookup
    # يتطابق مع employee.id القادم من الداتابيز.
    emails: dict[UUID, str] = {}
    for user in _iter_auth_users(sb):
        if user.email:
            emails[UUID(str(user.id))] = user.email
    return emails


def _email_local_from_full_name(full_name: str) -> str:
    """الاسم الإنجليزي → local-part صالح للإيميل.

    lowercase، الكلمات بينهم نقطة، وأي حاجة مش [a-z0-9.] بتتشال. النقط المتكررة
    والطرفية بتتشال كمان: «Ahmed . Ali» → `ahmed.ali` (مش `ahmed...ali`)،
    و«Ahmed.» → `ahmed` (مش `ahmed.`) — الاتنين invalid حسب RFC 5322 وGoTrue
    بيرفضهم، فكان الموظف بياخد 502 مضلل بدل إيميل شغال.
    """
    joined = ".".join(full_name.lower().split())
    cleaned = re.sub(r"[^a-z0-9.]", "", joined)
    return re.sub(r"\.{2,}", ".", cleaned).strip(".")


def generate_employee_email(full_name: str) -> str:
    """الإيميل الأساسي (من غير لاحقة التكرار) لاسم إنجليزي."""
    return f"{_email_local_from_full_name(full_name)}@{EMAIL_DOMAIN}"


def _taken_employee_emails(sb: Client) -> set[str]:
    return {(user.email or "").lower() for user in _iter_auth_users(sb) if user.email}


def _validated_full_name(full_name: str) -> str:
    stripped = full_name.strip()
    local = _email_local_from_full_name(stripped)
    # ASCII مطبوع بس (مفيش control chars) ولازم يطلع local-part غير فاضي —
    # وإلا الإيميل بيبقى "@reelestate.demo".
    if not stripped.isascii() or not stripped.isprintable() or not local:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_ENGLISH_NAME_MESSAGE)
    if len(local) > _EMAIL_LOCAL_MAX_LEN:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=_NAME_TOO_LONG_MESSAGE
        )
    return stripped


def _create_auth_user_or_none_if_taken(sb: Client, email: str, temp_password: str) -> User | None:
    """محاولة create واحدة. بترجّع None لو الإيميل بقى مستخدم في سباق (نكمّل
    باللاحقة اللي بعده)، وبترمي 502 لأي فشل حقيقي تاني."""
    try:
        response = sb.auth.admin.create_user(
            {"email": email, "password": temp_password, "email_confirm": True}
        )
    except AuthApiError as exc:
        if _find_auth_user_by_email(sb, email) is not None:
            return None
        logger.exception("إنشاء حساب الـAuth فشل للإيميل %s", email)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=_AUTH_FAILED_MESSAGE
        ) from exc

    user = response.user
    if user is None:  # pragma: no cover — create_user بيرجّع user أو بيطرّي exception
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=_AUTH_FAILED_MESSAGE)
    return user


def _create_auth_user_for_name(sb: Client, full_name: str) -> tuple[User, str, str]:
    """إنشاء حساب auth.users وإيميل فريد + باسورد مؤقت.

    بيبدأ بالإيميل الأساسي وأول تكرار بياخد لاحقة رقمية (`...2`, `...3`)، ومع
    كل AuthApiError بنعيد الفحص: لو الإيميل اتاخد في سباق نكمّل باللاحقة اللي بعده.
    """
    local = _email_local_from_full_name(full_name)
    taken = _taken_employee_emails(sb)

    for suffix in range(1, _MAX_EMAIL_SUFFIX_ATTEMPTS + 1):
        email = f"{local}{'' if suffix == 1 else suffix}@{EMAIL_DOMAIN}"
        if email.lower() in taken:
            continue

        temp_password = _generate_temp_password()
        user = _create_auth_user_or_none_if_taken(sb, email, temp_password)
        if user is not None:
            return user, email, temp_password

    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT, detail=_EMAIL_GENERATION_FAILED_MESSAGE
    )


def _generate_temp_password() -> str:
    # ~72 بت عشوائية بصيغة URL-safe — بيتخزن hash بس في auth.users.
    return secrets.token_urlsafe(12)


def _auth_user_deleted_or_raise(sb: Client, user_id: UUID) -> None:
    """compensating delete: لو الـprofile فشل بعد إنشاء الـAuth، الحساب بيتشال
    عشان مفيش user يتيمة مش مربوط بصف موظف (والـaudit مايتسجلش)."""
    try:
        sb.auth.admin.delete_user(str(user_id))
    except AuthApiError:
        logger.exception("فشل مسح حساب الـAuth اليتيم %s", user_id)


def _auth_user_by_id(sb: Client, user_id: UUID) -> User | None:
    """حساب auth.users بالـid — بنستخدمه للإيميل في ردود PATCH/reset-password."""
    try:
        return sb.auth.admin.get_user_by_id(str(user_id)).user
    except AuthApiError:
        logger.exception("فشل قراءة حساب الـAuth للموظف %s", user_id)
        return None


def _delete_auth_user_best_effort(sb: Client, user_id: UUID) -> None:
    """حذف حساب auth.users بعد مسح صف الـprofile (atomic في employee_store).

    صف الـprofile (مصدر الصلاحيات) اتمسح خلاص؛ فشل مسح الـauth هنا بيسيب حساب
    من غير profile (كل الـendpoints هترجّع 403) وماينفعش يفشّل الطلب الناجح —
    بنسجّله في اللوج بس.
    """
    try:
        sb.auth.admin.delete_user(str(user_id))
    except AuthApiError:
        logger.exception("مسح صف الـprofile نجح بس حذف حساب الـAuth فشل للموظف %s", user_id)


def _set_new_temp_password(sb: Client, user_id: UUID) -> str:
    """باسورد مؤقت جديد عبر admin API — الـhash بس بيتخزن، والقيمة بترجع مرة واحدة."""
    temp_password = _generate_temp_password()
    try:
        sb.auth.admin.update_user_by_id(str(user_id), {"password": temp_password})
    except AuthApiError as exc:
        logger.exception("تعيين الباسورد المؤقت فشل للموظف %s", user_id)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=_RESET_FAILED_MESSAGE
        ) from exc
    return temp_password


def _employee_summary(employee: employee_store.EmployeeRow, email: str | None) -> EmployeeSummary:
    return EmployeeSummary(
        id=employee.id,
        full_name=employee.full_name,
        role=employee.role,
        email=email,
        created_at=employee.created_at,
    )


def _search_needle(query: str | None) -> str | None:
    if query is None:
        return None
    trimmed = query.strip()
    return trimmed.casefold() or None


def _matches_search(full_name: str, email: str | None, needle: str) -> bool:
    return needle in full_name.casefold() or bool(email and needle in email.casefold())


@router.get("", response_model=list[EmployeeSummary])
def list_admin_employees(
    admin: Annotated[AuthenticatedUser, Depends(require_admin)],
    role: Annotated[EmployeeRole | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=120)] = None,
) -> list[EmployeeSummary]:
    """فلترة role في SQL (employee_store) وبحث حر في الاسم/الإيميل هنا —
    الإيميل مش موجود في الداتابيز فيتعمل merge الأول."""
    emails = _email_map(get_supabase())
    needle = _search_needle(q)
    return [
        _employee_summary(employee, emails.get(employee.id))
        for employee in employee_store.list_employees(role=role)
        if needle is None
        or _matches_search(employee.full_name, emails.get(employee.id), needle)
    ]


@router.post("", response_model=EmployeeCredentials, status_code=status.HTTP_201_CREATED)
def create_employee(
    admin: Annotated[AuthenticatedUser, Depends(require_admin)],
    payload: EmployeeCreate,
) -> EmployeeCredentials:
    full_name = _validated_full_name(payload.full_name)
    sb = get_supabase()
    user, email, temp_password = _create_auth_user_for_name(sb, full_name)

    try:
        # صف الـprofile وسطر الـaudit في transaction واحدة: مش ممكن يبقى فيه
        # موظف موجود من غير سطر سجل (كان قبل كده بياخد 500 والموظف بيفضل موجود).
        employee_store.create_employee_profile(
            user.id, full_name=full_name, role=payload.role, actor_id=admin.user_id
        )
    except Exception as exc:  # noqa: BLE001 — أي فشل ربط = رجوع كامل (مسح حساب الـAuth)
        logger.exception("ربط الـprofile فشل للموظف الجديد %s", user.id)
        _auth_user_deleted_or_raise(sb, user.id)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=_PROFILE_FAILED_MESSAGE
        ) from exc

    # الـpassword المؤقت بيترجع هنا مرة واحدة — مش بيتسجل في اللوج ولا في أي جدول.
    return EmployeeCredentials(
        id=user.id,
        email=email,
        full_name=full_name,
        role=payload.role,
        temp_password=temp_password,
    )


@router.patch("/{employee_id}", response_model=EmployeeSummary)
def update_employee_endpoint(
    admin: Annotated[AuthenticatedUser, Depends(require_admin)],
    employee_id: UUID,
    payload: EmployeeUpdate,
) -> EmployeeSummary:
    """تعديل الاسم و/أو الـrole + audit (edit_employee) في transaction واحدة."""
    try:
        updated = employee_store.update_employee(
            employee_id,
            full_name=payload.full_name,
            role=payload.role,
            actor_id=admin.user_id,
        )
    except employee_store.EmployeeNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND_MESSAGE) from exc
    except employee_store.LastAdminError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_LAST_ADMIN_MESSAGE) from exc

    user = _auth_user_by_id(get_supabase(), employee_id)
    return _employee_summary(updated, user.email if user is not None else None)


@router.post("/{employee_id}/reset-password", response_model=EmployeeCredentials)
def reset_employee_password(
    admin: Annotated[AuthenticatedUser, Depends(require_admin)],
    employee_id: UUID,
) -> EmployeeCredentials:
    """باسورد مؤقت جديد عبر admin API — بيتعرض مرة واحدة، مش بيتخزن/مسجل."""
    employee = employee_store.find_employee(employee_id)
    if employee is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND_MESSAGE)

    sb = get_supabase()
    user = _auth_user_by_id(sb, employee_id)
    if user is None or not user.email:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=_RESET_FAILED_MESSAGE)

    temp_password = _set_new_temp_password(sb, employee_id)
    audit_store.record_audit(admin.user_id, "reset_password", "employee", employee_id)
    return EmployeeCredentials(
        id=employee.id,
        email=user.email,
        full_name=employee.full_name,
        role=employee.role,
        temp_password=temp_password,
    )


@router.delete("/{employee_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_employee_endpoint(
    admin: Annotated[AuthenticatedUser, Depends(require_admin)],
    employee_id: UUID,
) -> None:
    """حذف نهائي: guard آخر Admin + audit + مسح الـprofile atomic في الـstore،
    وبعدها مسح حساب الـAuth (best-effort — الـprofile هو مصدر الصلاحيات)."""
    try:
        employee_store.delete_employee(employee_id, actor_id=admin.user_id)
    except employee_store.EmployeeNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND_MESSAGE) from exc
    except employee_store.LastAdminError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_LAST_ADMIN_MESSAGE) from exc

    _delete_auth_user_best_effort(get_supabase(), employee_id)


@router.get("/{employee_id}/audit", response_model=list[audit_store.AuditEntry])
def get_employee_audit(
    admin: Annotated[AuthenticatedUser, Depends(require_admin)],
    employee_id: UUID,
) -> list[audit_store.AuditEntry]:
    """سجل العمليات على الموظف (PRD 10.6-و) — مين عمل إيه وإمتى.

    زي سجل المستند: شغال حتى بعد حذف الموظف (الـaudit بيتكتب قبل الحذف
    وtarget_id من غير FK). موظف مش موجود + مفيش سجل = 404، موظف متمسح +
    سجل موجود = 200.
    """
    entries = audit_store.list_target_audit("employee", employee_id)
    if employee_store.find_employee(employee_id) is None and not entries:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND_MESSAGE)
    return entries

