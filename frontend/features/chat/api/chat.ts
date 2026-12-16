import { apiFetch, ApiError, errorMessageFrom } from "@/lib/api/client";

/** مصدر الإجابة زي ما /chat بيرجّعه في event: done — من backend/app/api/chat.py. */
export type ChatSource = {
  chunk_id: string;
  doc_id: string;
  doc_title: string;
  version: string;
  section: unknown;
  similarity_score: number;
};

export type ChatApprovalRequest = {
  tool: string;
  arguments: Record<string, unknown>;
};

export type ChatApprovalResponse = {
  message: string;
  sources: ChatSource[];
};

export type ChatApprovalDecision = "approve" | "cancel";

/** Events الـSSE بتوع POST /chat — الـdata في كل event JSON في سطر واحد. */
export type ChatStreamEvent =
  | { type: "token"; text: string }
  | { type: "done"; sources: ChatSource[]; answered_model?: string }
  | { type: "denied"; message: string }
  | { type: "error"; message: string; code?: string }
  | ({ type: "approval_required" } & ChatApprovalRequest);

export type StreamChatParams = {
  message: string;
  model: string;
  conversationId: string | null;
  signal: AbortSignal;
  onEvent: (event: ChatStreamEvent) => void;
  onConversationId?: (conversationId: string) => void;
};

function isRecord(candidate: unknown): candidate is Record<string, unknown> {
  return typeof candidate === "object" && candidate !== null && !Array.isArray(candidate);
}

function isChatSource(candidate: unknown): candidate is ChatSource {
  if (!isRecord(candidate)) return false;
  return (
    typeof candidate.chunk_id === "string" &&
    typeof candidate.doc_id === "string" &&
    typeof candidate.doc_title === "string" &&
    typeof candidate.version === "string" &&
    typeof candidate.similarity_score === "number"
  );
}

function parseSources(sourcePayload: unknown): ChatSource[] {
  if (!Array.isArray(sourcePayload) || !sourcePayload.every(isChatSource)) {
    throw new ApiError(502, "The chat API returned an invalid sources payload.");
  }
  return sourcePayload;
}

function parseSsePayload(serializedPayload: string): Record<string, unknown> {
  let decodedPayload: unknown;
  try {
    decodedPayload = JSON.parse(serializedPayload);
  } catch {
    throw new ApiError(502, "The chat API sent malformed event data.");
  }
  if (!isRecord(decodedPayload)) {
    throw new ApiError(502, "The chat API sent an invalid event payload.");
  }
  return decodedPayload;
}

function parseChatEvent(eventName: string, serializedPayload: string): ChatStreamEvent | null {
  const payload = parseSsePayload(serializedPayload);
  switch (eventName) {
    case "token":
      if (typeof payload.text !== "string") {
        throw new ApiError(502, "The chat API sent an invalid token event.");
      }
      return { type: "token", text: payload.text };
    case "done":
      return {
        type: "done",
        sources: parseSources(payload.sources),
        ...(typeof payload.answered_model === "string" && payload.answered_model
          ? { answered_model: payload.answered_model }
          : {}),
      };
    case "denied":
      if (typeof payload.message !== "string") {
        throw new ApiError(502, "The chat API sent an invalid message event.");
      }
      return { type: "denied", message: payload.message };
    case "error":
      if (typeof payload.message !== "string") {
        throw new ApiError(502, "The chat API sent an invalid message event.");
      }
      return {
        type: "error",
        message: payload.message,
        ...(typeof payload.code === "string" && payload.code ? { code: payload.code } : {}),
      };
    case "approval_required":
      if (typeof payload.tool !== "string" || !isRecord(payload.arguments)) {
        throw new ApiError(502, "The chat API returned an invalid approval request.");
      }
      return {
        type: "approval_required",
        tool: payload.tool,
        arguments: payload.arguments,
      };
    default:
      return null;
  }
}

/** زوج event/data من block واحد في الـstream. */
function parseSseBlock(block: string): { event: string; data: string } | null {
  let event: string | null = null;
  const dataLines: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith("event:")) event = line.slice("event:".length).trim();
    else if (line.startsWith("data:")) dataLines.push(line.slice("data:".length).trimStart());
  }
  if (event === null || dataLines.length === 0) return null;
  return { event, data: dataLines.join("\n") };
}

/**
 * بعت سؤال لـPOST /chat وقراية الـstream حتة حتة — نفس الـfetch wrapper
 * (Authorization + silent refresh + redirect على 401) والـbody بيتقري يدوي
 * عشان الـSSE. الـconversation_id بتاع المحادثة الجديدة بيرجع في
 * header ‏X-Conversation-Id فبنرجّعه للـcaller.
 */
export async function streamChat({
  message,
  model,
  conversationId,
  signal,
  onEvent,
  onConversationId,
}: StreamChatParams): Promise<{ conversationId: string | null }> {
  const response = await apiFetch("/chat", {
    method: "POST",
    body: JSON.stringify({ message, model, conversation_id: conversationId }),
    signal,
  });

  if (!response.ok) {
    const detail = await response
      .json()
      .then((body) => (typeof body?.detail === "string" ? body.detail : null))
      .catch(() => null);
    throw new ApiError(response.status, detail ?? `POST /chat failed with ${response.status}.`);
  }

  const newConversationId = response.headers.get("X-Conversation-Id");
  if (newConversationId) onConversationId?.(newConversationId);
  const body = response.body;
  if (!body) {
    throw new ApiError(500, "الرد مفيهوش stream — مش قادرين نعرض الإجابة.");
  }

  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      // الـevents بتتقسم بـسطرين فاضيين — آخر block قبل الـdone ممكن يكون لسه ناقص.
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop() ?? "";
      for (const block of blocks) {
        const parsed = parseSseBlock(block);
        if (!parsed) continue;
        const chatEvent = parseChatEvent(parsed.event, parsed.data);
        if (chatEvent) onEvent(chatEvent);
      }
    }
  } finally {
    reader.releaseLock();
  }

  return { conversationId: newConversationId };
}

export async function resolveChatApproval(
  conversationId: string,
  decision: ChatApprovalDecision
): Promise<ChatApprovalResponse> {
  const response = await apiFetch(`/chat/${encodeURIComponent(conversationId)}/approve`, {
    method: "POST",
    body: JSON.stringify({ approved: decision === "approve" }),
  });

  if (!response.ok) {
    throw new ApiError(response.status, await errorMessageFrom(response));
  }

  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    throw new ApiError(502, "The approval API returned invalid JSON.");
  }

  if (!isRecord(payload) || typeof payload.message !== "string") {
    throw new ApiError(502, "The approval API returned an invalid response.");
  }

  return {
    message: payload.message,
    sources: parseSources(payload.sources),
  };
}
