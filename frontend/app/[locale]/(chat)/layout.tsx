import { AppShell } from "@/components/shared/AppShell";
import { RequireAuth } from "@/features/auth/components/RequireAuth";
import { ChatSessionProvider } from "@/features/chat/components/ChatSessionProvider";

/**
 * هيكل صفحات الـchat — نفس الهيكل المشترك مع الـadmin (AppShell)،
 * ومحمي بـRequireAuth زي الـadmin بالظبط: من غير الجلسة بنرجّع للدخول.
 * الـChatSessionProvider بيفضل mounted بين `/chat` و`/chat/{id}`، وبرضه
 * حوالين AppShell عشان ConversationList في الـsidebar تقدر تلغي stream
 * المحادثة المفتوحة قبل حذفها.
 */
export default function ChatLayout({ children }: { children: React.ReactNode }) {
  return (
    <RequireAuth>
      <ChatSessionProvider>
        <AppShell>{children}</AppShell>
      </ChatSessionProvider>
    </RequireAuth>
  );
}
