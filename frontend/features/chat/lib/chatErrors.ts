export type ChatErrorKind = "emptyAnswer" | "modelFailed" | "retrievalFailed" | "rateLimited" | "generic";

// Closed error-code contract from backend/app/core/chat_errors.py.
const ERROR_CODE_KINDS: Record<string, ChatErrorKind> = {
  empty_answer: "emptyAnswer",
  model_failed: "modelFailed",
  retrieval_failed: "retrievalFailed",
  rate_limited: "rateLimited",
  internal_error: "generic",
};

// Legacy fallback for streams that predate the `code` field.
const BACKEND_ERROR_KINDS: Record<string, ChatErrorKind> = {
  "الموديل رجّع رد فاضي — جرّب تاني أو اختار موديل تاني.": "emptyAnswer",
  "الموديل مارجّعش رد — جرّب تاني أو اختار موديل تاني.": "modelFailed",
  "حصل خطأ في البحث في بيانات الشركة — جرّب تاني.": "retrievalFailed",
};

/** Prefer a known backend error code; otherwise classify exact legacy copy. */
export function chatErrorKindFromMessage(message: string, code?: string): ChatErrorKind {
  if (code !== undefined) {
    const kindFromCode = ERROR_CODE_KINDS[code];
    if (kindFromCode !== undefined) return kindFromCode;
  }
  return BACKEND_ERROR_KINDS[message.trim()] ?? "generic";
}
