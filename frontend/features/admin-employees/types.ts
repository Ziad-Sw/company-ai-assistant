/** أنواع الموظفين — مطابقة لـbackend/app/api/admin_employees.py (EmployeeSummary/EmployeeCredentials). */

export type EmployeeRole = "sales" | "hr" | "admin";

export const EMPLOYEE_ROLES: EmployeeRole[] = ["sales", "hr", "admin"];

export type EmployeeSummary = {
  id: string;
  full_name: string;
  role: EmployeeRole;
  email: string | null;
  created_at: string;
};

/** الكريدنشيالز المؤقتة — بتظهر مرة واحدة في الـresponse (وفي المودال). */
export type EmployeeCredentials = {
  id: string;
  email: string;
  full_name: string;
  role: EmployeeRole;
  temp_password: string;
};

/** جسم POST /admin/employees — الإيميل بيتولّد في الـbackend من الاسم الإنجليزي. */
export type EmployeeCreate = {
  full_name: string;
  role: EmployeeRole;
};

/** جسم PATCH /admin/employees/{id} — حقل واحد على الأقل (الاسم و/أو الـrole). */
export type EmployeeUpdate = {
  full_name?: string;
  role?: EmployeeRole;
};

/** سجل العمليات على الموظف — مطابق لـbackend/app/db/audit_store.py (AuditEntry). */
export type EmployeeAuditEntry = {
  id: string;
  actor_id: string | null;
  actor_name: string | null;
  action: "add_employee" | "edit_employee" | "reset_password" | "delete_employee";
  target_type: "employee";
  target_id: string;
  created_at: string;
};

/**
 * الاسم لازم ASCII إنجليزي — الـbackend بيرفض غيره (400) قبل توليد الإيميل.
 * وحرف/رقم واحد على الأقل لازم: اسم زي "..." بيعدي الـASCII لكن مابيسيبش
 * local-part للإيميل، فالسيرفر بيرفضه برسالة "حروف إنجليزية" مضللة.
 */
export function isEnglishName(value: string): boolean {
  return /^[\x20-\x7E]+$/.test(value) && /[A-Za-z0-9]/.test(value);
}
