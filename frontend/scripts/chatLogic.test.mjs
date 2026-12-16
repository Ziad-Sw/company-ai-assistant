import test from "node:test";
import assert from "node:assert/strict";

import { chatErrorKindFromMessage } from "../features/chat/lib/chatErrors.ts";
import {
  isFallbackModelAnswer,
  modelPreferenceKey,
  readStoredModel,
  resolveModelSelection,
  writeStoredModel,
} from "../features/chat/lib/modelPreference.ts";
import { groupSources } from "../features/chat/lib/sources.ts";

function source(overrides = {}) {
  return {
    chunk_id: "chunk-1",
    doc_id: "doc-1",
    doc_title: "Payment policies",
    version: "2026.1",
    section: { h2: "Overview" },
    similarity_score: 0.9,
    ...overrides,
  };
}

function memoryStorage(initial = {}) {
  const values = new Map(Object.entries(initial));
  return {
    getItem(key) {
      const value = values.get(key);
      return value === undefined ? null : value;
    },
    setItem(key, value) {
      values.set(key, String(value));
    },
  };
}

test("source chips group by document identity and version, not by chunk id", () => {
  const groups = groupSources([
    source({ chunk_id: "chunk-1", section: { h2: "Overview", h3: "Eligibility" } }),
    source({ chunk_id: "chunk-2", section: { h2: "Payout", h3: "Eligibility" } }),
    source({ chunk_id: "chunk-3", version: "2025.1", section: "Appendix" }),
    source({ chunk_id: "chunk-4", doc_id: "doc-2", doc_title: "Listings", section: ["Pricing"] }),
    source({
      chunk_id: "chunk-5",
      doc_id: "doc-2",
      doc_title: "Listings",
      section: { h1: "Pricing", nested: { h2: "Payment plans" } },
    }),
  ]);

  assert.equal(groups.length, 3);
  assert.deepEqual(groups[0], {
    key: JSON.stringify(["doc-1", "2026.1"]),
    docId: "doc-1",
    docTitle: "Payment policies",
    version: "2026.1",
    chunkCount: 2,
    sections: ["Overview", "Eligibility", "Payout"],
  });
  assert.deepEqual(groups[1], {
    key: JSON.stringify(["doc-1", "2025.1"]),
    docId: "doc-1",
    docTitle: "Payment policies",
    version: "2025.1",
    chunkCount: 1,
    sections: ["Appendix"],
  });
  assert.equal(groups[2].chunkCount, 2);
  assert.deepEqual(groups[2].sections, ["Pricing", "Payment plans"]);
});

test("source grouping handles missing sources and sections safely", () => {
  assert.deepEqual(groupSources(null), []);
  const [group] = groupSources([
    source({ section: null }),
    source({ chunk_id: "chunk-2", section: ["  ", 42] }),
  ]);

  assert.equal(group.chunkCount, 2);
  assert.deepEqual(group.sections, []);
});

test("model preference is stored per user and read back trimmed", () => {
  const storage = memoryStorage();

  assert.equal(modelPreferenceKey("user-a"), "company-ai-assistant:chat-model:v1:user-a");
  writeStoredModel("user-a", "model-b", storage);
  writeStoredModel("user-b", "model-c", storage);

  assert.equal(readStoredModel("user-a", storage), "model-b");
  assert.equal(readStoredModel("user-b", storage), "model-c");
  assert.equal(readStoredModel("user-c", storage), null);
  assert.equal(readStoredModel("user-a", memoryStorage({ [modelPreferenceKey("user-a")]: "  model-d  " })), "model-d");
});

test("model preference ignores missing users and survives unavailable storage", () => {
  const blocked = {
    getItem() {
      throw new Error("storage blocked");
    },
    setItem() {
      throw new Error("storage blocked");
    },
  };

  assert.equal(readStoredModel(null, memoryStorage()), null);
  assert.equal(readStoredModel("user-a", null), null);
  assert.equal(readStoredModel("user-a", blocked), null);
  assert.doesNotThrow(() => writeStoredModel(null, "model-a", memoryStorage()));
  assert.doesNotThrow(() => writeStoredModel("user-a", "model-a", null));
  assert.doesNotThrow(() => writeStoredModel("user-a", "   ", memoryStorage()));
  assert.doesNotThrow(() => writeStoredModel("user-a", "model-a", blocked));
});

test("model selection keeps a valid saved model and reports real fallbacks only", () => {
  const models = [{ id: "model-a" }, { id: "model-b" }];

  assert.deepEqual(resolveModelSelection(models, "model-b"), {
    selectedModel: "model-b",
    changed: false,
  });
  assert.deepEqual(resolveModelSelection(models, null), {
    selectedModel: "model-a",
    changed: false,
  });
  assert.deepEqual(resolveModelSelection(models, "model-gone"), {
    selectedModel: "model-a",
    changed: true,
  });
  assert.deepEqual(resolveModelSelection([], "model-gone"), {
    selectedModel: null,
    changed: false,
  });
});

test("stream errors map exact known backend messages and hide unknown technical copy", () => {
  assert.equal(
    chatErrorKindFromMessage("الموديل رجّع رد فاضي — جرّب تاني أو اختار موديل تاني."),
    "emptyAnswer"
  );
  assert.equal(
    chatErrorKindFromMessage("  الموديل مارجّعش رد — جرّب تاني أو اختار موديل تاني.\n"),
    "modelFailed"
  );
  assert.equal(
    chatErrorKindFromMessage("حصل خطأ في البحث في بيانات الشركة — جرّب تاني."),
    "retrievalFailed"
  );
  assert.equal(chatErrorKindFromMessage("Invalid API key from upstream provider"), "generic");
  assert.equal(chatErrorKindFromMessage("الموديل رجّع رد فاضي"), "generic");
  assert.equal(chatErrorKindFromMessage(""), "generic");
});

test("stream error codes take precedence with legacy message fallback", () => {
  const emptyMessage = "الموديل رجّع رد فاضي — جرّب تاني أو اختار موديل تاني.";
  const modelMessage = "الموديل مارجّعش رد — جرّب تاني أو اختار موديل تاني.";

  assert.equal(chatErrorKindFromMessage("any text", "rate_limited"), "rateLimited");
  assert.equal(chatErrorKindFromMessage("any text", "model_failed"), "modelFailed");
  assert.equal(chatErrorKindFromMessage("any text", "empty_answer"), "emptyAnswer");
  assert.equal(chatErrorKindFromMessage("any text", "retrieval_failed"), "retrievalFailed");
  assert.equal(chatErrorKindFromMessage("any text", "internal_error"), "generic");
  assert.equal(chatErrorKindFromMessage(emptyMessage, "rate_limited"), "rateLimited");
  assert.equal(chatErrorKindFromMessage(modelMessage, "future_code"), "modelFailed");
  assert.equal(chatErrorKindFromMessage(emptyMessage, "future_code"), "emptyAnswer");
  assert.equal(chatErrorKindFromMessage(modelMessage, ""), "modelFailed");
  assert.equal(chatErrorKindFromMessage("technical text", "future_code"), "generic");
});

test("fallback model notice only appears for a different known answering model", () => {
  assert.equal(isFallbackModelAnswer("model-a", "model-b"), true);
  assert.equal(isFallbackModelAnswer("model-a", "model-a"), false);
  assert.equal(isFallbackModelAnswer("model-a", undefined), false);
  assert.equal(isFallbackModelAnswer("model-a", ""), false);
  assert.equal(isFallbackModelAnswer(null, "model-b"), false);
});
