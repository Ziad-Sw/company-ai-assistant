-- Migration 006 — Phase 2: HITL tool + it_tickets (query rewriting + approval gate)
-- نفّذه مرة واحدة: Supabase Dashboard → SQL Editor → New query → الصق → Run
-- (آمن لو اتنفّذ تاني: create table if not exists / drop constraint if exists / add بنفس الاسم).
--
-- محتواه:
--   1) جدول it_tickets — أول tool محتاج موافقة بشرية (create_it_ticket).
--      (id, employee_id, subject, description, created_at) — mock بسيط، مش متصل
--      بأي نظام خارجي. الـtool بيكتب الصف + سطر الـaudit في transaction واحدة.
--   2) توسيع CHECK على audit_logs.action بـ'create_it_ticket' (اسم صريح، مش
--      إعادة استخدام action تاني).
--   3) توسيع CHECK على audit_logs.target_type بـ'it_ticket' — الـtarget_id هو id
--      التذكرة (من غير FK زي باقي الـaudit، عشان السجل يفضل حتى لو التذكرة اتمسحت).
--   4) RLS: الموظف يقرا تذاكره بس؛ مفيش INSERT/UPDATE/DELETE لأي دور
--      authenticated — الكتابة من الـbackend (postgres) بس، زي messages.

-- ─── 1) it_tickets ────────────────────────────────────────────────────────────
create table if not exists public.it_tickets (
  id uuid primary key default gen_random_uuid(),
  employee_id uuid not null references public.profiles(id) on delete cascade,
  subject text not null,
  description text not null,
  created_at timestamptz not null default now()
);

create index if not exists idx_it_tickets_employee_id on public.it_tickets(employee_id);

-- ─── 2) audit_logs.action += create_it_ticket ────────────────────────────────
alter table public.audit_logs drop constraint if exists audit_logs_action_check;
alter table public.audit_logs add constraint audit_logs_action_check
  check (action in (
    'upload', 'edit', 'replace', 'deactivate', 'activate',
    'delete', 'reprocess',
    'add_employee', 'edit_employee', 'reset_password', 'delete_employee',
    'create_it_ticket'
  ));

-- ─── 3) audit_logs.target_type += it_ticket ──────────────────────────────────
alter table public.audit_logs drop constraint if exists audit_logs_target_type_check;
alter table public.audit_logs add constraint audit_logs_target_type_check
  check (target_type in ('document', 'employee', 'it_ticket'));

-- ─── 4) RLS ──────────────────────────────────────────────────────────────────
alter table public.it_tickets enable row level security;

drop policy if exists it_tickets_select_owner on public.it_tickets;
create policy it_tickets_select_owner on public.it_tickets
  for select to authenticated
  using (employee_id = auth.uid());
