"use client";

import { useEffect, useRef, useState } from "react";
import type { Dispatch, SetStateAction } from "react";

import { ApiError } from "@/lib/api/client";
import { useChatStore } from "@/store/chatStore";

import { resolveChatApproval, streamChat, type ChatApprovalDecision } from "../api/chat";
import { getConversation, type ConversationDetail } from "@/features/conversations/api/conversations";

import type { ChatMessage, PendingChatApproval } from "../types";
import type { ChatModel } from "../api/models";

/** تنبيه فوق شريط الإدخال — النص في الـmessages حسب النوع. */
export type ChatNotice = "modelUnavailable" | "sendFailed" | "approvalConflict";

/** حالة تحميل الـhistory للمحادثة الموجودة. */
export type HistoryState = "loading" | "ready" | "notFound" | "failed";

type UseChatParams = {
  /** null = محادثة جديدة — أول رد هيرجّع الـid من الـheader. */
  conversationId: string | null;
  model: string | null;
  /** إعادة جلب قائمة الموديلات على 422 (الموديل اختفى من المجانية). */
  reloadModels: () => Promise<ChatModel[]>;
  /** بينداي أول ما محادثة جديدة تتحفظ — الصفحة بتحدّث الـURL بيها. */
  onConversationCreated?: (conversationId: string) => void;
};

