import type { ConversationDetail } from "../../conversations/api/conversations";
import type { ChatMessage, PendingChatApproval } from "../types";

export type ConversationSnapshot = {
  messages: ChatMessage[];
  hasPendingApproval: boolean;
  lastTurnIncomplete: boolean;
};

function pendingApprovalFromDetail(detail: ConversationDetail): PendingChatApproval | null {
  if (detail.pending_approval) {
    return {
      tool: detail.pending_approval.tool,
      arguments: detail.pending_approval.arguments,
      status: "pending",
    };
  }
  if (detail.has_pending_approval) {
    // The backend says an approval is waiting but omitted its details.
    return { tool: "unknown", arguments: {}, status: "pending" };
  }
  return null;
}

/** Conversation history is rendered only from the backend's stored state. */
export function conversationSnapshotFromDetail(detail: ConversationDetail): ConversationSnapshot {
  const messages: ChatMessage[] = detail.messages.map((message) => ({
    id: message.id,
    role: message.role,
    content: message.content,
    sources: message.role === "assistant" ? (message.sources as ChatMessage["sources"]) : null,
  }));
  const approval = pendingApprovalFromDetail(detail);
  if (approval) {
    messages.push({
      id: `approval-${detail.id}`,
      role: "assistant",
      content: "",
      sources: null,
      approval,
    });
  }
  return {
    messages,
    hasPendingApproval: approval !== null,
    lastTurnIncomplete: approval === null && detail.last_turn_incomplete,
  };
}
