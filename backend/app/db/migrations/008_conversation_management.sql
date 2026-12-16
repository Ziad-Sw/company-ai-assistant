-- Migration 008 — Conversation management: rename, pin/unpin, hard delete
-- نفّذه مرة واحدة: Supabase Dashboard → SQL Editor → New query → الصق → Run
-- (آمن لو اتنفّذ تاني: add column if not exists / create index if not exists).
--
-- محتواه:
--   1) conversations.pinned_at (nullable timestamptz) — pin = now()، unpin = NULL.
--      ترتيب القائمة: pinned_at DESC NULLS LAST, created_at DESC (المثبّتة الأول
--      والأحدث تثبيتاً أولاً).
--   2) index للقائمة المرتبة لكل موظف.
--   3) RLS: مفيش تغيير في الـpolicies. conversations_select_owner و
--      conversations_update_owner بيغطوا العمود الجديد تلقائياً (row-level مش
--      column-level)، والـbackend بيدخل بـpostgres (BYPASSRLS). الحذف النهائي
--      backend-only عن قصد — مفيش policy DELETE لـauthenticated، لأن cascade
--      على messages كان هيدّي العميل المباشر حذف رسايل خارج نطاق الـmessages
--      policies.

alter table public.conversations
  add column if not exists pinned_at timestamptz;

create index if not exists idx_conversations_user_list
  on public.conversations (user_id, pinned_at desc nulls last, created_at desc);
