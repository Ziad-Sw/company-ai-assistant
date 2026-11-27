"use client";

import { useId } from "react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/Button";

import type { ChatApprovalDecision } from "../api/chat";
import type { PendingChatApproval } from "../types";

function argumentText(approval: PendingChatApproval, key: string): string | null {
  const argument = approval.arguments[key];
  return typeof argument === "string" && argument.trim() ? argument : null;
}

export function ApprovalPrompt({
  approval,
  onDecision,
}: {
  approval: PendingChatApproval;
  onDecision: (decision: ChatApprovalDecision) => void;
}) {
  const t = useTranslations("chat.approval");
  const titleId = useId();
  const isTicket = approval.tool === "create_it_ticket";
  const isRecovery = approval.recoveryOnly === true;
  const subject = isTicket ? argumentText(approval, "subject") : null;
  const description = isTicket ? argumentText(approval, "description") : null;
  const errorMessage =
    approval.error === "notFound"
      ? t("errors.notFound")
      : approval.error === "refreshFailed"
        ? t("errors.refreshFailed")
        : approval.error === "failed"
          ? t("errors.failed")
          : null;
  const canDecide = approval.status !== "blocked" && (isTicket || isRecovery);

  return (
    <section
      role="group"
      aria-labelledby={titleId}
      className="space-y-3"
    >
      <div>
        <p id={titleId} className="text-sm font-semibold text-foreground">
          {isRecovery ? t("recoveryTitle") : isTicket ? t("title") : t("unsupportedTitle")}
        </p>
        {isRecovery ? (
          <p className="mt-1 text-sm text-muted">{t("recoveryDescription")}</p>
        ) : isTicket ? (
          <div className="mt-2 space-y-1.5 border-s-2 border-primary ps-3 text-sm text-foreground">
            <p dir="auto" className="break-words">
              <span className="font-medium">{t("subject")}: </span>
              {subject ?? t("missingSubject")}
            </p>
            <p dir="auto" className="break-words whitespace-pre-wrap">
              <span className="font-medium">{t("description")}: </span>
              {description ?? t("missingDescription")}
            </p>
          </div>
        ) : (
          <p className="mt-1 text-sm text-muted">{t("unsupported")}</p>
        )}
      </div>

      {errorMessage ? (
        <p role="alert" className="rounded-[var(--radius-sm)] bg-error-subtle px-3 py-2 text-sm text-error">
          {errorMessage}
        </p>
      ) : null}

      {approval.status === "resolving" ? (
        <p role="status" aria-live="polite" className="text-sm text-muted">
          {approval.decision === "approve" ? t("approving") : t("cancelling")}
        </p>
      ) : null}

      {canDecide ? (
        <div className="flex flex-wrap gap-2">
          {!isRecovery ? (
            <Button
              size="sm"
              loading={approval.status === "resolving" && approval.decision === "approve"}
              disabled={approval.status === "resolving"}
              onClick={() => onDecision("approve")}
            >
              {t("approve")}
            </Button>
          ) : null}
          <Button
            size="sm"
            variant="secondary"
            loading={approval.status === "resolving" && approval.decision === "cancel"}
            disabled={approval.status === "resolving"}
            onClick={() => onDecision("cancel")}
          >
            {t("cancel")}
          </Button>
        </div>
      ) : null}
    </section>
  );
}
