"use client";

import { useEffect, useState } from "react";

import { useAuthStore } from "@/store/authStore";
import { useChatStore } from "@/store/chatStore";

import { listModels } from "../api/models";
import { readStoredModel, resolveModelSelection, writeStoredModel } from "../lib/modelPreference";

import type { ChatModel } from "../api/models";
import type { ModelSelection } from "../lib/modelPreference";

function selectionFor(
  models: ChatModel[],
  preferredModel: string | null,
  userId: string | null
): ModelSelection {
  const selection = resolveModelSelection(models, preferredModel);
  if (selection.changed && selection.selectedModel !== null) {
    writeStoredModel(userId, selection.selectedModel);
  }
  return selection;
}

/**
 * حالة اختيار الموديل (PRD 10.4): القائمة من GET /models، والاختيار في
 * الـchatStore. التفضيل بيتخزن لكل مستخدم في localStorage ويرجع تلقائياً لو
 * لسه متاح؛ لو اختفى من القائمة المجانية بنرجّع أول موديل متاح ونبلّغ المستخدم.
 * `reload` للـ422 بتاع /chat (الموديل باظ قبل الإرسال).
 */
export function useModels() {
  const selectedModel = useChatStore((state) => state.selectedModel);
  const storeSetSelectedModel = useChatStore((state) => state.setSelectedModel);
  const userId = useAuthStore((state) => state.session?.userId ?? null);
  const [models, setModels] = useState<ChatModel[] | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [modelChanged, setModelChanged] = useState(false);

  useEffect(() => {
    let cancelled = false;
    listModels()
      .then((result) => {
        if (cancelled) return;
        setModels(result);
        setLoadFailed(false);
        const selection = selectionFor(result, readStoredModel(userId), userId);
        storeSetSelectedModel(selection.selectedModel);
        setModelChanged(selection.changed);
      })
      .catch(() => {
        if (!cancelled) setLoadFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, [userId, storeSetSelectedModel]);

  function setSelectedModel(modelId: string) {
    storeSetSelectedModel(modelId);
    writeStoredModel(userId, modelId);
    setModelChanged(false);
  }

  /** إعادة جلب القائمة — بنستخدمها لما /chat يرفض الموديل المختار (422). */
  async function reload(): Promise<ChatModel[]> {
    const result = await listModels();
    setModels(result);
    setLoadFailed(false);
    const currentModel = useChatStore.getState().selectedModel ?? readStoredModel(userId);
    const selection = selectionFor(result, currentModel, userId);
    storeSetSelectedModel(selection.selectedModel);
    setModelChanged(false);
    return result;
  }

  return {
    models,
    loadFailed,
    selectedModel,
    setSelectedModel,
    modelChanged,
    reload,
  };
}
