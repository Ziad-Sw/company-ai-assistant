import type { ChatApprovalDecision, ChatApprovalRequest, ChatSource } from "./api/chat";
import type { ChatErrorKind } from "./lib/chatErrors";

export type PendingChatApproval = ChatApprovalRequest & {
  status: "pending" | "resolving" | "blocked";
  decision?: ChatApprovalDecision;
  error?: "notFound" | "refreshFailed" | "failed";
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
  /** تصنيف خطأ الـstream المعروف عشان نعرض رسالة محددة بدل رسالة عامة. */
  errorKind?: ChatErrorKind;
  /** طلب موافقة وصل من event: approval_required، ويُعرض داخل فقاعة المساعد. */
  approval?: PendingChatApproval;
};
