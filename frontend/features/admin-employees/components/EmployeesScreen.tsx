"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/Button";
import { PlusIcon } from "@/components/ui/icons";
import { supabase } from "@/features/auth/api/supabase";
import { useAuthStore } from "@/store/authStore";

import { AddEmployeeModal } from "./AddEmployeeModal";
import { AuditLogPanel } from "./AuditLogPanel";
import { CredentialsModal } from "./CredentialsModal";
import { DeleteEmployeeConfirm } from "./DeleteEmployeeConfirm";
import { EmployeeEditModal } from "./EmployeeEditModal";
import { EmployeeFilters } from "./EmployeeFilters";
import { EmployeeTable } from "./EmployeeTable";
import { ResetPasswordModal } from "./ResetPasswordModal";
import { useEmployees } from "../hooks/useEmployees";
import type { EmployeeCredentials, EmployeeSummary } from "../types";

/**
 * شاشة إدارة الموظفين كاملة (PRD 10.6): فلترة بالدور + بحث بالاسم/الإيميل +
 * إضافة بكريدنشيالز مؤقتة بتتعرض مرة واحدة + تعديل الاسم/الدور + إعادة تعيين
 * الباسورد + حذف نهائي بتأكيد + سجل عمليات لكل موظف.
 * الـtranslation namespace الوحيد: adminEmployees.
 */
export function EmployeesScreen() {
  const t = useTranslations("adminEmployees");
  const controller = useEmployees();
  const currentUserId = useAuthStore((state) => state.session?.userId ?? null);
  const [showAddModal, setShowAddModal] = useState(false);
  const [credentials, setCredentials] = useState<EmployeeCredentials | null>(null);
  const [editing, setEditing] = useState<EmployeeSummary | null>(null);
  const [deleting, setDeleting] = useState<EmployeeSummary | null>(null);
  const [resetting, setResetting] = useState<EmployeeSummary | null>(null);
  const [auditTarget, setAuditTarget] = useState<EmployeeSummary | null>(null);

  const hasFilters = Boolean(controller.role || controller.searchInput);

  return (
    <div className="mx-auto flex h-full w-full max-w-6xl flex-col gap-4 overflow-y-auto p-4 md:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold text-foreground">{t("title")}</h1>
          <p className="text-sm text-muted">{t("subtitle")}</p>
        </div>
        <Button onClick={() => setShowAddModal(true)}>
          <PlusIcon />
          {t("addButton")}
        </Button>
      </div>

      <EmployeeFilters controller={controller} />

      {controller.actionError ? (
        <div
          role="alert"
          className="flex items-center justify-between gap-3 rounded-[var(--radius-md)] border border-error bg-error-subtle px-3 py-2 text-sm text-error"
        >
          <span className="min-w-0 break-words">{controller.actionError}</span>
          <button
            type="button"
            onClick={controller.clearActionError}
            aria-label={t("dismissError")}
            className="shrink-0 rounded-[var(--radius-sm)] px-2 py-1 hover:bg-error/10 focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-error/40"
          >
            {t("dismiss")}
          </button>
        </div>
      ) : null}

      {controller.loadFailed ? (
        <div className="flex flex-col items-center gap-3 rounded-[var(--radius-lg)] border border-border bg-surface px-6 py-12 text-center">
          <p className="text-sm text-muted">{t("loadFailed")}</p>
          <Button variant="secondary" onClick={controller.reload}>{t("retry")}</Button>
        </div>
      ) : controller.employees.length === 0 && !controller.isLoading ? (
        <div className="flex flex-col items-center gap-2 rounded-[var(--radius-lg)] border border-border bg-surface px-6 py-12 text-center">
          {hasFilters ? (
            <p className="text-sm font-medium text-foreground">{t("emptyFiltered")}</p>
          ) : (
            <>
              <p className="text-sm font-medium text-foreground">{t("empty")}</p>
              <p className="text-sm text-muted">{t("emptyHint")}</p>
            </>
          )}
        </div>
      ) : controller.isLoading ? (
        <p className="text-sm text-muted">{t("loading")}</p>
      ) : (
        <EmployeeTable
          employees={controller.employees}
          onEdit={setEditing}
          onResetPassword={setResetting}
          onAudit={setAuditTarget}
          onDelete={setDeleting}
        />
      )}

      {showAddModal ? (
        <AddEmployeeModal
          saving={controller.isAdding}
          onClose={() => setShowAddModal(false)}
          onSubmit={async (payload) => {
            const created = await controller.add(payload);
            setShowAddModal(false);
            setCredentials(created);
          }}
        />
      ) : null}

      {editing ? (
        <EmployeeEditModal
          employee={editing}
          saving={controller.isSaving}
          onClose={() => setEditing(null)}
          onSubmit={async (payload) => {
            await controller.update(editing.id, payload);
            setEditing(null);
          }}
        />
      ) : null}

      {resetting ? (
        <ResetPasswordModal
          employee={resetting}
          resetting={controller.isResetting}
          onClose={() => setResetting(null)}
          onConfirm={async (employeeId) => {
            const regenerated = await controller.resetPassword(employeeId);
            setResetting(null);
            setCredentials(regenerated);
          }}
        />
      ) : null}

      {deleting ? (
        <DeleteEmployeeConfirm
          employee={deleting}
          deleting={controller.isDeleting}
          onClose={() => setDeleting(null)}
          onConfirm={async (employeeId) => {
            await controller.remove(employeeId);
            setDeleting(null);
            if (employeeId === currentUserId) {
              // الأدمن حذف نفسه: الـprofile راح فكل نداء بقى 403 — بنسجّل خروج
              // فوراً بدل ما يفضل على شاشة ميتة (الـguard بيوديه للـlogin).
              useAuthStore.getState().clear();
              void supabase.auth.signOut();
            }
          }}
        />
      ) : null}

      {auditTarget ? (
        <AuditLogPanel employee={auditTarget} onClose={() => setAuditTarget(null)} />
      ) : null}

      {credentials ? (
        <CredentialsModal credentials={credentials} onClose={() => setCredentials(null)} />
      ) : null}
    </div>
  );
}
