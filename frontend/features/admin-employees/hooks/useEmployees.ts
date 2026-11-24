"use client";

import { useCallback, useEffect, useState } from "react";

import {
  createEmployee,
  deleteEmployee,
  listEmployees,
  resetEmployeePassword,
  updateEmployee,
} from "../api/employees";
import type {
  EmployeeCreate,
  EmployeeCredentials,
  EmployeeRole,
  EmployeeSummary,
  EmployeeUpdate,
} from "../types";

const SEARCH_DEBOUNCE_MS = 400;

/**
 * حالة شاشة الموظفين: القايمة + فلتر الـrole + البحث + الإضافة/التعديل/الحذف/
 * إعادة الباسورد.
 * الـloading مشتق من employees === null (نمط useModels/useDocuments)، والجلب
 * الأولي والفلترة في effect بـpromise callback بس (مفيش setState متزامن).
 * البحث بيتأجل بـdebounce، والـrole بيرفرش فوراً.
 *
 * الأخطاء هنا نوعين: actionError (banner الشاشة) للإضافة/التعديل اللي المودال
 * بيفضل مفتوح فيها للتصحيح، ورمي الخطأ للكولر في الحذف/إعادة الباسورد عشان
 * مودال التأكيد يعرض السبب جوه (زي رفض حذف آخر Admin) من غير ما يقفل.
 */
export function useEmployees() {
  // null = جاري التحميل الأولي — مش نفس القايمة الفاضية بعد الفشل
  const [employees, setEmployees] = useState<EmployeeSummary[] | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [role, setRole] = useState<EmployeeRole | null>(null);
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [actionError, setActionError] = useState<string | null>(null);
  const [isAdding, setIsAdding] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);
  const [isResetting, setIsResetting] = useState(false);

  const fetchList = useCallback(
    () => listEmployees(role, search),
    [role, search]
  );

  // جلب القايمة حسب الفلتر — الـsetState كله جوه callbacks الـpromise.
  useEffect(() => {
    let cancelled = false;
    fetchList()
      .then((list) => {
        if (cancelled) return;
        setEmployees(list);
        setLoadFailed(false);
      })
      .catch(() => {
        if (cancelled) return;
        setEmployees([]);
        setLoadFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, [fetchList]);

  // الـdebounce بتاع البحث: بنكتب في searchInput فوراً، والـsearch الفعلي بيتحدث بعد سكون.
  useEffect(() => {
    const timer = setTimeout(() => setSearch(searchInput.trim()), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [searchInput]);

  /** إعادة جلب يدوية (زرار retry) — event handler فالـsetState المتزامن مسموح فيه. */
  const reload = useCallback(async () => {
    try {
      setEmployees(await fetchList());
      setLoadFailed(false);
    } catch {
      setLoadFailed(true);
    }
  }, [fetchList]);

  /** إعادة جلب بعد نجاح mutation — فشلها مش بيلغي النجاح ولا بيعرض شاشة خطأ. */
  const refreshSilently = useCallback(async () => {
    try {
      setEmployees(await fetchList());
      setLoadFailed(false);
    } catch {
      // القايمة هتتظبط مع أي reload
    }
  }, [fetchList]);

  /** إنشاء موظف — بيرجّع الكريدنشيالز للمودال، والخطأ بيتعرض في الـbanner.
   *  بعد النجاح بنجيب القايمة من السيرفر تاني (الـresponse مفيهوش created_at —
   *  ممنوع نصنع بيانات محلياً). */
  const add = useCallback(
    async (payload: EmployeeCreate): Promise<EmployeeCredentials> => {
      setActionError(null);
      setIsAdding(true);
      try {
        const credentials = await createEmployee(payload);
        await refreshSilently();
        return credentials;
      } catch (error) {
        setActionError(error instanceof Error ? error.message : String(error));
        throw error;
      } finally {
        setIsAdding(false);
      }
    },
    [refreshSilently]
  );

  /** تعديل موظف — نفس نمط الإضافة: خطأ في الـbanner وإعادة جلب بعد النجاح
   *  (الاسم/الدور ممكن يخرجوه بره الفلتر الحالي). */
  const update = useCallback(
    async (employeeId: string, payload: EmployeeUpdate): Promise<void> => {
      setActionError(null);
      setIsSaving(true);
      try {
        await updateEmployee(employeeId, payload);
        await refreshSilently();
      } catch (error) {
        setActionError(error instanceof Error ? error.message : String(error));
        throw error;
      } finally {
        setIsSaving(false);
      }
    },
    [refreshSilently]
  );

  /** حذف نهائي — الخطأ (زي رفض حذف آخر Admin) بيترمي للكولر يتعرض في مودال التأكيد. */
  const remove = useCallback(
    async (employeeId: string): Promise<void> => {
      setIsDeleting(true);
      try {
        await deleteEmployee(employeeId);
        await refreshSilently();
      } finally {
        setIsDeleting(false);
      }
    },
    [refreshSilently]
  );

  /** إعادة تعيين الباسورد — بيرجّع الكريدنشيالز الجديدة، والخطأ بيترمي للكولر. */
  const resetPassword = useCallback(
    async (employeeId: string): Promise<EmployeeCredentials> => {
      setIsResetting(true);
      try {
        return await resetEmployeePassword(employeeId);
      } finally {
        setIsResetting(false);
      }
    },
    []
  );

  return {
    employees: employees ?? [],
    isLoading: employees === null,
    loadFailed,
    reload: () => void reload(),
    role,
    setRole,
    searchInput,
    setSearchInput,
    actionError,
    clearActionError: () => setActionError(null),
    isAdding,
    isSaving,
    isDeleting,
    isResetting,
    add,
    update,
    remove,
    resetPassword,
  };
}

export type EmployeesController = ReturnType<typeof useEmployees>;
