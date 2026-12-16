export type ChatErrorKind = "emptyAnswer" | "modelFailed" | "retrievalFailed" | "generic";

// Exact messages from backend/app/agent/nodes.py and backend/app/api/chat.py.
const BACKEND_ERROR_KINDS: Record<string, ChatErrorKind> = {
  "الموديل رجّع رد فاضي — جرّب تاني أو اختار موديل تاني.": "emptyAnswer",
  "الموديل مارجّعش رد — جرّب تاني أو اختار موديل تاني.": "modelFailed",
  "حصل خطأ في البحث في بيانات الشركة — جرّب تاني.": "retrievalFailed",
};

/** Only known backend copy is classified; unknown/technical text maps to generic. */
export function chatErrorKindFromMessage(message: string): ChatErrorKind {
  return BACKEND_ERROR_KINDS[message.trim()] ?? "generic";
}
