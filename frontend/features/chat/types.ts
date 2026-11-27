import type { ChatApprovalDecision, ChatApprovalRequest, ChatSource } from "./api/chat";

export type PendingChatApproval = ChatApprovalRequest & {
  status: "pending" | "resolving" | "blocked";
  decision?: ChatApprovalDecision;
  error?: "notFound" | "refreshFailed" | "failed";
  recoveryOnly?: boolean;
};

/** رسالة في واجهة الشات — جاية من الـhistory أو live من الـstream. */
export type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  /** null = لسه مفيش sources (streaming أو رسالة user أو فشل قبل الـdone). */
  sources: ChatSource[] | null;
  /** حالة خاصة للـassistant — denied للرفض وcancelled لرسالة إلغاء الإجراء. */
  state?: "denied" | "error" | "cancelled";
  /** طلب موافقة وصل من event: approval_required، ويُعرض داخل فقاعة المساعد. */
  approval?: PendingChatApproval;
};
