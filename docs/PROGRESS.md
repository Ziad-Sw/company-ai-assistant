# Progress — Completed Features — Company AI Assistant

> ملخص الميزات المكتملة فقط، بدون سجل زمني أو ملاحظات تنفيذ. آخر تحديث: 2026-11-23.

---

## Backend — المصادقة والصلاحيات

- **JWT verification لـSupabase:** التحقق من التوقيع والانتهاء عبر JWKS (مع cache) وfallback لـHS256، ورفض `aud != "authenticated"`؛ `user_id` من الـ`sub` الموقّع فقط، و`role`/`full_name` من `profiles` على السيرفر.
- **`GET /me`** محمي بيرجع `{user_id, role, full_name}`، و`require_admin` لحماية الـendpoints الإدارية.
- **RLS على الداتابيز الحقيقية** (migration 002): policies على profiles/documents/chunks/conversations/messages/eval_runs، مع `get_my_role()` SECURITY DEFINER لمنع recursion، ورفض الـanon key كـnegative control.
- **إزالة المسار المؤقت:** `role` و`user_id` اتشالوا من الـrequest، والـauth بيحصل قبل أي فحص في `/chat` و`/conversations`.

## Backend — RAG والاسترجاع

- **Permission-aware retrieval:** فحص صلاحية deterministic، ثم query embedding، ثم بحث cosine بـpgvector مفلتر بالـcategory، مع `RetrievedChunk` و`PermissionDeniedError`.
- **حد صلة 0.60 على top-1:** النتيجة الأقل من الحد بتتعامل كـ"مفيش نتائج" — رد جاهز من غير LLM و`status=active` فلترة للمستندات.
- **Ingestion idempotent:** مسح الـchunks القديمة وإعادة كتابتها بعد نجاح حساب الـembeddings (بدل التكرار).
- **استخراج موحّد لكل الصيغ:** `.md` + `.pdf` (pypdf) + `.docx` (python-docx، بالفقرات والجداول) + `.txt`، بأخطاء عربية واضحة.
- **تطبيع أسماء المتصفح + auto-replace:** «Course (3)» = «Course»، والرفع المكرر بينشئ نسخة جديدة بنفس `doc_id` والقديمة `inactive`.
- **حل تضارب النسخ:** `deactivate_other_versions` بتمنع أكثر من نسخة active لنفس المستند في الـretrieval.

## Backend — الـAPI

- **`POST /chat` (SSE):** أحداث `token` / `done` / `denied` / `error`، حفظ الرسائل والمصادر، و`X-Conversation-Id` في الـheader.
- **`GET /conversations` و`/{id}`:** المحادثات والرسايل بالترتيب، بفحص ownership (404 موحد).
- **`GET /models`:** الموديلات المجانية النصية فقط، مع cache 5 دقائق.
- **إدارة المستندات (9 endpoints):** list/search/filter، get، upload، patch category/status، replace، reprocess، delete، versions، audit — مع `audit_logs`، منع التعديل أثناء processing، حد 20MB، ومنع النسخ المكررة.
- **إدارة الموظفين (5 endpoints):** قائمة الموظفين مع إيميلاتهم من `auth.users` وفلترة role/بحث نصي، إضافة موظف بإيميل مولّد تلقائياً من الاسم الإنجليزي (ولاحقة رقمية عند التكرار) وباسورد مؤقت ترجع مرة واحدة، تعديل الاسم/role (الإيميل مش بيتغيّر)، reset password، وحذف نهائي — مع `audit_logs` (add/edit_employee/reset_password/delete_employee)، رفض الأسماء غير الإنجليزية (400)، وcompensating delete.
- **Guard آخر Admin deterministic:** كل تعديل role/حذف لموظف بياخد `pg_advisory_xact_lock` ويفحص عدد الـadmins في نفس الـtransaction — ممنوع تصفير الـadmins (409) حتى مع طلبات متوازية، والـaudit بيتكتب atomic مع العملية.

## Backend — الـAgent

- **LangGraph بـ5 nodes:** `load_history → decide_category → check_permission → retrieve → respond` بمخرجين شرطيين (denied / not-found).
- **توجيه category بـLLM مع allowlist:** أي فشل أو رد غير معروف → fallback آمن (scope الـrole كامل)، وفحص الصلاحية كود deterministic.
- **Memory:** آخر 10 رسايل من جدول `messages` لتغذية التوجيه والإجابة.
- **حفظ الرفض:** رسالة المستخدم + نص الرفض بـ`sources=[]` مع `X-Conversation-Id`.
- **إصلاح الرد الفاضي:** سقف 4096 tokens للإجابة + retry واحد عند stream فاضي.

## Frontend

- **المصادقة:** صفحة `/login` ثنائية اللغة، Supabase session + silent refresh، `authStore`، `apiFetch` بـBearer وredirect-on-401، و`RequireAuth`/`RequireAdmin`.
- **واجهة الشات:** streaming، bubbles حسب Design-System، مؤشر انتظار، badges المصادر، رفض الصلاحية، اختيار الموديل (dropdown كامل الكيبورد)، history، محادثة جديدة، input 4000 حرف مع IME، وفشل الموديل بـ422 مع إعادة الاختيار.
- **Sidebar + AppShell:** sidebar مشترك 280px + drawer للموبايل، طي/فتح، قايمة المحادثات، هوية الموظف، تسجيل خروج، وتفضيلات (theme/language) في الفوتر.
- **عارض Markdown آمن:** react-markdown + GFM، من غير HTML خام ولا صور، وlinks بـ`noopener noreferrer`.
- **Dark mode يدوي:** class-based، `ThemeToggle`، وinline script قبل أول paint لمنع الوميض.
- **مبدّل اللغة:** en/ar مع تحديث المسار بـ`replace` و`dir` تلقائي.
- **صفحة إدارة المستندات:** جدول/filters/search، رفع واستبدال، تاريخ الإصدارات، audit log، status badges، وpolling للمعالجة.
- **صفحة إدارة الموظفين:** جدول + فلترة بالدور + بحث بالاسم/الإيميل (debounce)، إضافة موظف مع تحقق الاسم الإنجليزي، تعديل الاسم/الدور (الإيميل ثابت)، ومودال الكريدنشيالز مرة واحدة مع النسخ.

## البيانات والبنية

- **Seed idempotent للحسابات التجريبية:** admin/sales/hr في `auth.users` + `profiles`.
- **Migrations:** 001 (`messages.sources`)، 002 (RLS)، 003 (`audit_logs` + حالات المستندات + bucket خاص 20MB + policies)، 004 (`audit_logs.actor_id`/`documents.uploaded_by` → `ON DELETE SET NULL` + عمليات الموظفين في `audit_logs.action`).
- **اعتماديات مثبتة:** إصدارات pypdf/python-docx/pdf/docx/frontmatter/splitters وreact-markdown/remark-gfm مسجلة في ملفات المتطلبات.

---

**ملاحظة تحقق:** صفحات الإدارة والشات متحققة statically (lint + types + build) واختبارات الـbackend التشغيلية عدّت على Supabase الحقيقية؛ الـwalkthrough البصري النهائي على المستخدم.
