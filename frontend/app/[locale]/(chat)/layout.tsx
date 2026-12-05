import { AppShell } from "@/components/shared/AppShell";
import { RequireAuth } from "@/features/auth/components/RequireAuth";

/**
 * هيكل صفحات الـchat — نفس الهيكل المشترك مع الـadmin (AppShell)،
 * ومحمي بـRequireAuth زي الـadmin بالظبط: من غير الجلسة بنرجّع للدخول.
 */
export default function ChatLayout({ children }: { children: React.ReactNode }) {
  return (
    <RequireAuth>
      <AppShell>{children}</AppShell>
    </RequireAuth>
  );
}
