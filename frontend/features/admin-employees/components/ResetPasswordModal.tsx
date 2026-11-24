"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/Button";
import { Modal } from "@/components/ui/Modal";

import type { EmployeeSummary } from "../types";

/**
 * تأكيد إعادة تعيين الباسورد (PRD 10.6-د) — خطوة تأكيد بس: النجاح بيقفل
 * المودال ده ويفتح CredentialsModal بالباسورد المؤقت الجديد (بيظهر مرة واحدة).
 * الإيميل مش بيتغيّر، والباسورد القديم بيبقى لاغي فوراً.
 */
export function ResetPasswordModal({
  employee,
  resetting,
  onClose,
  onConfirm,
}: {
  employee: EmployeeSummary;
  resetting: boolean;
  onClose: () => void;
  onConfirm: (employeeId: string) => Promise<void>;
}) {
  const t = useTranslations("adminEmployees.resetPasswordModal");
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
        <p className="text-sm text-muted">{t("detail")}</p>

        <p className="rounded-[var(--radius-md)] border border-warning bg-warning-subtle px-3 py-2 text-sm text-foreground">
          {t("warning")}
        </p>

        {error ? (
          <p
            role="alert"
            className="rounded-[var(--radius-md)] border border-error bg-error-subtle px-3 py-2 text-sm text-error"
          >
            {error}
          </p>
        ) : null}

        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose} disabled={resetting}>
            {t("cancel")}
          </Button>
          <Button loading={resetting} onClick={() => void confirm()}>
            {t("confirm")}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
