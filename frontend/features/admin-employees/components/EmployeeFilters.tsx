"use client";

import { useTranslations } from "next-intl";

import { Dropdown } from "@/components/ui/Dropdown";
import { Input } from "@/components/ui/Input";

import { EMPLOYEE_ROLES, type EmployeeRole } from "../types";
import type { EmployeesController } from "../hooks/useEmployees";

/** قيمة sentinel للـ"كل الأدوار" — Dropdown بيشتغل بقيم نصية بس (نمط CategoryPicker). */
const ALL_ROLES = "__all__";

/**
 * صف الفلاتر (PRD 10.6-أ: فلترة بالدور والبحث بالاسم/الإيميل) — البحث بيتأجل
 * بـdebounce جوه الـhook، والـrole بيرفرش فوراً.
 */
export function EmployeeFilters({ controller }: { controller: EmployeesController }) {
  const t = useTranslations("adminEmployees");

  const roleOptions = [
    { value: ALL_ROLES, label: t("roles.all") },
    ...EMPLOYEE_ROLES.map((role) => ({ value: role, label: t(`roles.${role}`) })),
  ];

  return (
    <div className="grid gap-2 sm:grid-cols-[minmax(0,220px)_1fr]">
      <Dropdown
        options={roleOptions}
        value={controller.role ?? ALL_ROLES}
        onChange={(value) =>
          controller.setRole(value === ALL_ROLES ? null : (value as EmployeeRole))
        }
        placeholder={t("roles.all")}
        emptyLabel={t("roles.all")}
        ariaLabel={t("filters.roleAriaLabel")}
        disabled={controller.isLoading}
      />
      <Input
        type="search"
        value={controller.searchInput}
        onChange={(event) => controller.setSearchInput(event.target.value)}
        placeholder={t("filters.searchPlaceholder")}
        aria-label={t("filters.searchAriaLabel")}
        disabled={controller.isLoading}
      />
    </div>
  );
}
