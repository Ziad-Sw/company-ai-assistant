"""
اختبار يدوي لـendpoints إدارة الموظفين (Phase 3) على Supabase الحقيقي.

طريقة التشغيل (من فولدر backend/، والـvenv مفعّلة):
    python -m scripts.test_admin_employees

محتاج قبل التشغيل (السكريبت بيتأكد منهم الأول ويقولك الناقص):
  - SUPABASE_URL وSUPABASE_ANON_KEY وDATABASE_URL في الـ.env
  - migration 004_employee_lifecycle.sql متنفذة (CHECK الجديد + FKs SET NULL)
  - حسابات الـdemo (admin وsales) قابلة لتسجيل الدخول (docs/demo-accounts.md)

بيستهلك: صفر — مفيش Gemini ولا OpenRouter. الموظفون الاختباريون بيتعملوا بنفس
الـpattern بتاع سكريبت seed (email_confirm=True)، وإيميلاتهم بتتولّد تلقائياً من
أسمائهم الإنجليزية (مع لاحقة رقمية عند التكرار)، وبيمسحوا في الآخر من auth.users
(صف الـprofiles بيمسح cascade). الـexit code: 0 لو كله نجح، 1 لو أي حالة فشلت،
2 لو المتطلبات مش جاهزة.
"""

import os
import sys
import uuid

import httpx
from dotenv import load_dotenv
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import get_session_factory
from scripts.demo_auth import login_all

load_dotenv()

# ملحوظة: demo_auth.EMAIL_DOMAIN بييجي بالـ@ جواه — هنا بنعرّف الدومين من غيره.
EMAIL_DOMAIN = "reelestate.demo"

failures: list[str] = []


def _report(name: str, ok: bool, detail: str = "") -> None:
    print(f"{'✅' if ok else '❌'} {name}" + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        failures.append(name)


def _audit_actions(target_id: uuid.UUID) -> list[str]:
    with get_session_factory().begin() as session:
        rows = session.execute(
            text(
                """
                SELECT action FROM public.audit_logs
                WHERE target_type = 'employee' AND target_id = :target_id
                ORDER BY created_at ASC
                """
            ),
            {"target_id": target_id},
        ).scalars()
        return list(rows)


def missing_preconditions() -> list[str]:
    problems: list[str] = []
    try:
        get_settings()
    except ValidationError:
        problems.append("مفاتيح الـ.env ناقصة في backend/.env")
    try:
        with get_session_factory().begin() as session:
            count = session.execute(text("SELECT count(*) FROM public.profiles")).scalar_one()
            action_check = session.execute(
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conname = 'audit_logs_action_check'"
                )
            ).scalar_one_or_none()
            actor_fk_action = session.execute(
                text(
                    "SELECT confdeltype FROM pg_constraint "
                    "WHERE conname = 'audit_logs_actor_id_fkey'"
                )
            ).scalar_one_or_none()
        if count < 3:
            problems.append("حسابات الـdemo مش مزروعة — شغّل python -m scripts.seed_demo_accounts الأول")
        if action_check is None or "delete_employee" not in action_check:
            problems.append("migration 004 مش متنفذة — شغّل backend/app/db/migrations/004_employee_lifecycle.sql")
        if actor_fk_action != "n":
            problems.append("migration 004 مش متنفذة — الـactor FK لسه مش ON DELETE SET NULL")
    except Exception as exc:  # noqa: BLE001 — نفس نمط سكريبت /chat في فحص المتطلبات
        problems.append(f"الداتابيز مش متاحة: {exc!r}")
    return problems


