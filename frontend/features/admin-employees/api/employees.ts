import { apiFetch, apiJson, errorMessageFrom } from "@/lib/api/client";

import type {
  EmployeeAuditEntry,
  EmployeeCreate,
  EmployeeCredentials,
  EmployeeRole,
  EmployeeSummary,
  EmployeeUpdate,
} from "../types";

/** نداءات endpoints إدارة الموظفين — backend/app/api/admin_employees.py (6 endpoints). */

/** GET — فلترة role (null = الكل) وبحث حر في الاسم/الإيميل. */
export function listEmployees(
  role: EmployeeRole | null,
  search: string
): Promise<EmployeeSummary[]> {
  const params = new URLSearchParams();
  if (role) params.set("role", role);
  if (search) params.set("q", search);
  const query = params.toString();
  return apiJson<EmployeeSummary[]>(`/admin/employees${query ? `?${query}` : ""}`);
}

export function createEmployee(payload: EmployeeCreate): Promise<EmployeeCredentials> {
  return apiJson<EmployeeCredentials>("/admin/employees", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** PATCH — الاسم و/أو الـrole. الإيميل مش بيتغيّر (بيتولّد مرة واحدة عند الإنشاء). */
export function updateEmployee(
  employeeId: string,
  payload: EmployeeUpdate
): Promise<EmployeeSummary> {
  return apiJson<EmployeeSummary>(`/admin/employees/${employeeId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

/** POST — باسورد مؤقت جديد بيرجع مرة واحدة في الـresponse. */
export function resetEmployeePassword(employeeId: string): Promise<EmployeeCredentials> {
  return apiJson<EmployeeCredentials>(`/admin/employees/${employeeId}/reset-password`, {
    method: "POST",
  });
}

/** GET — سجل العمليات على الموظف (لسه شغال بعد حذفه). */
export function listEmployeeAudit(employeeId: string): Promise<EmployeeAuditEntry[]> {
  return apiJson<EmployeeAuditEntry[]>(`/admin/employees/${employeeId}/audit`);
}

/**
 * DELETE — حذف نهائي، والـ204 من غير body فمش بنستخدم apiJson.
 * 404 بيتعامل كانتهاء (موظف اتمسح من تاب تاني) مش كخطأ.
 */
export async function deleteEmployee(employeeId: string): Promise<void> {
  const response = await apiFetch(`/admin/employees/${employeeId}`, { method: "DELETE" });
  if (!response.ok && response.status !== 404) {
    throw new Error(await errorMessageFrom(response));
  }
}
