"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/Button";
import { Modal } from "@/components/ui/Modal";

import type { EmployeeSummary } from "../types";

/**
 * تأكيد حذف الموظف (PRD 10.6-هـ) — الحذف نهائي ومفيش Undo، فالتأكيد إلزامي
 * والأثر مكتوب صريح: الحساب + محادثاته بيتمسحوا، والمستندات اللي رفعها
 * بتفضل موجودة من غير اسمه، وسجل العمليات بيفضل محفوظ.
 *
 * رفض الـbackend (409 «لازم يفضل Admin واحد على الأقل في النظام.») بيتعرض
 * جوه المودال من غير ما يقفل — الموظف لسه موجود والـadmin يشوف السبب.
 */
export function DeleteEmployeeConfirm({
  employee,
  deleting,
  onClose,
  onConfirm,
}: {
  employee: EmployeeSummary;
  deleting: boolean;
  onClose: () => void;
  onConfirm: (employeeId: string) => Promise<void>;
}) {
  const t = useTranslations("adminEmployees.deleteModal");
  const [error, setError] = useState<string | null>(null);

  async function confirm() {
    setError(null);
    try {
      await onConfirm(employee.id);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    }
  }

  return (
    <Modal open onClose={onClose} title={t("title")}>
      <div className="flex flex-col gap-4">
        <p className="text-sm text-foreground">{t("body", { name: employee.full_name })}</p>

        <ul className="flex list-disc flex-col gap-1 rounded-[var(--radius-md)] border border-warning bg-warning-subtle px-5 py-3 text-sm text-foreground">
          <li>{t("consequenceAccount")}</li>
          <li>{t("consequenceDocuments")}</li>
          <li>{t("consequenceAudit")}</li>
        </ul>

        {error ? (
          <p
            role="alert"
            className="rounded-[var(--radius-md)] border border-error bg-error-subtle px-3 py-2 text-sm text-error"
          >
            {error}
          </p>
        ) : null}

        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose} disabled={deleting}>
            {t("cancel")}
          </Button>
          <Button variant="danger" loading={deleting} onClick={() => void confirm()}>
            {t("confirm")}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
