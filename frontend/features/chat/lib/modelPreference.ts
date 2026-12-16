const STORAGE_PREFIX = "company-ai-assistant:chat-model:v1";

export type ModelPreferenceStorage = Pick<Storage, "getItem" | "setItem">;

export type ModelSelection = {
  selectedModel: string | null;
  changed: boolean;
};

export function modelPreferenceKey(userId: string): string {
  return `${STORAGE_PREFIX}:${userId}`;
}

function browserStorage(): ModelPreferenceStorage | null {
  try {
    if (typeof window === "undefined") return null;
    return window.localStorage;
  } catch {
    return null;
  }
}

/** Per-user model preference; unavailable storage degrades to in-memory selection. */
export function readStoredModel(
  userId: string | null,
  storage: ModelPreferenceStorage | null = browserStorage()
): string | null {
  if (userId === null || storage === null) return null;
  try {
    const stored = storage.getItem(modelPreferenceKey(userId))?.trim();
    return stored && stored.length > 0 ? stored : null;
  } catch {
    return null;
  }
}

export function writeStoredModel(
  userId: string | null,
  modelId: string,
  storage: ModelPreferenceStorage | null = browserStorage()
): void {
  if (userId === null || storage === null || modelId.trim().length === 0) return;
  try {
    storage.setItem(modelPreferenceKey(userId), modelId);
  } catch {
    // Storage can be blocked (private mode/policy); the current choice still works in memory.
  }
}

export function resolveModelSelection(
  models: readonly { id: string }[],
  storedModel: string | null
): ModelSelection {
  const fallbackModel = models[0]?.id ?? null;
  if (storedModel !== null && models.some((model) => model.id === storedModel)) {
    return { selectedModel: storedModel, changed: false };
  }
  return {
    selectedModel: fallbackModel,
    changed: storedModel !== null && fallbackModel !== null && storedModel !== fallbackModel,
  };
}

/** True only when the live answer identifies a different model than the one requested. */
export function isFallbackModelAnswer(
  requestedModel: string | null,
  answeredModel: string | undefined
): boolean {
  return (
    requestedModel !== null &&
    answeredModel !== undefined &&
    answeredModel.length > 0 &&
    answeredModel !== requestedModel
  );
}
