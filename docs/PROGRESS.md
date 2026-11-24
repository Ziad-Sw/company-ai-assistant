# Progress — Completed Features — Company AI Assistant

> ملخص الميزات المكتملة فقط، بدون سجل زمني أو ملاحظات تنفيذ. آخر تحديث: 2026-11-24.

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
- **ضمان نسخة Active واحدة (`doc_id`):** `activate_document_version` بتعطّل كل النسخ التانية وتفعّل الجديدة في **transaction واحدة** (الترتيب مقصود: التعطيل الأول لأن الـpartial unique index بيتفحص مع كل statement)، وبتتنادى من مسار واحد مشترك (`_process_and_activate`) بيخدم الـingest والرفع الجديد والاستبدال وإعادة المعالجة، وكمان الـPATCH بتاع تفعيل نسخة من الـadmin. القيد البنيوي في `migrations/005_single_active_version.sql` (partial unique index على `documents(doc_id) WHERE status='active'`) — **اتنفّذ على Supabase (2026-11-24)، والتكرار اتصلح**.

## Backend — الـAPI

- **`POST /chat` (SSE):** أحداث `token` / `done` / `denied` / `error`، حفظ الرسائل والمصادر، و`X-Conversation-Id` في الـheader.
- **`GET /conversations` و`/{id}`:** المحادثات والرسايل بالترتيب، بفحص ownership (404 موحد).
- **`GET /models`:** الموديلات المجانية النصية فقط، مع cache 5 دقائق.
- **إدارة المستندات (9 endpoints):** list/search/filter، get، upload، patch category/status، replace، reprocess، delete، versions، audit — مع `audit_logs`، منع التعديل أثناء processing، حد 20MB، ومنع النسخ المكررة.
- **إدارة الموظفين (6 endpoints):** قائمة الموظفين مع إيميلاتهم من `auth.users` وفلترة role/بحث نصي، إضافة موظف بإيميل مولّد تلقائياً من الاسم الإنجليزي (ولاحقة رقمية عند التكرار) وباسورد مؤقت ترجع مرة واحدة، تعديل الاسم/role (الإيميل مش بيتغيّر)، reset password، حذف نهائي، وسجل عمليات لكل موظف (`GET /{id}/audit` — شغال حتى بعد حذفه) — مع `audit_logs` (add/edit_employee/reset_password/delete_employee)، رفض الأسماء غير الإنجليزية (400)، وcompensating delete.
- **توليد إيميل الموظف آمن:** النقط المتكررة/الطرفية الناتجة من المسافات والترقيم بتتنضّف (`Ahmed . Ali` → `ahmed.ali`)، والاسم اللي مالوش local-part أو أطول من 64 حرف بيترفض 400 برسالة محددة — قبل كده كان بيوصل لـSupabase كإيميل غير صالح فيرجع 502 مضلل. وكتابة `add_employee` بقت atomic مع إنشاء صف الـ`profile` في transaction واحدة.
- **Guard آخر Admin deterministic:** كل تعديل role/حذف لموظف بياخد `pg_advisory_xact_lock` ويفحص عدد الـadmins في نفس الـtransaction — ممنوع تصفير الـadmins (409) حتى مع طلبات متوازية، والـaudit بيتكتب atomic مع العملية.

## Backend — الـAgent

- **LangGraph بـ6 nodes:** `load_history → decide_category → check_permission → retrieve → self_check → respond` بتلات مخارج شرطية (denied / not-found من الـretrieval / not-found من الـself-check).
- **self-check بين الـretrieval والإجابة:** node بتسأل الـLLM «الـchunks دي فيها إجابة فعلية للسؤال؟» وبترد "مش لاقي" لو لأ — بدل ما الموديل يخترع إجابة من context مالوش علاقة. **بيشتغل بس في نطاق الشك** (top-1 بين 0.60 و0.70) عشان مايضاعفش استهلاك الـLLM quota: فوق 0.70 الثقة كافية، وتحت 0.60 الـretrieval أصلاً رد "مش لاقي". فشل النداء أو رد غير مفهوم = fail-open (بنكمّل للرد العادي ونسجّل في اللوج).
- **توجيه category بـLLM مع allowlist:** أي فشل أو رد غير معروف → fallback آمن (scope الـrole كامل)، وفحص الصلاحية كود deterministic.
- **Memory:** آخر 10 رسايل من جدول `messages` لتغذية التوجيه والإجابة.
- **حفظ الرفض:** رسالة المستخدم + نص الرفض بـ`sources=[]` مع `X-Conversation-Id`.
- **إصلاح الرد الفاضي:** سقف 4096 tokens للإجابة + retry واحد عند stream فاضي.

