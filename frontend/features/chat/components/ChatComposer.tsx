"use client";

import { useTranslations } from "next-intl";

import { ChatInput } from "./ChatInput";
import { ModelDropdown } from "./ModelDropdown";

import type { ChatNotice } from "../hooks/useChat";
import type { ChatModel } from "../api/models";

type ChatComposerProps = {
  models: ChatModel[] | null;
  modelsLoadFailed: boolean;
  selectedModel: string | null;
  onSelectModel: (modelId: string) => void;
  isStreaming: boolean;
  approvalPending: boolean;
  onSend: (text: string) => void;
  notice: ChatNotice | null;
};

/**
 * شريط الإرسال المشترك بين المحادثة الجديدة والمحادثة المفتوحة:
 * اختيار الموديل + مربع الكتابة + تنبيه فوقهم (إلغاء الموديل/فشل الإرسال).
 */
export function ChatComposer({
  models,
  modelsLoadFailed,
  selectedModel,
  onSelectModel,
  isStreaming,
  approvalPending,
  onSend,
  notice,
}: ChatComposerProps) {
  const t = useTranslations("chat");
  const noticeText =
    notice === "modelUnavailable"
      ? t("notices.modelUnavailable")
      : notice === "modelChanged"
        ? t("notices.modelChanged")
        : notice === "fallbackModelUsed"
          ? t("notices.fallbackModelUsed")
          : notice === "approvalConflict"
          ? t("approval.errors.conflict")
          : notice === "sendFailed"
            ? t("notices.sendFailed")
            : notice === "turnIncomplete"
              ? t("notices.turnIncomplete")
              : null;

  return (
    <div className="mx-auto w-full max-w-3xl px-4 pb-4">
      {noticeText !== null ? (
        <p
          role="alert"
          className={`mb-2 rounded-[var(--radius-sm)] px-3 py-2 text-sm ${
            notice === "approvalConflict"
              ? "bg-error-subtle text-error"
              : "bg-warning-subtle text-warning"
          }`}
        >
          {noticeText}
        </p>
      ) : null}
      <div className="mb-2 w-72">
        <ModelDropdown
          models={models}
          loadFailed={modelsLoadFailed}
          selectedModel={selectedModel}
          onSelect={onSelectModel}
        />
      </div>
      {approvalPending ? (
        <p id="approval-disabled-label" className="mb-2 text-sm text-muted">
          {t("approval.inputDisabled")}
        </p>
      ) : null}
      <ChatInput
        disabled={isStreaming || approvalPending}
        disabledDescriptionId={approvalPending ? "approval-disabled-label" : undefined}
        onSend={onSend}
      />
    </div>
  );
}
