"use client";

import { useId, useState } from "react";
import { useTranslations } from "next-intl";

import { cn } from "@/lib/utils";
import { ApprovalPrompt } from "./ApprovalPrompt";
import { MarkdownContent } from "./MarkdownContent";
import { PermissionDeniedMessage } from "./PermissionDeniedMessage";

import { groupSources } from "../lib/sources";

import type { ChatMessage } from "../types";
import type { ChatErrorKind } from "../lib/chatErrors";
import type { ChatApprovalDecision } from "../api/chat";

const ERROR_MESSAGE_KEYS = {
  emptyAnswer: "errors.emptyAnswer",
  modelFailed: "errors.modelFailed",
  retrievalFailed: "errors.retrievalFailed",
  rateLimited: "errors.rateLimited",
  generic: "errors.generic",
} as const satisfies Record<ChatErrorKind, string>;

function SourceBadges({ message }: { message: ChatMessage }) {
  const t = useTranslations("chat.sources");
  const detailsId = useId();
  const [expandedKey, setExpandedKey] = useState<string | null>(null);
  const groups = groupSources(message.sources);
  if (groups.length === 0) return null;
  const expanded = groups.find((group) => group.key === expandedKey) ?? null;

  return (
    <div className="mt-2">
      <ul className="flex flex-wrap gap-1.5" aria-label={t("label")}>
        {groups.map((source) => {
          const isExpanded = expandedKey === source.key;
          return (
            <li key={source.key}>
              <button
                type="button"
                aria-expanded={isExpanded}
                aria-controls={detailsId}
                aria-label={t("sourceTitle", { title: source.docTitle, version: source.version })}
                title={t("sourceTitle", { title: source.docTitle, version: source.version })}
                onClick={() => setExpandedKey(isExpanded ? null : source.key)}
                className="flex min-w-0 max-w-full touch-manipulation items-center gap-1 rounded-[var(--radius-full)] border border-border bg-page px-2 py-0.5 text-xs text-muted transition-colors hover:border-border-strong hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
              >
                <span className="line-clamp-1 min-w-0 max-w-64" translate="no">
                  {source.docTitle}
                </span>
                <span className="shrink-0 text-muted">{source.version}</span>
              </button>
            </li>
          );
        })}
      </ul>
      <div
        id={detailsId}
        hidden={expanded === null}
        role="region"
        aria-label={expanded ? t("detailsLabel", { title: expanded.docTitle }) : undefined}
        className="mt-2 rounded-[var(--radius-sm)] border border-border bg-page px-3 py-2 text-xs text-muted"
      >
        {expanded ? (
          <>
            <p className="font-medium text-foreground">
              <span translate="no">{expanded.docTitle}</span>
              <span className="ms-1 font-normal text-muted">{expanded.version}</span>
            </p>
            <p className="mt-1">{t("excerptCount", { count: expanded.chunkCount })}</p>
            {expanded.sections.length > 0 ? (
              <div className="mt-1">
                <p>{t("sectionsLabel")}</p>
                <ul className="mt-1 flex flex-wrap gap-1">
                  {expanded.sections.map((section) => (
                    <li
                      key={section}
                      className="rounded-[var(--radius-sm)] bg-surface px-1.5 py-0.5 text-muted"
                      translate="no"
                    >
                      {section}
                    </li>
                  ))}
                </ul>
              </div>
            ) : (
              <p className="mt-1">{t("noSections")}</p>
            )}
          </>
        ) : null}
      </div>
    </div>
  );
}

function StreamingDots() {
  return (
    <span className="flex items-center gap-1 py-1.5" aria-hidden="true">
      {[0, 1, 2].map((index) => (
        <span
          key={index}
          style={{ animationDelay: `${index * 150}ms` }}
          className="size-1.5 animate-bounce rounded-full bg-muted motion-reduce:animate-none"
        />
      ))}
    </span>
  );
}

/**
 * فقاعة رسالة واحدة (Design-System: Chat Message Bubble) — رسالة الموظف
 * على الـinline-end بخلفية primary، ورد الـAI على العكس بـbg-surface وحدود.
 * الـstreaming بيظهر 3 نقط لحد أول token، والمصادر badges تحت الرد.
 */
export function MessageBubble({
  message,
  onApprovalDecision,
}: {
  message: ChatMessage;
  onApprovalDecision: (messageId: string, decision: ChatApprovalDecision) => void;
}) {
  const t = useTranslations("chat");

  if (message.role === "user") {
    return (
      <div className="ms-auto max-w-[85%] rounded-[var(--radius-md)] bg-primary px-4 py-2.5">
        <p className="whitespace-pre-wrap break-words text-base text-on-primary">{message.content}</p>
      </div>
    );
  }

  if (message.state === "denied") {
    return <PermissionDeniedMessage message={message.content} />;
  }

  if (message.approval) {
    return (
      <div className="me-auto max-w-[85%] rounded-[var(--radius-md)] border border-border bg-surface px-4 py-3">
        <ApprovalPrompt
          approval={message.approval}
          onDecision={(decision) => onApprovalDecision(message.id, decision)}
        />
      </div>
    );
  }

  const isStreaming = message.sources === null && message.state === undefined;

  return (
    <div
      className={cn(
        "me-auto max-w-[85%] rounded-[var(--radius-md)] border border-border bg-surface px-4 py-2.5",
        isStreaming && "min-w-16"
      )}
    >
      {message.state === "cancelled" ? (
        <p className="mb-1 text-xs font-medium text-success">{t("approval.cancelled")}</p>
      ) : null}
      {message.content ? (
        <MarkdownContent content={message.content} />
      ) : isStreaming ? (
        <StreamingDots />
      ) : null}
      {message.state === "error" ? (
        <p role="alert" className="text-sm text-error">
          {t(ERROR_MESSAGE_KEYS[message.errorKind ?? "generic"])}
        </p>
      ) : null}
      <SourceBadges message={message} />
    </div>
  );
}
