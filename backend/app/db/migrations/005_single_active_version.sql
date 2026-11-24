-- Migration 005 — ضمان نسخة Active واحدة لكل مستند (PRD قسم 7 + Tech-Stack قسم 3)
-- نفّذه مرة واحدة: Supabase Dashboard → SQL Editor → New query → الصق → Run
-- (آمن لو اتنفّذ تاني: الـdata fix idempotent، والـindex بـif not exists).
--
-- محتواه:
--   1) إصلاح البيانات: أي doc_id عنده أكتر من نسخة Active، الأحدث تحديثاً بس
--      تفضل Active والباقي يتحوّل Inactive (نفس القاعدة اللي التطبيق بيفرضها
--      وقت التفعيل، والنسخ القديمة بتفضل محفوظة في السجل مش بتتمسح).
--   2) القيد البنيوي: partial unique index على documents(doc_id) WHERE
--      status='active' — بيمنع وجود صفين Active لنفس المستند حتى لو حصل bug
--      في كود التطبيق أو حد عدّل في الداتابيز يدوي.
--
-- ملاحظة: الـindex بيتبني مش CONCURRENTLY (الجدول صغير ومفيش downtime) عشان
-- يقدر يتنفّذ جوه transaction واحدة زي ما بيحصل في اختبار
-- scripts/test_active_version_constraint.py.

-- ─── 1) إصلاح البيانات (الأحدث يفضل Active) ───────────────────────────────────
-- الترتيب (updated_at, version) عشان يبقى حاسم لو اتنين بنفس الـupdated_at.
update public.documents as d
set status = 'inactive',
    updated_at = now()
where d.status = 'active'
  and exists (
    select 1
    from public.documents as newer
    where newer.doc_id = d.doc_id
      and newer.status = 'active'
      and (newer.updated_at, newer.version) > (d.updated_at, d.version)
  );

-- ─── 2) القيد البنيوي ─────────────────────────────────────────────────────────
create unique index if not exists documents_doc_id_active_unique
  on public.documents (doc_id)
  where status = 'active';
