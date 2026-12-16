import { AppShell } from "@/components/shared/AppShell";
import { RequireAuth } from "@/features/auth/components/RequireAuth";
import { ChatSessionProvider } from "@/features/chat/components/ChatSessionProvider";

/**
 * هيكل صفحات الـchat — نفس الهيكل المشترك مع الـadmin (AppShell)،
 * ومحمي بـRequireAuth زي الـadmin بالظبط: من غير الجلسة بنرجّع للدخول.
 * الـChatSessionProvider بيفضل mounted بين `/chat` و`/chat/{id}`.
 */
export default function ChatLayout({ children }: { children: React.ReactNode }) {
  return (
    <RequireAuth>
      <AppShell>
        <ChatSessionProvider>{children}</ChatSessionProvider>
      </AppShell>
    </RequireAuth>
  );
}
