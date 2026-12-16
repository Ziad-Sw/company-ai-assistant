"use client";

import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";

import { Button } from "@/components/ui/Button";
import { ChatBubbleIcon } from "@/components/ui/icons";
import { ChatComposer } from "./ChatComposer";
import { useChatSession } from "./ChatSessionProvider";
import { MessageList } from "./MessageList";

export function ChatPanel() {
  const t = useTranslations("chat");
  const router = useRouter();
  const locale = useLocale();
  const { conversationId, chat, models } = useChatSession();

  if (chat.historyState === "loading") {
    return (
      <div className="flex h-full items-center justify-center px-4">
        <p className="text-sm text-muted" aria-live="polite">
          {t("loading")}
        </p>
      </div>
    );
  }

  if (chat.historyState === "notFound" || chat.historyState === "failed") {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 px-4 text-center">
        <p role="alert" className="text-sm text-error">
          {chat.historyState === "notFound" ? t("errors.conversationNotFound") : t("errors.conversationLoadFailed")}
        </p>
        <Button variant="secondary" onClick={() => router.push(`/${locale}/chat`)}>
          {t("errors.backToChat")}
        </Button>
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      {conversationId === null && chat.messages.length === 0 ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-2 px-4 text-center">
          <ChatBubbleIcon size="lg" className="text-muted" />
          <h1 className="text-lg font-semibold text-foreground">{t("newChatTitle")}</h1>
          <p className="max-w-md text-sm text-muted">{t("newChatBody")}</p>
        </div>
      ) : (
        <div className="min-h-0 flex-1">
          <MessageList messages={chat.messages} onApprovalDecision={chat.resolveApproval} />
        </div>
      )}
      <ChatComposer
        models={models.models}
        modelsLoadFailed={models.loadFailed}
        selectedModel={models.selectedModel}
        onSelectModel={models.setSelectedModel}
        isStreaming={chat.isStreaming}
        approvalPending={chat.approvalPending}
        onSend={chat.sendMessage}
        notice={chat.notice ?? (models.modelChanged ? "modelChanged" : null)}
      />
    </div>
  );
}
