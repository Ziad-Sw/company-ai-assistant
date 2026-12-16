"use client";

import { useLocale, useTranslations } from "next-intl";
import { useRouter } from "next/navigation";

import { Menu, type MenuAction } from "@/components/ui/Menu";
import { PencilIcon, PinIcon, TrashIcon } from "@/components/ui/icons";
import { cn } from "@/lib/utils";
import { useChatStore } from "@/store/chatStore";

import type { ConversationSummary } from "../api/conversations";

function relativeTime(iso: string, locale: string): string {
  const formatter = new Intl.RelativeTimeFormat(locale, { numeric: "auto" });
  const diffMs = Date.now() - new Date(iso).getTime();
  const minutes = Math.round(diffMs / 60_000);
  if (Math.abs(minutes) < 60) return formatter.format(-minutes, "minute");
  const hours = Math.round(minutes / 60);
  if (Math.abs(hours) < 24) return formatter.format(-hours, "hour");
  return formatter.format(-Math.round(hours / 24), "day");
}

export function ConversationItem({
  conversation,
  pinBusy,
  onRename,
  onTogglePin,
  onDelete,
}: {
  conversation: ConversationSummary;
  pinBusy: boolean;
  onRename: (conversation: ConversationSummary) => void;
  onTogglePin: (conversation: ConversationSummary) => void;
  onDelete: (conversation: ConversationSummary) => void;
}) {
  const router = useRouter();
  const locale = useLocale();
  const t = useTranslations("chat.sidebar");
  const isActive = useChatStore((state) => state.activeConversationId === conversation.id);
  const title = conversation.title ?? t("untitled");
  const actions: MenuAction[] = [
    {
      id: "rename",
      label: t("actions.rename"),
      icon: <PencilIcon />,
      onSelect: () => onRename(conversation),
    },
    {
      id: "pin",
      label: conversation.pinned ? t("actions.unpin") : t("actions.pin"),
      icon: <PinIcon />,
      disabled: pinBusy,
      onSelect: () => onTogglePin(conversation),
    },
    {
      id: "delete",
      label: t("actions.delete"),
      icon: <TrashIcon />,
      danger: true,
      onSelect: () => onDelete(conversation),
    },
  ];

  return (
    <div
      className={cn(
        "group flex items-start gap-1 rounded-[var(--radius-md)] transition-colors hover:bg-primary-subtle",
        isActive && "bg-primary-subtle"
      )}
    >
      <button
        type="button"
        onClick={() => router.push(`/${locale}/chat/${conversation.id}`)}
        aria-current={isActive ? "page" : undefined}
        className={cn(
          "min-w-0 flex-1 rounded-[var(--radius-md)] px-3 py-2 text-start text-sm text-foreground",
          "focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-primary/30",
          isActive && "font-medium"
        )}
      >
        <span className="line-clamp-2 break-words" title={title}>
          {title}
        </span>
        <span className="mt-0.5 block text-xs text-muted">
          {relativeTime(conversation.created_at, locale)}
        </span>
      </button>
      <Menu
        actions={actions}
        label={t("menuLabel", { title })}
        className="shrink-0 p-1"
        triggerClassName="opacity-100 transition-opacity md:opacity-0 md:group-hover:opacity-100 md:group-focus-within:opacity-100 focus-visible:opacity-100"
      />
    </div>
  );
}
