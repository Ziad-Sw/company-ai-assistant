"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/Button";
import { Dropdown } from "@/components/ui/Dropdown";
import { Input } from "@/components/ui/Input";
import { Modal } from "@/components/ui/Modal";

import {
  EMPLOYEE_ROLES,
  isEnglishName,
  type EmployeeCreate,
  type EmployeeRole,
} from "../types";

/**
 * مودال إضافة موظف (PRD 10.6-ب): الاسم الإنجليزي + الـrole بس. الإيميل
 * (`local@reelestate.demo`) بيتولّد في الـbackend من الاسم — مع لاحقة رقمية
 * لو الاسم اتكرر. تحقق مبكر: الاسم ASCII إنجليزي عشان السيرفر ميرفضهوش (400).
 */
export function AddEmployeeModal({
  saving,
  onClose,
  onSubmit,
}: {
  saving: boolean;
  onClose: () => void;
  onSubmit: (payload: EmployeeCreate) => Promise<void>;
}) {
  const t = useTranslations("adminEmployees");
  const [fullName, setFullName] = useState("");
  const [role, setRole] = useState<EmployeeRole | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);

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
    if (!role) {
      setValidationError(t("addModal.errorRole"));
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
    <Modal open onClose={onClose} title={t("addModal.title")}>
      <form
        className="flex flex-col gap-4"
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <div className="flex flex-col gap-1.5">
          <label htmlFor="employee-name" className="text-sm font-medium text-foreground">
            {t("addModal.nameLabel")}
          </label>
          <Input
            id="employee-name"
            value={fullName}
            onChange={(event) => setFullName(event.target.value)}
            placeholder={t("addModal.namePlaceholder")}
            maxLength={120}
            autoFocus
          />
          <p className="text-xs text-muted">{t("addModal.nameHint")}</p>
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

        {validationError ? (
          <p role="alert" className="text-sm text-error">{validationError}</p>
        ) : null}

        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose} disabled={saving}>
            {t("addModal.cancel")}
          </Button>
          <Button type="submit" loading={saving}>{t("addModal.submit")}</Button>
        </div>
      </form>
    </Modal>
  );
}
