"use client";

import { useCallback, useState } from "react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/Button";
import { Modal } from "@/components/ui/Modal";

import type { ConversationSummary } from "../api/conversations";

export function DeleteConversationModal({
  conversation,
  onClose,
  onConfirm,
}: {
  conversation: ConversationSummary;
  onClose: () => void;
  onConfirm: (conversationId: string) => Promise<void>;
}) {
  const t = useTranslations("chat.sidebar.deleteModal");
  const tSidebar = useTranslations("chat.sidebar");
  const [deleting, setDeleting] = useState(false);
  const [failed, setFailed] = useState(false);
  const title = conversation.title ?? tSidebar("untitled");

  const requestClose = useCallback(() => {
    if (!deleting) onClose();
  }, [deleting, onClose]);

  async function confirm() {
    if (deleting) return;
    setDeleting(true);
    setFailed(false);
    try {
      await onConfirm(conversation.id);
    } catch {
      setDeleting(false);
      setFailed(true);
    }
  }

  return (
    <Modal open onClose={requestClose} title={t("title")}>
      <div className="flex flex-col gap-4">
        <p className="text-sm text-foreground">{t("body", { title })}</p>
        <p className="rounded-[var(--radius-md)] border border-warning bg-warning-subtle px-3 py-2 text-sm text-foreground">
          {t("warning")}
        </p>
        {failed ? (
          <p
            role="alert"
            className="rounded-[var(--radius-md)] border border-error bg-error-subtle px-3 py-2 text-sm text-error"
          >
            {t("failed")}
          </p>
        ) : null}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={requestClose} disabled={deleting}>
            {t("cancel")}
          </Button>
          <Button variant="danger" loading={deleting} onClick={() => void confirm()}>
            {t("confirm")}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