function newMessageId(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random()}`;
}

function messagesFromHistory(detail: ConversationDetail): ChatMessage[] {
  return detail.messages.map((message) => ({
    id: message.id,
    role: message.role,
    content: message.content,
    sources: message.role === "assistant" ? (message.sources as ChatMessage["sources"]) : null,
  }));
}

function messagesWithPendingRecovery(detail: ConversationDetail): ChatMessage[] {
  const chatMessages = messagesFromHistory(detail);
  const lastMessage = detail.messages.at(-1);
  if (lastMessage?.role === "user") {
    // الـbackend بيحفظ رسالة المستخدم فقط لما يوقف الـgraph لموافقة.
    chatMessages.push({
      id: `approval-recovery-${lastMessage.id}`,
      role: "assistant",
      content: "",
      sources: null,
      approval: {
        tool: "unknown",
        arguments: {},
        status: "pending",
        recoveryOnly: true,
      },
    });
  }
  return chatMessages;
}

function updatePendingApproval(
  setMessages: Dispatch<SetStateAction<ChatMessage[]>>,
  messageId: string,
  patch: Partial<PendingChatApproval>
): void {
  setMessages((previous) =>
    previous.map((message) =>
      message.id === messageId && message.approval
        ? { ...message, approval: { ...message.approval, ...patch } }
        : message
    )
  );
}

/**
 * دورة حياة محادثة واحدة: تحميل الـhistory (لو محادثة موجودة)، وإرسال الرسايل،
 * وتطبيق events الـSSE على قائمة الرسايل والتعامل مع موافقة HITL.
 * الحفظ والحفظ على الـbackend — هنا عرض وترتيب بس.
 */
export function useChat({ conversationId, model, reloadModels, onConversationCreated }: UseChatParams) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [historyState, setHistoryState] = useState<HistoryState>(conversationId ? "loading" : "ready");
  const [isStreaming, setIsStreaming] = useState(false);
  const [notice, setNotice] = useState<ChatNotice | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const pendingApprovalRef = useRef<string | null>(null);
  const resolvingApprovalRef = useRef(false);
  const conversationIdRef = useRef(conversationId);
  const bumpConversations = useChatStore((state) => state.bumpConversations);

  // إلغاء الـstream لو الصفحة اتقفلت أو اتبدلت محادثة — من غيره الـfetch بيكمل في الخلفية.
  useEffect(() => () => abortRef.current?.abort(), []);

  useEffect(() => {
    if (conversationId !== null) conversationIdRef.current = conversationId;
  }, [conversationId]);

  // الـhistory للمحادثة الموجودة — مرة واحدة على التركيب (صفحة جديدة mount).
  useEffect(() => {
    if (conversationId === null) return;
    let cancelled = false;
    getConversation(conversationId)
      .then((detail) => {
        if (cancelled) return;
        const historyMessages = messagesWithPendingRecovery(detail);
        setMessages(historyMessages);
        pendingApprovalRef.current =
          historyMessages.find((message) => message.approval)?.id ?? null;
        setHistoryState("ready");
      })
      .catch((error) => {
        if (cancelled) return;
        setHistoryState(error instanceof ApiError && error.status === 404 ? "notFound" : "failed");
      });
    return () => {
      cancelled = true;
    };
  }, [conversationId]);

  async function sendMessage(text: string) {
    if (
      !model ||
      isStreaming ||
      historyState !== "ready" ||
      pendingApprovalRef.current !== null
    ) {
      return;
    }
    const assistantId = newMessageId();
    setMessages((previous) => [
      ...previous,
      { id: newMessageId(), role: "user", content: text, sources: null },
      { id: assistantId, role: "assistant", content: "", sources: null },
    ]);
    setIsStreaming(true);
    setNotice(null);

    const controller = new AbortController();
    abortRef.current = controller;
    const updateAssistant = (patch: (message: ChatMessage) => ChatMessage) =>
      setMessages((previous) => previous.map((message) => (message.id === assistantId ? patch(message) : message)));

    try {
      const { conversationId: createdId } = await streamChat({
        message: text,
        model,
        conversationId,
        signal: controller.signal,
        onConversationId: (id) => {
          conversationIdRef.current = id;
        },
        onEvent: (event) => {
          if (event.type === "token") {
            updateAssistant((message) => ({ ...message, content: message.content + event.text }));
          } else if (event.type === "done") {
            updateAssistant((message) => ({ ...message, sources: event.sources }));
          } else if (event.type === "denied") {
            updateAssistant((message) => ({ ...message, content: event.message, state: "denied" }));
          } else if (event.type === "approval_required") {
            pendingApprovalRef.current = assistantId;
            updateAssistant((message) => ({
              ...message,
              approval: {
                tool: event.tool,
                arguments: event.arguments,
                status: "pending",
              },
            }));
          } else {
            updateAssistant((message) => ({ ...message, state: "error" }));
          }
        },
      });
      if (conversationId === null && createdId) {
        bumpConversations();
        if (pendingApprovalRef.current === null) {
          onConversationCreated?.(createdId);
        }
      }
    } catch (error) {
      if (error instanceof ApiError && error.status === 422) {
        // الموديل المختار اختفى من المجانية (PRD 10.4) — بنجيب القائمة من جديد
        // ونبلغ المستخدم، ومسودته محفوظة في مربع الكتابة.
        await reloadModels().catch(() => undefined);
        setNotice("modelUnavailable");
      } else if (error instanceof DOMException && error.name === "AbortError") {
        return; // إلغاء مقصود (تنقّل/تقفيل) — مفيش حاجة نعملها.
      } else {
        setNotice("sendFailed");
      }
      // فشل قبل ما الـstream يبدأ: نشيل الـplaceholder الفاضي بتاع الرد.
      setMessages((previous) => previous.filter((message) => !(message.id === assistantId && message.content === "")));
    } finally {
      setIsStreaming(false);
      abortRef.current = null;
    }
  }

  async function submitApproval(
    messageId: string,
    decision: ChatApprovalDecision,
    activeConversationId: string
  ) {
    const approvalResponse = await resolveChatApproval(activeConversationId, decision);
    pendingApprovalRef.current = null;
    setMessages((previous) =>
      previous.map((message) =>
        message.id === messageId
          ? {
              ...message,
              content: approvalResponse.message,
              sources: approvalResponse.sources,
              state: decision === "approve" ? undefined : "cancelled",
              approval: undefined,
            }
          : message
      )
    );
    if (conversationId === null) onConversationCreated?.(activeConversationId);
  }

  async function refreshAfterApprovalConflict(messageId: string, activeConversationId: string) {
    try {
      const conversation = await getConversation(activeConversationId);
      setMessages(messagesFromHistory(conversation));
      pendingApprovalRef.current = null;
      setNotice("approvalConflict");
      if (conversationId === null) onConversationCreated?.(activeConversationId);
    } catch {
      updatePendingApproval(setMessages, messageId, { status: "blocked", error: "refreshFailed" });
    }
  }

  async function showApprovalFailure(error: unknown, messageId: string, activeConversationId: string) {
    if (error instanceof ApiError && error.status === 409) {
      await refreshAfterApprovalConflict(messageId, activeConversationId);
    } else if (error instanceof ApiError && error.status === 404) {
      updatePendingApproval(setMessages, messageId, { status: "blocked", error: "notFound" });
    } else {
      updatePendingApproval(setMessages, messageId, { status: "pending", error: "failed" });
    }
  }

  async function resolveApproval(messageId: string, decision: ChatApprovalDecision) {
    if (resolvingApprovalRef.current) return;
    const approvalMessage = messages.find((message) => message.id === messageId);
    const activeConversationId = conversationIdRef.current;
    if (
      !approvalMessage?.approval ||
      !activeConversationId ||
      (approvalMessage.approval.recoveryOnly && decision === "approve")
    ) {
      setNotice("sendFailed");
      return;
    }

    resolvingApprovalRef.current = true;
    setNotice(null);
    updatePendingApproval(setMessages, messageId, {
      status: "resolving",
      decision,
      error: undefined,
    });
    try {
      await submitApproval(messageId, decision, activeConversationId);
    } catch (error) {
      await showApprovalFailure(error, messageId, activeConversationId);
    } finally {
      resolvingApprovalRef.current = false;
    }
  }

  const approvalPending = messages.some((message) => message.approval !== undefined);

  return {
    messages,
    historyState,
    isStreaming,
    notice,
    approvalPending,
    sendMessage,
    resolveApproval,
  };
}
