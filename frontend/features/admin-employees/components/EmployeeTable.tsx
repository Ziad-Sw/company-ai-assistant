"use client";

import { useLocale, useTranslations } from "next-intl";

import { KeyIcon, ListIcon, PencilIcon, TrashIcon } from "@/components/ui/icons";
import { RowAction } from "@/components/ui/RowAction";
import { formatDateTime } from "@/lib/utils";

import type { EmployeeSummary } from "../types";

/**
 * جدول الموظفين (PRD 10.6-أ) — الاسم + الدور + الإيميل + تاريخ الإضافة،
 * وعمود أكشنز بأيقونات sm مع aria-labels (نفس نمط جدول المستندات: الـDropdown
 * المشترك قايمة اختيار مش menu أوامر). الحذف بلون الخطأ في الـhover بس.
 */
export function EmployeeTable({
  employees,
  onEdit,
  onResetPassword,
  onAudit,
  onDelete,
}: {
  employees: EmployeeSummary[];
  onEdit: (employee: EmployeeSummary) => void;
  onResetPassword: (employee: EmployeeSummary) => void;
  onAudit: (employee: EmployeeSummary) => void;
  onDelete: (employee: EmployeeSummary) => void;
}) {
  const t = useTranslations("adminEmployees");
  const locale = useLocale();

  return (
    <div className="overflow-x-auto rounded-[var(--radius-lg)] border border-border bg-surface">
      <table className="w-full min-w-[860px] text-start text-sm">
        <thead>
          <tr className="border-b border-border text-xs text-muted">
            <th scope="col" className="px-4 py-3 text-start font-medium">{t("table.name")}</th>
            <th scope="col" className="px-4 py-3 text-start font-medium">{t("table.role")}</th>
            <th scope="col" className="px-4 py-3 text-start font-medium">{t("table.email")}</th>
            <th scope="col" className="px-4 py-3 text-start font-medium">{t("table.createdAt")}</th>
            <th scope="col" className="px-4 py-3 text-start font-medium">{t("table.actions")}</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {employees.map((employee) => (
            <tr key={employee.id} className="text-foreground">
              <td className="max-w-[240px] px-4 py-3 font-medium">
                <p className="truncate">{employee.full_name}</p>
              </td>
              <td className="px-4 py-3">{t(`roles.${employee.role}`)}</td>
              <td className="max-w-[260px] px-4 py-3">
                <p className="truncate" dir="ltr">{employee.email ?? "—"}</p>
              </td>
              <td className="px-4 py-3 text-xs text-muted">
                {formatDateTime(employee.created_at, locale)}
              </td>
              <td className="px-4 py-3">
                <div className="flex items-center gap-1">
                  <RowAction label={t("actions.edit")} onClick={() => onEdit(employee)}>
                    <PencilIcon />
                  </RowAction>
                  <RowAction
                    label={t("actions.resetPassword")}
                    onClick={() => onResetPassword(employee)}
                  >
                    <KeyIcon />
                  </RowAction>
                  <RowAction label={t("actions.audit")} onClick={() => onAudit(employee)}>
                    <ListIcon />
                  </RowAction>
                  <RowAction label={t("actions.delete")} danger onClick={() => onDelete(employee)}>
                    <TrashIcon />
                  </RowAction>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
