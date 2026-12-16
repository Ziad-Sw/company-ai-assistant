"use client";

import { useCallback, useId, useState } from "react";
import { createPortal } from "react-dom";
import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";

import { useOptionalChatSession } from "@/features/chat/components/ChatSessionProvider";
import { useChatStore } from "@/store/chatStore";

import { useConversations } from "../hooks/useConversations";
import { deletionEffect, groupConversations } from "../lib/conversationList";
import { ConversationItem } from "./ConversationItem";
import { DeleteConversationModal } from "./DeleteConversationModal";
import { RenameConversationModal } from "./RenameConversationModal";

import type { ConversationSummary } from "../api/conversations";

export function ConversationList() {
  const t = useTranslations("chat.sidebar");
  const router = useRouter();
  const locale = useLocale();
  const controller = useConversations();
  const session = useOptionalChatSession();
  const startNewChat = useChatStore((state) => state.startNewChat);
  const pinnedHeadingId = useId();
  const [renameTarget, setRenameTarget] = useState<ConversationSummary | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ConversationSummary | null>(null);

  const closeRename = useCallback(() => setRenameTarget(null), []);
  const closeDelete = useCallback(() => setDeleteTarget(null), []);

  async function handleRename(conversationId: string, title: string) {
    await controller.rename(conversationId, title);
    setRenameTarget(null);
  }

  async function handleDelete(conversationId: string) {
    const isOpen = session?.chat.isConversationActive(conversationId) ?? false;
    const effect = deletionEffect(isOpen ? conversationId : null, conversationId);
    if (effect.resetSession) session?.chat.prepareForDeletion();
    await controller.remove(conversationId);
    setDeleteTarget(null);
    if (effect.goToNewChat) {
      startNewChat();
      router.push(`/${locale}/chat`);
    }
  }

  if (controller.conversations === null) {
    if (controller.loadFailed) {
      return (
        <p className="px-3 py-2 text-sm text-error" role="alert">
          {t("loadFailed")}
        </p>
      );
    }
    return (
      <p className="px-3 py-2 text-sm text-muted" aria-live="polite">
        {t("loadingConversations")}
      </p>
    );
  }
  if (controller.loadFailed) {
    return (
      <p className="px-3 py-2 text-sm text-error" role="alert">
        {t("loadFailed")}
      </p>
    );
  }
  if (controller.conversations.length === 0) {
    return <p className="px-3 py-2 text-sm text-muted">{t("empty")}</p>;
  }

  const { pinned, regular } = groupConversations(controller.conversations);

  function renderList(items: ConversationSummary[], ariaLabel: string) {
    return (
      <ul className="flex flex-col gap-1" aria-label={ariaLabel}>
        {items.map((conversation) => (
          <li key={conversation.id}>
            <ConversationItem
              conversation={conversation}
              pinBusy={controller.busyPinIds.has(conversation.id)}
              onRename={setRenameTarget}
              onTogglePin={(target) => void controller.togglePin(target.id)}
              onDelete={setDeleteTarget}
            />
          </li>
        ))}
      </ul>
    );
  }

  return (
    <div className="flex flex-col gap-2">
      {controller.pinError ? (
        <p
          role="alert"
          className="mx-1 rounded-[var(--radius-sm)] border border-error bg-error-subtle px-2 py-1.5 text-xs text-error"
        >
          {controller.pinError === "pinFailed" ? t("pinFailed") : t("unpinFailed")}
        </p>
      ) : null}

      {pinned.length > 0 ? (
        <section aria-labelledby={pinnedHeadingId} className="flex flex-col gap-1">
          <h3 id={pinnedHeadingId} className="px-2 text-xs font-medium text-muted">
            {t("pinnedGroup")}
          </h3>
          {renderList(pinned, t("pinnedListLabel"))}
        </section>
      ) : null}

      {regular.length > 0 ? renderList(regular, t("listLabel")) : null}

      {renameTarget
        ? createPortal(
            <RenameConversationModal
              conversation={renameTarget}
              onClose={closeRename}
              onRename={handleRename}
            />,
            document.body
          )
        : null}
      {deleteTarget
        ? createPortal(
            <DeleteConversationModal
              conversation={deleteTarget}
              onClose={closeDelete}
              onConfirm={handleDelete}
            />,
            document.body
          )
        : null}
    </div>
  );
}
