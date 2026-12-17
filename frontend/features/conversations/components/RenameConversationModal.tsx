"use client";

import { useCallback, useId, useRef, useState } from "react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { Modal } from "@/components/ui/Modal";
import { ApiError } from "@/lib/api/client";

import {
  CONVERSATION_TITLE_MAX_CHARS,
  classifyRenameError,
  validateConversationTitle,
} from "../lib/conversationList";

import type { ConversationSummary } from "../api/conversations";
import type { RenameError } from "../lib/conversationList";

export function RenameConversationModal({
  conversation,
  onClose,
  onRename,
}: {
  conversation: ConversationSummary;
  onClose: () => void;
  onRename: (conversationId: string, title: string) => Promise<void>;
}) {
  const t = useTranslations("chat.sidebar.renameModal");
  const inputId = useId();
  const hintId = useId();
  const errorId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [value, setValue] = useState(conversation.title ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<RenameError | null>(null);

  const requestClose = useCallback(() => {
    if (!saving) onClose();
  }, [saving, onClose]);

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving) return;
    const validation = validateConversationTitle(value);
    if (!validation.ok) {
      setError(validation.error);
      inputRef.current?.focus();
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await onRename(conversation.id, validation.title);
    } catch (cause) {
      setSaving(false);
      setError(classifyRenameError(cause instanceof ApiError ? cause.status : null));
      inputRef.current?.focus();
    }
  }

  return (
    <Modal open onClose={requestClose} title={t("title")} initialFocusRef={inputRef}>
      <form noValidate onSubmit={(event) => void submit(event)} className="flex flex-col gap-4">
        <div className="flex flex-col gap-1.5">
          <label htmlFor={inputId} className="text-sm font-medium text-foreground">
            {t("label")}
          </label>
          <Input
            ref={inputRef}
            id={inputId}
            value={value}
            onChange={(event) => {
              setValue(event.target.value);
              if (error) setError(null);
            }}
            placeholder={t("placeholder")}
            autoComplete="off"
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? `${hintId} ${errorId}` : hintId}
          />
          <p id={hintId} className="text-xs text-muted">
            {t("hint", { max: CONVERSATION_TITLE_MAX_CHARS })}
          </p>
          {error ? (
            <p
              id={errorId}
              role="alert"
              className="rounded-[var(--radius-md)] border border-error bg-error-subtle px-3 py-2 text-sm text-error"
            >
              {error === "empty"
                ? t("errors.empty")
                : error === "tooLong"
                  ? t("errors.tooLong", { max: CONVERSATION_TITLE_MAX_CHARS })
                  : error === "notFound"
                    ? t("errors.notFound")
                    : error === "validation"
                      ? t("errors.validation")
                      : error === "network"
                        ? t("errors.network")
                        : t("errors.failed")}
            </p>
          ) : null}
        </div>

        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={requestClose} disabled={saving}>
            {t("cancel")}
          </Button>
          <Button type="submit" loading={saving}>
            {t("save")}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
