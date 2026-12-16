"use client";

import { ChatPanel } from "@/features/chat/components/ChatPanel";

/**
 * محادثة قديمة مفتوحة من الـsidebar — الـhistory بيتجاب من GET
 * /conversations/{id} (بيأكد الملكية على الـbackend)، وكمّل رسايل live
 * بنفس الـflow بتاع المحادثة الجديدة.
 */
export default function ConversationPage() {
  return <ChatPanel />;
}
