-- Migration 007 — LangGraph durable checkpointer (HITL interrupt يفضل بعد restart)
-- نفّذه مرة واحدة: Supabase Dashboard → SQL Editor → New query → الصق → Run
-- (آمن لو اتنفّذ تاني: if not exists / on conflict do nothing).
--
-- ليه: الـHITL interrupt في LangGraph محتاج checkpointer عشان /approve يلاقي
-- الحالة المعلّقة. الـMemorySaver كان in-process، فأي restart/redeploy/worker
-- تاني كان بيضيّع الـpending (409). الـtables دي هي الـschema الرسمي بتاع
-- langgraph-checkpoint-postgres 3.2.1 (AsyncPostgresSaver.MIGRATIONS) — منسوخ
-- هنا عشان يبقى migration مراجَعة، مش الـlibrary يعمل create tables لوحده.
--
-- ملاحظات:
--   1) الـlibrary بيستخدم CREATE INDEX CONCURRENTLY في migrations 6/7/8، لكن
--      CONCURRENTLY مايشتغلش جوه transaction الـSQL Editor. الجداول هنا جديدة
--      وفاضية، فـCREATE INDEX العادي مكافئ وآمن. الأسماء/الأعمدة مطابقة عشان
--      saver.setup() (لو اتنادى مستقبلاً) يلاقيها موجودة.
--   2) بنسجّل v=0..9 في checkpoint_migrations، فـsetup() بيبقى no-op — الـschema
--      مصدرها الملف ده، مش auto-create.
--   3) أمان: الجداول في schema public (PostgREST بيعرّضها لـanon/authenticated).
--      بنفعّل RLS من غير أي policy = منع كامل لغير الـbackend؛ الـbackend بيدخل
--      بـrole postgres (BYPASSRLS) فبيشتغل عادي. الـcheckpoints فيها نص المحادثة
--      والـretrieved chunks، فماينفعش تتقرا من الـREST API.

-- ─── 0) checkpoint_migrations (version table بتاعة الـlibrary) ───────────────
create table if not exists public.checkpoint_migrations (
  v integer primary key
);

-- ─── 1) checkpoints ──────────────────────────────────────────────────────────
create table if not exists public.checkpoints (
  thread_id text not null,
  checkpoint_ns text not null default '',
  checkpoint_id text not null,
  parent_checkpoint_id text,
  type text,
  checkpoint jsonb not null,
  metadata jsonb not null default '{}',
  primary key (thread_id, checkpoint_ns, checkpoint_id)
);

-- ─── 2) checkpoint_blobs ─────────────────────────────────────────────────────
create table if not exists public.checkpoint_blobs (
  thread_id text not null,
  checkpoint_ns text not null default '',
  channel text not null,
  version text not null,
  type text not null,
  blob bytea,
  primary key (thread_id, checkpoint_ns, channel, version)
);

-- ─── 3) checkpoint_writes ────────────────────────────────────────────────────
create table if not exists public.checkpoint_writes (
  thread_id text not null,
  checkpoint_ns text not null default '',
  checkpoint_id text not null,
  task_id text not null,
  idx integer not null,
  channel text not null,
  type text,
  blob bytea not null,
  primary key (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
);

-- ─── 4) migrations 4..9 بتاعة الـlibrary ─────────────────────────────────────
alter table public.checkpoint_blobs alter column blob drop not null;

create index if not exists checkpoints_thread_id_idx on public.checkpoints(thread_id);
create index if not exists checkpoint_blobs_thread_id_idx on public.checkpoint_blobs(thread_id);
create index if not exists checkpoint_writes_thread_id_idx on public.checkpoint_writes(thread_id);

alter table public.checkpoint_writes add column if not exists task_path text not null default '';

-- سجّل كل النسخ كمتطبّقة (0..9) — ده اللي بيخلي setup() no-op.
insert into public.checkpoint_migrations (v)
values (0), (1), (2), (3), (4), (5), (6), (7), (8), (9)
on conflict (v) do nothing;

-- ─── 5) RLS: منع anon/authenticated من قراءة الـcheckpoints ──────────────────
alter table public.checkpoint_migrations enable row level security;
alter table public.checkpoints enable row level security;
alter table public.checkpoint_blobs enable row level security;
alter table public.checkpoint_writes enable row level security;