def main() -> int:
    problems = missing_preconditions()
    if problems:
        for problem in problems:
            print(f"⚠️  {problem}")
        return 2

    tokens = login_all(("admin", "sales"))
    from app.main import app  # بعد فحص المتطلبات — الـimport بتاعه fail-fast على الـkeys
    import app.api.admin_employees as admin_employees_api

    client = TestClient(app)
    admin_headers = {"Authorization": f"Bearer {tokens['admin']}"}
    sales_headers = {"Authorization": f"Bearer {tokens['sales']}"}

    leftover_user_ids: set[str] = set()
    created_user_id: str | None = None

    from app.db.supabase_client import get_supabase

    def _delete_leftover(user_id: str) -> None:
        try:
            get_supabase().auth.admin.delete_user(user_id)
        except Exception as exc:  # noqa: BLE001 — التنضيف بيعرض فشله من غير ما يكسر السكريبت
            _report(f"تنضيف الموظف الاختباري {user_id}", False, repr(exc))
            return
        leftover_user_ids.discard(user_id)
        _report(f"تنضيف الموظف الاختباري {user_id}", True)

    # ── المصادقة ────────────────────────────────────────────────────────────
    response = client.get("/admin/employees")
    _report("GET بدون token → 401", response.status_code == 401)
    response = client.get("/admin/employees", headers=sales_headers)
    _report("GET بصلاحيات sales → 403", response.status_code == 403)
    response = client.get("/admin/employees", headers=admin_headers)
    _report("GET قائمة الموظفين بالـadmin → 200", response.status_code == 200, response.text)
    admin_user_id: uuid.UUID | None = None
    if response.status_code == 200:
        rows = response.json()
        emails = {row["email"] for row in rows}
        _report(
            "حسابات الـdemo الثلاثة ظاهرة بإيميلاتها",
            emails == {"admin@reelestate.demo", "sales@reelestate.demo", "hr@reelestate.demo"},
            str(emails),
        )
        admin_user_id = next(
            (uuid.UUID(row["id"]) for row in rows if row["email"] == "admin@reelestate.demo"),
            None,
        )

    # ── فشل الإدخال (مش بيلمس auth ولا profiles) ────────────────────────────
    response = client.post(
        "/admin/employees",
        headers=admin_headers,
        json={"full_name": "Test Employee", "role": "manager"},
    )
    _report("role غير معروف → 422", response.status_code == 422)
    response = client.post(
        "/admin/employees",
        headers=admin_headers,
        json={"full_name": "أحمد علي", "role": "sales"},
    )
    _report("اسم غير إنجليزي → 400", response.status_code == 400, response.text)
    response = client.post(
        "/admin/employees",
        headers=admin_headers,
        json={"full_name": "!!!", "role": "sales"},
    )
    _report("اسم من غير أي حرف/رقم → 400", response.status_code == 400, response.text)
    response = client.get("/admin/employees", headers=admin_headers)
    _report(
        "المحاولات الفاشلة مكتبتش موظف",
        response.status_code == 200
        and all(row["full_name"] not in {"أحمد علي", "!!!"} for row in response.json()),
    )

    # ── توليد الإيميل: تحويل بحت + لاحقات التكرار ────────────────────────────
    _report(
        "generate_employee_email لاسم من كلمتين",
        admin_employees_api.generate_employee_email("Ahmed Ali")
        == f"ahmed.ali@{EMAIL_DOMAIN}",
    )
    _report(
        "generate_employee_email بيشيل الرموز والمسافات الزيادة",
        admin_employees_api.generate_employee_email(" Ahmed  Ali-Omar! ")
        == f"ahmed.aliomar@{EMAIL_DOMAIN}",
    )

    duplicate_name = f"Duplicate Name {uuid.uuid4().hex[:10]}"
    duplicate_base = admin_employees_api.generate_employee_email(duplicate_name)
    duplicate_local = duplicate_base.split("@")[0]
    duplicate_expected = [
        duplicate_base,
        f"{duplicate_local}2@{EMAIL_DOMAIN}",
        f"{duplicate_local}3@{EMAIL_DOMAIN}",
    ]
    duplicate_emails: list[str] = []
    duplicate_ids: list[str] = []
    for _ in range(3):
        duplicate_response = client.post(
            "/admin/employees",
            headers=admin_headers,
            json={"full_name": duplicate_name, "role": "sales"},
        )
        if duplicate_response.status_code == 201:
            duplicate = duplicate_response.json()
            duplicate_ids.append(duplicate["id"])
            leftover_user_ids.add(duplicate["id"])
            duplicate_emails.append(duplicate["email"])
    _report(
        "نفس الاسم 3 مرات → إيميل، 2، 3",
        duplicate_emails == duplicate_expected,
        str(duplicate_emails),
    )
    for duplicate_id in duplicate_ids:
        if client.delete(f"/admin/employees/{duplicate_id}", headers=admin_headers).status_code == 204:
            leftover_user_ids.discard(duplicate_id)

    # ── الإضافة السعيدة + الكريدنشيالز بتشتغل فعلاً ──────────────────────────
    name = f"Test Employee {uuid.uuid4().hex[:10]}"
    email = admin_employees_api.generate_employee_email(name)
    response = client.post(
        "/admin/employees",
        headers=admin_headers,
        json={"full_name": name, "role": "sales"},
    )
    _report("إضافة موظف → 201", response.status_code == 201, response.text)
    if response.status_code != 201:
        for leftover_id in list(leftover_user_ids):
            _delete_leftover(leftover_id)
        return 1

    credentials = response.json()
    created_user_id = credentials["id"]
    leftover_user_ids.add(created_user_id)
    created_uuid = uuid.UUID(created_user_id)
    _report(
        "الإيميل اتولّد تلقائياً من الاسم",
        credentials["email"] == email,
        f"{credentials['email']} != {email}",
    )
    _report(
        "الكريدنشيالز راجعة كاملة",
        bool(credentials.get("temp_password")) and credentials["email"] == email,
        str(credentials),
    )

    login_response = httpx.post(
        f"{os.environ['SUPABASE_URL'].rstrip('/')}/auth/v1/token?grant_type=password",
        headers={"apikey": os.environ["SUPABASE_ANON_KEY"], "Content-Type": "application/json"},
        json={"email": email, "password": credentials["temp_password"]},
    )
    _report("تسجيل دخول بالكريدنشيالز المؤقتة → 200", login_response.status_code == 200)

    # الموظف الجديد ظاهر في القائمة
    response = client.get("/admin/employees", headers=admin_headers)
    listed = any(row["email"] == email for row in response.json())
    _report("الموظف الجديد ظهر في القائمة", listed)

    # ── PATCH: الاسم والـrole + الـaudit ──────────────────────────────────────
    response = client.patch(
        f"/admin/employees/{created_user_id}",
        headers=admin_headers,
        json={"full_name": "موظف اختبار معدّل", "role": "hr"},
    )
    updated = response.json() if response.status_code == 200 else {}
    _report(
        "PATCH الاسم والـrole → 200 بالقيم الجديدة",
        response.status_code == 200
        and updated.get("full_name") == "موظف اختبار معدّل"
        and updated.get("role") == "hr"
        and updated.get("email") == email,
        response.text,
    )
    _report("PATCH كتب edit_employee في الـaudit", "edit_employee" in _audit_actions(created_uuid))
    response = client.patch(
        f"/admin/employees/{created_user_id}",
        headers=admin_headers,
        json={"name": "الاسم بالـalias"},
    )
    _report(
        "PATCH بيقبل alias الاسم name → 200",
        response.status_code == 200 and response.json().get("full_name") == "الاسم بالـalias",
        response.text,
    )
    response = client.patch(
        f"/admin/employees/{created_user_id}",
        headers=admin_headers,
        json={},
    )
    _report("PATCH من غير أي حقل → 422", response.status_code == 422)
    response = client.patch(
        f"/admin/employees/{uuid.uuid4()}",
        headers=admin_headers,
        json={"role": "sales"},
    )
    _report("PATCH لموظف مش موجود → 404", response.status_code == 404)

    # ── Reset password: باسورد جديد + الـaudit + بيشتغل فعلاً ────────────────
    response = client.post(
        f"/admin/employees/{created_user_id}/reset-password",
        headers=admin_headers,
    )
    reset = response.json() if response.status_code == 200 else {}
    new_password = reset.get("temp_password")
    _report(
        "reset-password → 200 بباسورد جديد",
        response.status_code == 200
        and bool(new_password)
        and new_password != credentials["temp_password"]
        and reset.get("email") == email,
        response.text,
    )
    _report("reset-password كتب reset_password في الـaudit", "reset_password" in _audit_actions(created_uuid))
    if new_password:
        login_response = httpx.post(
            f"{os.environ['SUPABASE_URL'].rstrip('/')}/auth/v1/token?grant_type=password",
            headers={"apikey": os.environ["SUPABASE_ANON_KEY"], "Content-Type": "application/json"},
            json={"email": email, "password": new_password},
        )
        _report("تسجيل دخول بالباسورد الجديد → 200", login_response.status_code == 200)
    response = client.post(
        f"/admin/employees/{uuid.uuid4()}/reset-password",
        headers=admin_headers,
    )
    _report("reset-password لموظف مش موجود → 404", response.status_code == 404)

    # ── DELETE: موظف غير آخر admin + الـaudit ────────────────────────────────
    response = client.delete(f"/admin/employees/{created_user_id}", headers=admin_headers)
    _report("DELETE موظف عادي → 204", response.status_code == 204, response.text)
    if response.status_code == 204:
        leftover_user_ids.discard(created_user_id)
    _report("DELETE كتب delete_employee في الـaudit", "delete_employee" in _audit_actions(created_uuid))
    response = client.get("/admin/employees", headers=admin_headers)
    _report("الموظف المحذوف اختفى من القائمة", all(row["email"] != email for row in response.json()))
    created_user_id = None  # اتمسح بـendpoint — مفيش حاجة تتنضف

    # ── DELETE: admin مش آخر واحد (فيه demo admin + الموظف الاختباري) ────────
    extra_admin_name = f"Admin Test {uuid.uuid4().hex[:10]}"
    response = client.post(
        "/admin/employees",
        headers=admin_headers,
        json={"full_name": extra_admin_name, "role": "admin"},
    )
    _report("إضافة admin اختباري → 201", response.status_code == 201, response.text)
    if response.status_code == 201:
        extra_admin_id = response.json()["id"]
        leftover_user_ids.add(extra_admin_id)
        delete_response = client.delete(
            f"/admin/employees/{extra_admin_id}", headers=admin_headers
        )
        _report(
            "DELETE admin مش آخر واحد → 204",
            delete_response.status_code == 204,
            delete_response.text,
        )
        _report(
            "DELETE الـadmin الاختباري كتب delete_employee",
            "delete_employee" in _audit_actions(uuid.UUID(extra_admin_id)),
        )
        if delete_response.status_code == 204:
            leftover_user_ids.discard(extra_admin_id)

    # ── الفلترة: role في SQL + بحث حر في الاسم/الإيميل ───────────────────────
    response = client.get("/admin/employees", headers=admin_headers, params={"role": "hr"})
    hr_rows = response.json() if response.status_code == 200 else []
    _report(
        "فلتر ?role=hr → صفوف hr بس",
        response.status_code == 200
        and bool(hr_rows)
        and all(row["role"] == "hr" for row in hr_rows)
        and any(row["email"] == "hr@reelestate.demo" for row in hr_rows),
        response.text,
    )
    response = client.get(
        "/admin/employees", headers=admin_headers, params={"q": "SALES@reel"}
    )
    _report(
        "بحث ?q= غير حساس للحالة على الإيميل",
        response.status_code == 200
        and [row["email"] for row in response.json()] == ["sales@reelestate.demo"],
        response.text,
    )
    response = client.get(
        "/admin/employees", headers=admin_headers, params={"role": "sales", "q": "admin"}
    )
    _report(
        "role + q مع بعض → نتيجة فاضية",
        response.status_code == 200 and response.json() == [],
        response.text,
    )
    response = client.get(
        "/admin/employees", headers=admin_headers, params={"role": "manager"}
    )
    _report("?role بقيمة غير معروفة → 422", response.status_code == 422)

    # ── Guard آخر Admin: ممنوع الحذف/تخفيض الـrole من غير أي نداء Supabase ───
    if admin_user_id is None:
        _report("معرفة id الـadmin الـdemo", False, "مش ظاهر في القائمة")
    else:
        original_get_supabase = admin_employees_api.get_supabase
        supabase_calls: list[str] = []

        def _forbidden_supabase_call():
            supabase_calls.append("called")
            raise AssertionError("get_supabase اتنادى في مسار guard آخر Admin")

        admin_employees_api.get_supabase = _forbidden_supabase_call
        try:
            delete_response = client.delete(
                f"/admin/employees/{admin_user_id}", headers=admin_headers
            )
            demote_response = client.patch(
                f"/admin/employees/{admin_user_id}",
                headers=admin_headers,
                json={"role": "sales"},
            )
        finally:
            admin_employees_api.get_supabase = original_get_supabase

        _report(
            "DELETE آخر admin → 409 برسالة واضحة",
            delete_response.status_code == 409 and "Admin" in delete_response.json().get("detail", ""),
            delete_response.text,
        )
        _report(
            "DELETE آخر admin مكاتبش audit",
            "delete_employee" not in _audit_actions(admin_user_id),
        )
        _report(
            "PATCH تخفيض آخر admin → 409",
            demote_response.status_code == 409,
            demote_response.text,
        )
        _report("مسار guard آخر Admin ملامسش Supabase", supabase_calls == [], str(supabase_calls))
        response = client.get("/admin/employees", headers=admin_headers)
        _report(
            "آخر admin لسه موجود ودوره admin",
            any(
                uuid.UUID(row["id"]) == admin_user_id and row["role"] == "admin"
                for row in response.json()
            ),
        )

    # ── التنضيف: مسح أي موظف اختباري لسه موجود (auth delete → cascade) ────────
    for leftover_id in list(leftover_user_ids):
        _delete_leftover(leftover_id)

    print()
    if failures:
        print(f"❌ فشل {len(failures)} اختبار: {', '.join(failures)}")
        return 1
    print("✅ كل اختبارات الموظفين نجحت.")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
