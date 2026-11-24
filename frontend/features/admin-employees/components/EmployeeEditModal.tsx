"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/Button";
import { Dropdown } from "@/components/ui/Dropdown";
import { Input } from "@/components/ui/Input";
import { Modal } from "@/components/ui/Modal";
import { useAuthStore } from "@/store/authStore";

import {
  EMPLOYEE_ROLES,
  isEnglishName,
  type EmployeeRole,
  type EmployeeSummary,
} from "../types";

/**
 * مودال تعديل موظف (PRD 10.6-ج): الاسم والـrole بس — الإيميل بيتولّد مرة واحدة
 * عند الإنشاء ومش بيتغيّر مع تعديل الاسم، فبيتعرض للقراءة بس هنا.
 */
export function EmployeeEditModal({
  employee,
  saving,
  onClose,
  onSubmit,
}: {
  employee: EmployeeSummary;
  saving: boolean;
  onClose: () => void;
  onSubmit: (payload: { full_name: string; role: EmployeeRole }) => Promise<void>;
}) {
  const t = useTranslations("adminEmployees");
  const currentUserId = useAuthStore((state) => state.session?.userId ?? null);
  const [fullName, setFullName] = useState(employee.full_name);
  const [role, setRole] = useState<EmployeeRole>(employee.role);
  const [validationError, setValidationError] = useState<string | null>(null);

  // تحذير قبل ما الأدمن يشيل صلاحية الأدمن من نفسه: التعديل مسموح (لو فيه
  // admin تاني) لكنه بيسري فوراً على الجلسة المفتوحة — الـrole بيتقرا من
  // profiles في كل request، فالواجهة هتبقى stale لحد أول نداء إداري.
  const losesOwnAdminAccess =
    employee.id === currentUserId && employee.role === "admin" && role !== "admin";

  const roleOptions = EMPLOYEE_ROLES.map((value) => ({
    value,
    label: t(`roles.${value}`),
    description: t(`roleDescriptions.${value}`),
  }));

  async function submit() {
    const trimmedName = fullName.trim();
    if (!trimmedName) {
      setValidationError(t("addModal.errorName"));
      return;
    }
    if (!isEnglishName(trimmedName)) {
      setValidationError(t("addModal.errorEnglishName"));
      return;
    }
    setValidationError(null);
    try {
      await onSubmit({ full_name: trimmedName, role });
    } catch {
      // خطأ الـbackend بيتعرض في الـbanner — المودال بيفضل مفتوح للتصحيح
    }
  }

  return (
    <Modal open onClose={onClose} title={t("editModal.title")}>
      <form
        className="flex flex-col gap-4"
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <div className="flex flex-col gap-1.5">
          <label htmlFor="edit-employee-name" className="text-sm font-medium text-foreground">
            {t("addModal.nameLabel")}
          </label>
          <Input
            id="edit-employee-name"
            value={fullName}
            onChange={(event) => setFullName(event.target.value)}
            placeholder={t("addModal.namePlaceholder")}
            maxLength={120}
            autoFocus
          />
          <p className="text-xs text-muted">{t("addModal.nameHint")}</p>
        </div>

        <div className="flex flex-col gap-1 text-sm">
          <span className="font-medium text-foreground">{t("table.email")}</span>
          <span dir="ltr" className="truncate text-muted">{employee.email ?? "—"}</span>
          <p className="text-xs text-muted">{t("editModal.emailNote")}</p>
        </div>

        <div className="flex flex-col gap-1.5">
          <span className="text-sm font-medium text-foreground">{t("addModal.roleLabel")}</span>
          <Dropdown
            options={roleOptions}
            value={role}
            onChange={(value) => setRole(value as EmployeeRole)}
            placeholder={t("addModal.rolePlaceholder")}
            emptyLabel={t("addModal.rolePlaceholder")}
            ariaLabel={t("addModal.roleAriaLabel")}
            disabled={saving}
          />
        </div>

        {losesOwnAdminAccess ? (
          <p
            role="status"
            className="rounded-[var(--radius-md)] border border-warning bg-warning-subtle px-3 py-2 text-sm text-foreground"
          >
            {t("editModal.selfDemotionWarning")}
          </p>
        ) : null}

        {validationError ? (
          <p role="alert" className="text-sm text-error">{validationError}</p>
        ) : null}

        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose} disabled={saving}>
            {t("addModal.cancel")}
          </Button>
          <Button type="submit" loading={saving}>{t("editModal.submit")}</Button>
        </div>
      </form>
    </Modal>
  );
}
