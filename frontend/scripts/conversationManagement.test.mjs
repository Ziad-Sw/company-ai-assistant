import test from "node:test";
import assert from "node:assert/strict";

import {
  CONVERSATION_TITLE_MAX_CHARS,
  applyPinChange,
  classifyRenameError,
  deletionEffect,
  groupConversations,
  mergeConversation,
  removeConversation,
  validateConversationTitle,
} from "../features/conversations/lib/conversationList.ts";

function conversation(id, overrides = {}) {
  return {
    id,
    title: `Chat ${id}`,
    created_at: "2026-12-16T10:00:00Z",
    pinned: false,
    ...overrides,
  };
}

test("groupConversations keeps pinned first and preserves backend order within each group", () => {
  const list = [
    conversation("pin-new", { pinned: true, created_at: "2026-12-16T09:00:00Z" }),
    conversation("pin-old", { pinned: true, created_at: "2026-12-15T09:00:00Z" }),
    conversation("regular-new", { created_at: "2026-12-16T12:00:00Z" }),
    conversation("regular-old", { created_at: "2026-12-14T12:00:00Z" }),
  ];

  const groups = groupConversations(list);

  assert.deepEqual(
    groups.pinned.map((item) => item.id),
    ["pin-new", "pin-old"]
  );
  assert.deepEqual(
    groups.regular.map((item) => item.id),
    ["regular-new", "regular-old"]
  );
});

test("pinning optimistically moves the conversation to the top of the pinned group", () => {
  const list = [
    conversation("pin-a", { pinned: true }),
    conversation("regular-a", { created_at: "2026-12-16T11:00:00Z" }),
    conversation("regular-b", { created_at: "2026-12-16T10:00:00Z" }),
  ];

  const next = applyPinChange(list, "regular-b", true);

  assert.deepEqual(
    next.map((item) => [item.id, item.pinned]),
    [
      ["regular-b", true],
      ["pin-a", true],
      ["regular-a", false],
    ]
  );
});

test("unpinning restores the conversation into created_at DESC order among regular chats", () => {
  const list = [
    conversation("pin-new", { pinned: true, created_at: "2026-12-16T09:00:00Z" }),
    conversation("pin-mid", { pinned: true, created_at: "2026-12-16T11:00:00Z" }),
    conversation("regular-new", { created_at: "2026-12-16T12:00:00Z" }),
    conversation("regular-old", { created_at: "2026-12-16T10:00:00Z" }),
  ];

  const afterPin = applyPinChange(list, "regular-old", true);
  const rolledBack = applyPinChange(afterPin, "regular-old", false);

  assert.deepEqual(
    rolledBack.map((item) => item.id),
    ["pin-new", "pin-mid", "regular-new", "regular-old"]
  );
});

test("regular conversations tie-break by id descending when created_at matches", () => {
  const list = [conversation("pin", { pinned: true }), conversation("a"), conversation("c"), conversation("b")];

  const next = applyPinChange(list, "c", true);
  const restored = applyPinChange(next, "c", false);

  assert.deepEqual(
    restored.map((item) => item.id),
    ["pin", "c", "b", "a"]
  );
});

test("mergeConversation updates fields in place and repositions only when pinned changed", () => {
  const list = [
    conversation("pin", { pinned: true }),
    conversation("regular-new", { created_at: "2026-12-16T12:00:00Z" }),
    conversation("regular-old", { created_at: "2026-12-16T10:00:00Z" }),
  ];

  const renamed = mergeConversation(list, {
    ...list[2],
    title: "Renamed",
  });
  assert.deepEqual(
    renamed.map((item) => item.id),
    ["pin", "regular-new", "regular-old"]
  );
  assert.equal(renamed[2].title, "Renamed");

  const pinned = mergeConversation(list, {
    ...list[2],
    pinned: true,
  });
  assert.deepEqual(
    pinned.map((item) => item.id),
    ["regular-old", "pin", "regular-new"]
  );
  assert.equal(pinned[0].pinned, true);
});

test("removeConversation drops only the deleted conversation", () => {
  const list = [conversation("a"), conversation("b"), conversation("c")];

  assert.deepEqual(
    removeConversation(list, "b").map((item) => item.id),
    ["a", "c"]
  );
});

test("deletionEffect resets and navigates only when the open conversation is deleted", () => {
  assert.deepEqual(deletionEffect("open-id", "open-id"), {
    resetSession: true,
    goToNewChat: true,
  });
  assert.deepEqual(deletionEffect("open-id", "other-id"), {
    resetSession: false,
    goToNewChat: false,
  });
  assert.deepEqual(deletionEffect(null, "open-id"), {
    resetSession: false,
    goToNewChat: false,
  });
});

test("validateConversationTitle trims and enforces non-empty titles up to 200 characters", () => {
  assert.deepEqual(validateConversationTitle("  Payment plans  "), {
    ok: true,
    title: "Payment plans",
  });
  assert.deepEqual(validateConversationTitle("   "), { ok: false, error: "empty" });

  const maxTitle = "a".repeat(CONVERSATION_TITLE_MAX_CHARS);
  assert.deepEqual(validateConversationTitle(maxTitle), { ok: true, title: maxTitle });
  assert.deepEqual(validateConversationTitle(`${maxTitle}a`), {
    ok: false,
    error: "tooLong",
  });
});

test("validateConversationTitle counts code points like the backend, not UTF-16 units", () => {
  const emojiTitle = "🏠".repeat(CONVERSATION_TITLE_MAX_CHARS);
  assert.equal(emojiTitle.length, CONVERSATION_TITLE_MAX_CHARS * 2);
  assert.deepEqual(validateConversationTitle(emojiTitle), {
    ok: true,
    title: emojiTitle,
  });
  assert.deepEqual(validateConversationTitle(`${emojiTitle}🏠`), {
    ok: false,
    error: "tooLong",
  });
});

test("classifyRenameError maps network, validation, not-found, and server failures distinctly", () => {
  assert.equal(classifyRenameError(null), "network");
  assert.equal(classifyRenameError(404), "notFound");
  assert.equal(classifyRenameError(422), "validation");
  assert.equal(classifyRenameError(500), "failed");
  assert.equal(classifyRenameError(403), "failed");
});
