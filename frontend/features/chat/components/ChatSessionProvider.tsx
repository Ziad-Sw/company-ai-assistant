"use client";

import { createContext, useContext, useEffect } from "react";
import { useRouter } from "next/navigation";
import { useLocale } from "next-intl";

import { useChat } from "../hooks/useChat";
import { useModels } from "../hooks/useModels";
import { conversationIdFromChatPath } from "../lib/chatRoute";
import { usePathname } from "@/i18n/navigation";
import { useChatStore } from "@/store/chatStore";

import type { ReactNode } from "react";

type ChatSessionValue = {
  conversationId: string | null;
  chat: ReturnType<typeof useChat>;
  models: ReturnType<typeof useModels>;
};

const ChatSessionContext = createContext<ChatSessionValue | null>(null);

export function useChatSession(): ChatSessionValue {
  const session = useContext(ChatSessionContext);
  if (!session) throw new Error("useChatSession must be used inside ChatSessionProvider.");
  return session;
}

/** Sidebar renders on admin pages too, outside the chat provider. */
export function useOptionalChatSession(): ChatSessionValue | null {
  return useContext(ChatSessionContext);
}

/**
 * Keeps one chat session alive across `/chat` and `/chat/{id}` so the URL can
 * change after the first reply without remounting the hook or refetching history.
 */
export function ChatSessionProvider({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const conversationId = conversationIdFromChatPath(pathname);
  const router = useRouter();
  const locale = useLocale();
  const setActiveConversation = useChatStore((state) => state.setActiveConversation);
  const models = useModels();
  const chat = useChat({
    conversationId,
    model: models.selectedModel,
    reloadModels: models.reload,
    onConversationCreated: (createdId) => {
      setActiveConversation(createdId);
      router.replace(`/${locale}/chat/${createdId}`);
    },
  });

  useEffect(() => {
    setActiveConversation(conversationId);
  }, [conversationId, setActiveConversation]);

  useEffect(
    () => () => {
      setActiveConversation(null);
    },
    [setActiveConversation]
  );

  return (
    <ChatSessionContext.Provider value={{ conversationId, chat, models }}>
      {children}
    </ChatSessionContext.Provider>
  );
}
