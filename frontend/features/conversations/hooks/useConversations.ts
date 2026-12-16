"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import {
  deleteConversation,
  listConversations,
  updateConversation,
} from "../api/conversations";
import {
  applyPinChange,
  mergeConversation,
  removeConversation,
} from "../lib/conversationList";
import { useChatStore } from "@/store/chatStore";

import type { ConversationSummary } from "../api/conversations";

export type PinError = "pinFailed" | "unpinFailed";

export function useConversations() {
  const conversationsVersion = useChatStore((state) => state.conversationsVersion);
  const [conversations, setConversations] = useState<ConversationSummary[] | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [pinError, setPinError] = useState<PinError | null>(null);
  const [busyPinIds, setBusyPinIds] = useState<ReadonlySet<string>>(new Set());
  const conversationsRef = useRef<ConversationSummary[] | null>(null);
  const pinBusyRef = useRef<Set<string>>(new Set());
  const loadRequestRef = useRef(0);

  const commitConversations = useCallback((next: ConversationSummary[] | null) => {
    conversationsRef.current = next;
    setConversations(next);
  }, []);

  useEffect(() => {
    let cancelled = false;
    const requestId = loadRequestRef.current + 1;
    loadRequestRef.current = requestId;
    listConversations()
      .then((result) => {
        if (cancelled || requestId !== loadRequestRef.current) return;
        commitConversations(result);
        setLoadFailed(false);
      })
      .catch(() => {
        if (cancelled || requestId !== loadRequestRef.current) return;
        setLoadFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, [conversationsVersion, commitConversations]);

  const markPinBusy = useCallback((conversationId: string, busy: boolean) => {
    if (busy) pinBusyRef.current.add(conversationId);
    else pinBusyRef.current.delete(conversationId);
    setBusyPinIds(new Set(pinBusyRef.current));
  }, []);

  const rename = useCallback(
    async (conversationId: string, title: string): Promise<void> => {
      const updated = await updateConversation(conversationId, { title });
      const current = conversationsRef.current;
      if (current) commitConversations(mergeConversation(current, updated));
    },
    [commitConversations]
  );

  const togglePin = useCallback(
    async (conversationId: string): Promise<void> => {
      if (pinBusyRef.current.has(conversationId)) return;
      const current = conversationsRef.current;
      const target = current?.find((conversation) => conversation.id === conversationId);
      if (!current || !target) return;

      const previousPinned = target.pinned === true;
      const nextPinned = !previousPinned;
      setPinError(null);
      markPinBusy(conversationId, true);
      commitConversations(applyPinChange(current, conversationId, nextPinned));
      try {
        const updated = await updateConversation(conversationId, { pinned: nextPinned });
        const latest = conversationsRef.current;
        if (latest) commitConversations(mergeConversation(latest, updated));
      } catch {
        const latest = conversationsRef.current;
        if (latest) commitConversations(applyPinChange(latest, conversationId, previousPinned));
        setPinError(nextPinned ? "pinFailed" : "unpinFailed");
      } finally {
        markPinBusy(conversationId, false);
      }
    },
    [commitConversations, markPinBusy]
  );

  const remove = useCallback(
    async (conversationId: string): Promise<void> => {
      await deleteConversation(conversationId);
      const current = conversationsRef.current;
      if (current) commitConversations(removeConversation(current, conversationId));
    },
    [commitConversations]
  );

  return {
    conversations,
    loadFailed,
    pinError,
    busyPinIds,
    rename,
    togglePin,
    remove,
  };
}