## التقييم (Evaluation)

- **Golden dataset:** `backend/eval/golden_dataset.json` — 34 سؤال (24 ليها إجابة، 8 بلا إجابة، 2 صلاحيات) مبني على المستندات الفعلية، بـ(role + category الصح + المستند والنسخة المتوقعين).
- **Harness مجاني:** `scripts/evaluate_retrieval.py` بيقيس hit@5 / MRR / precision@5 + رفض الأسئلة السلبية + فلترة الصلاحيات + نطاق الشك، بـGemini embeddings بس (صفر استهلاك من حد الـLLM اليومي).
- **Baseline (2026-11-24):** hit@5 = 24/24، MRR = 0.938، precision@5 = 0.883، اترفض 6/8 من الأسئلة السلبية، و2/2 لحالات الصلاحية (الأرقام بتتطبع من السكريبت نفسه في كل تشغيل).
- **فجوة كشفها القياس (اتصلحت في الكود، مستنية تطبيق الـmigration):** نسختين من `payment-policies` الاتنين Active، والنسخة القديمة (2025.1) كانت بترجع **قبل** الحالية في 3 أسئلة (مدة التقسيط، خصم الكاش، رسوم الحجز). السبب: مسارَي الـseed والرفع الجديد ماكانوش بيعطّلوا، ومفيش partial unique index. الـMRR (0.938 بدل 1.0) هو اللي كشفها — hit@5 كان 100% ومضلل. اتصلح في الكود (مسار تفعيل واحد + migration 005)، و005 اتنفّذ على الداتابيز — الأرقام بقت hit@5 24/24 وMRR 1.000 وprecision@5 1.000.

## Frontend

- **المصادقة:** صفحة `/login` ثنائية اللغة، Supabase session + silent refresh، `authStore`، `apiFetch` بـBearer وredirect-on-401، و`RequireAuth`/`RequireAdmin`.
- **واجهة الشات:** streaming، bubbles حسب Design-System، مؤشر انتظار، badges المصادر، رفض الصلاحية، اختيار الموديل (dropdown كامل الكيبورد)، history، محادثة جديدة، input 4000 حرف مع IME، وفشل الموديل بـ422 مع إعادة الاختيار.
- **Sidebar + AppShell:** sidebar مشترك 280px + drawer للموبايل، طي/فتح، قايمة المحادثات، هوية الموظف، تسجيل خروج، وتفضيلات (theme/language) في الفوتر.
- **عارض Markdown آمن:** react-markdown + GFM، من غير HTML خام ولا صور، وlinks بـ`noopener noreferrer`.
- **Dark mode يدوي:** class-based، `ThemeToggle`، وinline script قبل أول paint لمنع الوميض.
- **مبدّل اللغة:** en/ar مع تحديث المسار بـ`replace` و`dir` تلقائي.
- **صفحة إدارة المستندات:** جدول/filters/search، رفع واستبدال، تاريخ الإصدارات، audit log، status badges، وpolling للمعالجة.
- **صفحة إدارة الموظفين:** جدول + فلترة بالدور + بحث بالاسم/الإيميل (debounce)، إضافة موظف مع تحقق الاسم الإنجليزي، تعديل الاسم/الدور (الإيميل ثابت) مع تحذير عند سحب صلاحية الـadmin من حسابك انت، إعادة تعيين الباسورد (الباسورد الجديد بيظهر مرة واحدة)، حذف نهائي بتأكيد يعرض أثره ورفض آخر Admin كرسالة جوه المودال، سجل عمليات لكل موظف، ومودال الكريدنشيالز مرة واحدة مع النسخ.

## البيانات والبنية

- **Seed idempotent للحسابات التجريبية:** admin/sales/hr في `auth.users` + `profiles`.
- **Migrations:** 001 (`messages.sources`)، 002 (RLS)، 003 (`audit_logs` + حالات المستندات + bucket خاص 20MB + policies)، 004 (`audit_logs.actor_id`/`documents.uploaded_by` → `ON DELETE SET NULL` + عمليات الموظفين في `audit_logs.action`)، **005 (ضمان نسخة Active واحدة: إصلاح المكرر + partial unique index) — اتنفّذ على Supabase.**
- **اعتماديات مثبتة:** إصدارات pypdf/python-docx/pdf/docx/frontmatter/splitters وreact-markdown/remark-gfm مسجلة في ملفات المتطلبات.

---

