import test from "node:test";
import assert from "node:assert/strict";

import { conversationIdFromChatPath } from "../features/chat/lib/chatRoute.ts";
import { conversationSnapshotFromDetail } from "../features/chat/lib/conversationHistory.ts";

function detail(overrides = {}) {
  return {
    id: "conversation-1",
    title: "Test conversation",
    created_at: "2026-12-16T10:00:00Z",
    messages: [],
    pending_approval: null,
    has_pending_approval: false,
    last_turn_incomplete: false,
    ...overrides,
  };
}

test("a user-only conversation is not treated as pending approval when the backend says it is not", () => {
  const snapshot = conversationSnapshotFromDetail(
    detail({
      messages: [
        {
          id: "message-1",
          role: "user",
          content: "My laptop will not connect",
          sources: [],
          created_at: "2026-12-16T10:00:00Z",
        },
      ],
    })
  );

  assert.equal(snapshot.messages.length, 1);
  assert.equal(snapshot.messages[0].approval, undefined);
  assert.equal(snapshot.hasPendingApproval, false);
  assert.equal(snapshot.lastTurnIncomplete, false);
});

test("backend pending approval details render as a reviewable pending ticket prompt", () => {
  const snapshot = conversationSnapshotFromDetail(
    detail({
      messages: [
        {
          id: "message-1",
          role: "user",
          content: "I need an IT ticket",
          sources: [],
          created_at: "2026-12-16T10:00:00Z",
        },
      ],
      pending_approval: {
        tool: "create_it_ticket",
        arguments: { subject: "Laptop network", description: "Wi-Fi does not connect" },
      },
      has_pending_approval: true,
    })
  );

  const approvalMessage = snapshot.messages.at(-1);
  assert.deepEqual(approvalMessage.approval, {
    tool: "create_it_ticket",
    arguments: { subject: "Laptop network", description: "Wi-Fi does not connect" },
    status: "pending",
  });
  assert.equal(snapshot.hasPendingApproval, true);
  assert.equal(snapshot.lastTurnIncomplete, false);
});

test("a pending flag without details still locks the chat with a cancelable fallback prompt", () => {
  const snapshot = conversationSnapshotFromDetail(
    detail({
      messages: [
        {
          id: "message-1",
          role: "user",
          content: "I need an IT ticket",
          sources: [],
          created_at: "2026-12-16T10:00:00Z",
        },
      ],
      has_pending_approval: true,
    })
  );

  assert.deepEqual(snapshot.messages.at(-1).approval, {
    tool: "unknown",
    arguments: {},
    status: "pending",
  });
  assert.equal(snapshot.hasPendingApproval, true);
});

test("backend incomplete-turn flag is surfaced without inventing an approval prompt", () => {
  const snapshot = conversationSnapshotFromDetail(
    detail({
      messages: [
        {
          id: "message-1",
          role: "user",
          content: "Hello",
          sources: [],
          created_at: "2026-12-16T10:00:00Z",
        },
      ],
      last_turn_incomplete: true,
    })
  );

  assert.equal(snapshot.messages.length, 1);
  assert.equal(snapshot.messages[0].approval, undefined);
  assert.equal(snapshot.hasPendingApproval, false);
  assert.equal(snapshot.lastTurnIncomplete, true);
});

test("chat path parsing distinguishes new chat from an existing conversation", () => {
  assert.equal(conversationIdFromChatPath("/chat"), null);
  assert.equal(conversationIdFromChatPath("/chat/"), null);
  assert.equal(conversationIdFromChatPath("/chat/conversation-1"), "conversation-1");
  assert.equal(conversationIdFromChatPath("/chat/conversation-1/"), "conversation-1");
  assert.equal(conversationIdFromChatPath("/admin/documents"), null);
});
