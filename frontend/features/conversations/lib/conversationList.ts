import type { ConversationSummary } from "../api/conversations";

export const CONVERSATION_TITLE_MAX_CHARS = 200;

export type TitleValidation =
  | { ok: true; title: string }
  | { ok: false; error: "empty" | "tooLong" };

/** Trim, then enforce the backend's 1..200 code-point title rule. */
export function validateConversationTitle(raw: string): TitleValidation {
  const title = raw.trim();
  if (title.length === 0) return { ok: false, error: "empty" };
  if (Array.from(title).length > CONVERSATION_TITLE_MAX_CHARS) {
    return { ok: false, error: "tooLong" };
  }
  return { ok: true, title };
}

export type RenameError =
  | "empty"
  | "tooLong"
  | "validation"
  | "notFound"
  | "network"
  | "failed";

export function classifyRenameError(status: number | null): RenameError {
  if (status === null) return "network";
  if (status === 404) return "notFound";
  if (status === 422) return "validation";
  return "failed";
}

export type ConversationGroups = {
  pinned: ConversationSummary[];
  regular: ConversationSummary[];
};

/** Backend order is pinned first; keep that order while splitting for headings. */
export function groupConversations(conversations: ConversationSummary[]): ConversationGroups {
  return {
    pinned: conversations.filter((conversation) => conversation.pinned),
    regular: conversations.filter((conversation) => !conversation.pinned),
  };
}

function compareByCreatedAtDesc(a: ConversationSummary, b: ConversationSummary): number {
  const timeCompare = new Date(b.created_at).getTime() - new Date(a.created_at).getTime();
  if (timeCompare !== 0) return timeCompare;
  return b.id.localeCompare(a.id);
}

/**
 * Optimistic pin toggle matching backend ordering: a newly pinned conversation
 * goes to the top of the pinned group (pinned_at = now), and an unpinned one
 * returns to its created_at DESC place among regular conversations.
 */
export function applyPinChange(
  conversations: ConversationSummary[],
  conversationId: string,
  pinned: boolean
): ConversationSummary[] {
  const target = conversations.find((conversation) => conversation.id === conversationId);
  if (!target) return conversations;
  const others = conversations.filter((conversation) => conversation.id !== conversationId);
  const updated = { ...target, pinned };
  if (pinned) return [updated, ...others];

  const remainingPinned = others.filter((conversation) => conversation.pinned);
  const regular = [
    ...others.filter((conversation) => !conversation.pinned),
    updated,
  ].sort(compareByCreatedAtDesc);
  return [...remainingPinned, ...regular];
}

/** Merge a PATCH response, repositioning only if its pinned flag changed. */
export function mergeConversation(
  conversations: ConversationSummary[],
  updated: ConversationSummary
): ConversationSummary[] {
  const current = conversations.find((conversation) => conversation.id === updated.id);
  if (!current) return conversations;
  if (current.pinned === updated.pinned) {
    return conversations.map((conversation) =>
      conversation.id === updated.id ? updated : conversation
    );
  }
  return applyPinChange(conversations, updated.id, updated.pinned).map((conversation) =>
    conversation.id === updated.id ? updated : conversation
  );
}

export function removeConversation(
  conversations: ConversationSummary[],
  conversationId: string
): ConversationSummary[] {
  return conversations.filter((conversation) => conversation.id !== conversationId);
}

export type DeletionEffect = {
  resetSession: boolean;
  goToNewChat: boolean;
};

export function deletionEffect(
  openConversationId: string | null,
  deletedConversationId: string
): DeletionEffect {
  const affectsOpenConversation =
    openConversationId !== null && openConversationId === deletedConversationId;
  return {
    resetSession: affectsOpenConversation,
    goToNewChat: affectsOpenConversation,
  };
}
