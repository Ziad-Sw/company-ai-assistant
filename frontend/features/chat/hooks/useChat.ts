"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { Dispatch, SetStateAction } from "react";

import { ApiError } from "@/lib/api/client";
import { useChatStore } from "@/store/chatStore";

import { resolveChatApproval, streamChat, type ChatApprovalDecision } from "../api/chat";
import { chatErrorKindFromMessage } from "../lib/chatErrors";
import { conversationSnapshotFromDetail } from "../lib/conversationHistory";
import { isFallbackModelAnswer } from "../lib/modelPreference";
import { getConversation } from "@/features/conversations/api/conversations";

import type { ChatMessage, PendingChatApproval } from "../types";
import type { ChatModel } from "../api/models";

/** تنبيه فوق شريط الإدخال — النص في الـmessages حسب النوع. */
export type ChatNotice =
  | "modelUnavailable"
  | "modelChanged"
  | "fallbackModelUsed"
  | "sendFailed"
  | "approvalConflict"
  | "turnIncomplete";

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
  const [hasPendingApproval, setHasPendingApproval] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const resolvingApprovalRef = useRef(false);
  const activeConversationIdRef = useRef<string | null>(conversationId);
  const loadedConversationIdRef = useRef<string | null>(null);
  const routeConversationIdRef = useRef<string | null>(conversationId);
  const sessionVersionRef = useRef(0);
  const isStreamingRef = useRef(false);
  const hasPendingApprovalRef = useRef(false);
  const bumpConversations = useChatStore((state) => state.bumpConversations);
  const newChatRequestVersion = useChatStore((state) => state.newChatRequestVersion);
  const handledNewChatRequestRef = useRef(newChatRequestVersion);

  const abortActiveStream = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
  }, []);

  const beginSession = useCallback(
    (nextConversationId: string | null) => {
      sessionVersionRef.current += 1;
      abortActiveStream();
      resolvingApprovalRef.current = false;
      loadedConversationIdRef.current = null;
      activeConversationIdRef.current = nextConversationId;
      isStreamingRef.current = false;
      setIsStreaming(false);
      hasPendingApprovalRef.current = false;
      setHasPendingApproval(false);
      setMessages([]);
      setNotice(null);
    },
    [abortActiveStream]
  );

  useEffect(
    () => () => {
      sessionVersionRef.current += 1;
      abortRef.current?.abort();
    },
    []
  );

  /** Stop the active stream and invalidate callbacks before deleting the open chat. */
  const prepareForDeletion = useCallback(() => {
    sessionVersionRef.current += 1;
    abortActiveStream();
    resolvingApprovalRef.current = false;
    isStreamingRef.current = false;
    setIsStreaming(false);
    hasPendingApprovalRef.current = false;
    setHasPendingApproval(false);
  }, [abortActiveStream]);

  /** True for the routed conversation and for a new chat that already got an id. */
  const isConversationActive = useCallback(
    (conversationId: string) =>
      activeConversationIdRef.current === conversationId ||
      routeConversationIdRef.current === conversationId,
    []
  );

  useEffect(() => {
    routeConversationIdRef.current = conversationId;
    if (conversationId === null) {
      // Route reset: the external location changed, so clear the previous conversation.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      beginSession(null);
      setHistoryState("ready");
      return;
    }
    if (loadedConversationIdRef.current === conversationId) {
      activeConversationIdRef.current = conversationId;
      return;
    }

    beginSession(conversationId);
    setHistoryState("loading");
    const sessionVersion = sessionVersionRef.current;
    let cancelled = false;
    getConversation(conversationId)
      .then((detail) => {
        if (cancelled || sessionVersion !== sessionVersionRef.current) return;
        const snapshot = conversationSnapshotFromDetail(detail);
        setMessages(snapshot.messages);
        hasPendingApprovalRef.current = snapshot.hasPendingApproval;
        setHasPendingApproval(snapshot.hasPendingApproval);
        setNotice(snapshot.lastTurnIncomplete ? "turnIncomplete" : null);
        loadedConversationIdRef.current = conversationId;
        activeConversationIdRef.current = conversationId;
        setHistoryState("ready");
      })
      .catch((error) => {
        if (cancelled || sessionVersion !== sessionVersionRef.current) return;
        setHistoryState(error instanceof ApiError && error.status === 404 ? "notFound" : "failed");
      });
    return () => {
      cancelled = true;
    };
  }, [conversationId, beginSession]);

  useEffect(() => {
    if (handledNewChatRequestRef.current === newChatRequestVersion) return;
    handledNewChatRequestRef.current = newChatRequestVersion;
    if (conversationId !== null) return;
    // "New chat" action resets the live session even when the route is already `/chat`.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    beginSession(null);
    setHistoryState("ready");
  }, [newChatRequestVersion, conversationId, beginSession]);

  async function sendMessage(text: string) {
    const requestConversationId = activeConversationIdRef.current;
    if (
      !model ||
      isStreamingRef.current ||
      historyState !== "ready" ||
      hasPendingApprovalRef.current
    ) {
      return;
    }
    const sessionVersion = sessionVersionRef.current;
    const isCurrentSession = () => sessionVersion === sessionVersionRef.current;
    const requestedModel = model;
    const assistantId = newMessageId();
    setMessages((previous) => [
      ...previous,
      { id: newMessageId(), role: "user", content: text, sources: null },
      { id: assistantId, role: "assistant", content: "", sources: null },
    ]);
    isStreamingRef.current = true;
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
        conversationId: requestConversationId,
        signal: controller.signal,
        onConversationId: (id) => {
          if (!isCurrentSession()) return;
          activeConversationIdRef.current = id;
          loadedConversationIdRef.current = id;
        },
        onEvent: (event) => {
          if (!isCurrentSession()) return;
          if (event.type === "token") {
            updateAssistant((message) => ({ ...message, content: message.content + event.text }));
          } else if (event.type === "done") {
            updateAssistant((message) => ({ ...message, sources: event.sources }));
            if (isFallbackModelAnswer(requestedModel, event.answered_model)) {
              setNotice("fallbackModelUsed");
            }
          } else if (event.type === "denied") {
            updateAssistant((message) => ({ ...message, content: event.message, state: "denied" }));
          } else if (event.type === "approval_required") {
            hasPendingApprovalRef.current = true;
            setHasPendingApproval(true);
            updateAssistant((message) => ({
              ...message,
              approval: {
                tool: event.tool,
                arguments: event.arguments,
                status: "pending",
              },
            }));
          } else if (event.type === "error") {
            const errorKind = chatErrorKindFromMessage(event.message, event.code);
            updateAssistant((message) => ({ ...message, state: "error", errorKind }));
          }
        },
      });
      if (!isCurrentSession()) return;
      if (requestConversationId === null && createdId) {
        bumpConversations();
        if (!hasPendingApprovalRef.current) {
          onConversationCreated?.(createdId);
        }
      }
    } catch (error) {
      if (!isCurrentSession()) return;
      if (error instanceof ApiError && error.status === 422) {
        // الموديل المختار اختفى من المجانية (PRD 10.4) — بنجيب القائمة من جديد
        // ونبلغ المستخدم، ومسودته محفوظة في مربع الكتابة.
        await reloadModels().catch(() => undefined);
        if (!isCurrentSession()) return;
        setNotice("modelUnavailable");
      } else if (error instanceof DOMException && error.name === "AbortError") {
        return; // إلغاء مقصود (تنقّل/تقفيل) — مفيش حاجة نعملها.
      } else {
        setNotice("sendFailed");
      }
      // فشل قبل ما الـstream يبدأ: نشيل الـplaceholder الفاضي بتاع الرد.
      setMessages((previous) => previous.filter((message) => !(message.id === assistantId && message.content === "")));
    } finally {
      if (isCurrentSession()) {
        isStreamingRef.current = false;
        setIsStreaming(false);
        if (abortRef.current === controller) abortRef.current = null;
      }
    }
  }

  async function submitApproval(
    messageId: string,
    decision: ChatApprovalDecision,
    activeConversationId: string,
    sessionVersion: number
  ) {
    const approvalResponse = await resolveChatApproval(activeConversationId, decision);
    if (sessionVersion !== sessionVersionRef.current) return;
    hasPendingApprovalRef.current = false;
    setHasPendingApproval(false);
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
    if (routeConversationIdRef.current === null) onConversationCreated?.(activeConversationId);
  }

  async function refreshAfterApprovalConflict(
    messageId: string,
    activeConversationId: string,
    sessionVersion: number
  ) {
    try {
      const conversation = await getConversation(activeConversationId);
      if (sessionVersion !== sessionVersionRef.current) return;
      const snapshot = conversationSnapshotFromDetail(conversation);
      setMessages(snapshot.messages);
      hasPendingApprovalRef.current = snapshot.hasPendingApproval;
      setHasPendingApproval(snapshot.hasPendingApproval);
      loadedConversationIdRef.current = activeConversationId;
      activeConversationIdRef.current = activeConversationId;
      setNotice("approvalConflict");
      if (routeConversationIdRef.current === null) onConversationCreated?.(activeConversationId);
    } catch {
      if (sessionVersion !== sessionVersionRef.current) return;
      updatePendingApproval(setMessages, messageId, { status: "blocked", error: "refreshFailed" });
    }
  }

  async function showApprovalFailure(
    error: unknown,
    messageId: string,
    activeConversationId: string,
    sessionVersion: number
  ) {
    if (sessionVersion !== sessionVersionRef.current) return;
    if (error instanceof ApiError && error.status === 409) {
      await refreshAfterApprovalConflict(messageId, activeConversationId, sessionVersion);
    } else if (error instanceof ApiError && error.status === 404) {
      updatePendingApproval(setMessages, messageId, { status: "blocked", error: "notFound" });
    } else {
      updatePendingApproval(setMessages, messageId, { status: "pending", error: "failed" });
    }
  }

  async function resolveApproval(messageId: string, decision: ChatApprovalDecision) {
    if (resolvingApprovalRef.current) return;
    const approvalMessage = messages.find((message) => message.id === messageId);
    const activeConversationId = activeConversationIdRef.current;
    if (!approvalMessage?.approval || !activeConversationId) {
      setNotice("sendFailed");
      return;
    }
    if (decision === "approve" && approvalMessage.approval.tool !== "create_it_ticket") {
      setNotice("sendFailed");
      return;
    }

    const sessionVersion = sessionVersionRef.current;
    resolvingApprovalRef.current = true;
    setNotice(null);
    updatePendingApproval(setMessages, messageId, {
      status: "resolving",
      decision,
      error: undefined,
    });
    try {
      await submitApproval(messageId, decision, activeConversationId, sessionVersion);
    } catch (error) {
      await showApprovalFailure(error, messageId, activeConversationId, sessionVersion);
    } finally {
      if (sessionVersion === sessionVersionRef.current) resolvingApprovalRef.current = false;
    }
  }

  return {
    messages,
    historyState,
    isStreaming,
    notice,
    approvalPending: hasPendingApproval,
    sendMessage,
    resolveApproval,
    prepareForDeletion,
    isConversationActive,
  };
}
