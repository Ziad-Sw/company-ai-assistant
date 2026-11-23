import { apiJson } from "@/lib/api/client";

import type {
  EmployeeCreate,
  EmployeeCredentials,
  EmployeeRole,
  EmployeeSummary,
  EmployeeUpdate,
} from "../types";

/** نداءات endpoints إدارة الموظفين — backend/app/api/admin_employees.py (GET/POST/PATCH). */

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
