-- Migration 004 — Backend: دورة حياة الموظفين (Tech-Stack.md قسم 3 + PRD 10.6)
-- نفّذه مرة واحدة: Supabase Dashboard → SQL Editor → New query → الصق → Run
-- (آمن لو اتنفّذ تاني: كل الـstatements idempotent — drop if exists / add بنفس الاسم).
--
-- محتواه:
--   1) FKs للـprofiles بقت ON DELETE SET NULL عشان حذف موظف مايكسرش:
--      - audit_logs.actor_id: السجل اللي عمله الموظف يفضل موجود باسم actor=NULL.
--      - documents.uploaded_by: المستند يفضل موجود بـ"مرفوع بواسطة" فاضي.
--   2) توسيع CHECK على audit_logs.action لعمليات الموظفين الجديدة
--      (edit_employee / reset_password / delete_employee) — PRD 10.6-و.
--   3) conversations.user_id **بيفضل ON DELETE CASCADE** زي ما هو عمداً:
--      الـPRD بيضمن بقاء الـaudit trail بس، مش تاريخ محادثات الموظف المحذوف.

-- ─── 1) FKs → ON DELETE SET NULL ──────────────────────────────────────────────
alter table public.audit_logs drop constraint if exists audit_logs_actor_id_fkey;
alter table public.audit_logs add constraint audit_logs_actor_id_fkey
  foreign key (actor_id) references public.profiles(id) on delete set null;

alter table public.documents drop constraint if exists documents_uploaded_by_fkey;
alter table public.documents add constraint documents_uploaded_by_fkey
  foreign key (uploaded_by) references public.profiles(id) on delete set null;

-- ─── 2) actions الموظفين الجديدة على audit_logs ────────────────────────────────
alter table public.audit_logs drop constraint if exists audit_logs_action_check;
alter table public.audit_logs add constraint audit_logs_action_check
  check (action in (
    'upload', 'edit', 'replace', 'deactivate', 'activate',
    'delete', 'reprocess',
    'add_employee', 'edit_employee', 'reset_password', 'delete_employee'
  ));