**ملاحظة تحقق:** صفحات الإدارة والشات متحققة statically (lint + types + build) واختبارات الـbackend التشغيلية عدّت على Supabase الحقيقية؛ `scripts/test_employee_names.py` و`scripts/test_self_check.py` و`scripts/test_eval_metrics.py` بيغطوا الحالات الحدّية أوفلاين، و`scripts/test_active_version_constraint.py` (بيشتغل جوه transaction وبيعمل rollback) و`scripts/test_activation_rollback.py` (مسار الاستبدال) و`scripts/test_reprocess_rollback.py` (إعادة المعالجة على نفس الصف) بيغطوا ضمان النسخة الواحدة Active، والـwalkthrough البصري النهائي على المستخدم. self-check node متحقق منه أوفلاين — سلوكه على الموديل الحقيقي محتاج تجربة واعية بالـquota.

---

## 2026-11-24 — ضمان نسخة Active واحدة لكل مستند

**تم:**
- `migrations/005_single_active_version.sql`: إصلاح البيانات (الأحدث يفضل Active) + partial unique index على `documents(doc_id) WHERE status='active'` — **ملف جاهز، لسه مااتنفّذش على الداتابيز**.
- `activate_document_version(document_id)` في `document_store`: تعطيل باقي نسخ نفس المستند + تفعيل الجديدة في **transaction واحدة** (التعطيل الأول — الـindex بيتفحص مع كل statement).
- مسار واحد للمعالجة والتفعيل (`_process_and_activate`) بدل مسار لكل endpoint: بيخدم الـingest، الرفع الجديد، الاستبدال، وإعادة المعالجة — بالإضافة لـ`PATCH` تفعيل نسخة من الـadmin. الـseed بقى يعمل الصف `processing` ويفعّله بعد نجاح المعالجة بس.
- اختبارين: `test_active_version_constraint.py` (قيد الداتابيز) و`test_activation_rollback.py` (فشل المعالجة).

**الحالة اللي لقيتها قبل التنفيذ:**
- `payment-policies` كان عنده **نسختين Active** (2025.1 الأقدم، 2026.1 الأحدث)؛ الإجمالي 4 مستندات / 23 chunk.
- `deactivate_other_versions` كانت بتتنادى من `/replace` بس؛ الـseed (`app/rag/ingest.py`) والرفع الجديد ماكانوش بيعطّلوا خالص.
- مفيش أي partial unique index في 001–004 (سوى `pkey` وindexes عادية).
- chunks ميتيمة = **0** (الـFK `ON DELETE CASCADE` شغال)، و**32** سطر `audit_logs` بيشاوروا على مستندات متمسحة — **بالتصميم** (target_id من غير FK) ومش بيكسروا أي query (الـaudit بيقرا بالـtarget_type/target_id مع LEFT JOIN على profiles بس).

**البيئة اللي اتحقق عليها:**
- الداتابيز الوحيدة المتاحة هي مشروع Supabase (`aws-1-eu-central-1.pooler.supabase.com`) — **مفيش local/dev database** في البيئة دي، ومفيش Docker في المستودع.
- **الـmigration ماتطبّقش** (قرار مقصود — التطبيق مسؤولية المستخدم). التحقق منه اتعمل جوه transaction اتعملها **rollback**: الـindex اتعمل، والداتابيز رفضت التفعيل المكرر (UPDATE وINSERT)، وبعدين كل حاجة اترجعت — مؤكد بفحص الحالة بعد التشغيل.
- اختبار الـrollback اشتغل على نفس الداتابيز: بيعمل صف مؤقت `rollback-probe` ويحقن فشل في المعالجة ويمسح الصف في `finally` — الداتابيز رجعت لحالتها (4 مستندات، مفيش أي صف تجريبي).

**أرقام التقييم:**
- **قبل:** hit@5 = 24/24 (100%)، MRR = 0.938، precision@5 = 0.883.
- **بعد:** لسه **0.938 / 0.883** — لأن 005 لسه مااتنفّذش والنسخة القديمة لسه Active. المتوقع بعد تنفيذ 005 إن PP-02/03/04 ترجع النسخة الحالية أولاً (MRR → 1.0، precision → 1.0) — **ده متوقع مش مقيس**، وبيتأكد بأمر واحد: `python -m scripts.evaluate_retrieval` بعد الـmigration.

**مخاطر متبقية:**
- الـmigration اتنفّذ على Supabase؛ لازم يتنفّذ كمان على أي بيئة تانية (local/dev) — من غيرها الكود بيمنع التكرار الجديد بس.
- لو السيرفر وقع أثناء معالجة نسخة، الصف يفضل `processing` وبيمنع أي تعديل عليه لحد تدخل يدوي (سلوك قديم، مش متعلق بالضمان).
- تفعيل نسختين متزامنتين لنفس المستند: واحدة تنجح والتانية تترفض بـunique violation وتتعلّم `failed` — مقبول، بس يستاهل retry لو الاستخدام زاد.
- التعطيل بيحدّث `updated_at`، فالنسخة القديمة بتطلع فوق الجديدة في ترتيب شاشة الأدمن (سلوك قديم متوارث، مش من التغيير ده).

## 2026-11-24 — تحقق ما بعد تطبيق 005 + إصلاح صفر-نسخ في reprocess والرفع

**اتنفّذ:**
- **migration 005 اتطبّق على Supabase** (المستخدم نفّذها): الـpartial unique index `documents_doc_id_active_unique` موجود، والتكرار القديم اتصلح — مفيش أي `doc_id` عنده أكتر من نسخة Active.
- **إصلاح ثغرة صفر-نسخ في إعادة المعالجة:** `reprocess` بتشتغل على نفس الصف؛ لو الصف كان Active وفشلت المعالجة كان بيرجع `failed` ويسيب المستند من غير أي مصدر Active. دلوقتي `_process_and_activate` بياخد `failure_status` (افتراضي `failed`)، و`reprocess_document` بيحفظ الحالة السابقة ويرجّعها عند الفشل — النجاح بيفعّل عادي.
- **إصلاح `NameError` في رفع مستند جديد:** `upload_document` كان بيستخدم `raw_bytes` غير معرّف بدل `prepared.raw_bytes`، فكل رفع جديد كان بيرجع 500. اتصلح.
- **اختبار جديد `scripts/test_reprocess_rollback.py`:** بيمر بالـendpoint الحقيقي على صف probe Active، بيحقن فشل، وبيتأكد إن الحالة رجعت Active وإن الـchunks ماتلمستش — وبيمسح الصف في `finally`.
- **تصحيح بيانات `test_admin_endpoints.py`:** category قديمة `company_info` → `company_info_support` (الاسم الحالي في الـallowlist).

**الحالة بعد التطبيق (مقيسة):**
- المستندات: 3 (`company-info-support` 1.0، `payment-policies` 2026.1، `property-listings` 1.0) — كلها Active، مفيش تكرار، 19 chunk، 0 chunk يتيم، 0 صف تجريبي متبقي.
- التقييم: hit@5 = 24/24 (100%)، MRR = 1.000، precision@5 = 1.000 (قبل: MRR 0.938، precision 0.883). السلبي: اترفض 6/8، واتنين في نطاق الشك (NF-05 = 0.6075، NF-08 = 0.6842)، وصفر فوق 0.70. الصلاحيات: 2/2 اترفضوا.
- `self_check` هيتفعّل على 3 أسئلة صح من 24، ويمسك 2 غلط، ويفلت 0.

**اختبارات عدّت على Supabase الحقيقية:** `test_active_version_constraint`، `test_activation_rollback`، `test_reprocess_rollback`، `test_admin_endpoints`.

**مخاطر متبقية:**
- لو العملية اتقتلت (crash) بين فشل المعالجة وتحديث الحالة، الصف ممكن يفضل `processing` — الـ`except` بيمسك الـexceptions العادية مش الـkill.
- لو فشل DB نادر حصل بعد مسح الـchunks وقبل كتابة الجديدة، الاسترجاع لـActive ممكن يخلي نسخة Active من غير chunks؛ الترتيب الحالي (حساب الـembeddings قبل المسح) بيفلتر معظم الحالات.
- تفعيل نسختين متزامنتين لنفس المستند: التانية تترفض بـunique violation وتتعلّم `failed` — مقبول.
- الـmigration لازم يتنفّذ على أي بيئة تانية (local/dev) — الكود بيمنع التكرار الجديد بس.

## Backlog — مشاكل معروفة مؤجلة

- **ترتيب شاشة المستندات بعد التعطيل (`updated_at`):** تعطيل نسخة بيحدّث `updated_at` (`set_document_status` و`activate_document_version`)، فالنسخة القديمة (الآن Inactive) بتطلع فوق النسخة الحالية Active في قائمة إدارة المستندات (`ORDER BY d.updated_at DESC` في `document_store.list_documents`). ده مش جزء من ضمان النسخة الواحدة — سلوك متوارث. الحل المطلوب واحد من: عدم تحديث `updated_at` عند التعطيل، أو الترتيب بـ`created_at`/`version` بدل `updated_at`.
