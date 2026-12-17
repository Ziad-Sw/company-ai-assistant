# Progress — Completed Features — Company AI Assistant

> ملخص الميزات المكتملة فقط، بدون سجل زمني أو ملاحظات تنفيذ. آخر تحديث: 2026-12-17.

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

- **`POST /chat` (SSE):** أحداث `token` / `done` / `denied` / `error` / `approval_required`، حفظ الرسائل والمصادر، و`X-Conversation-Id` في الـheader.
- **`POST /chat/{conversation_id}/approve`:** استئناف graph معلّق على موافقة بشرية (`Command(resume=...)`) — JSON `{message, sources}`، 404 لو المحادثة مش بتاعة الموظف، و409 لو مفيش pending interrupt.
- **`GET /conversations` و`/{id}`:** المحادثات والرسايل بالترتيب، بفحص ownership (404 موحد). تفاصيل المحادثة بقت ترجّع كمان `pending_approval` (`{tool, arguments}` أو null) و`has_pending_approval` من الـcheckpointer الحقيقي، و`last_turn_incomplete` للدور اللي آخره رسالة user ومفيش pending.
- **`GET /models`:** الموديلات المؤهلة (مجاني فعلاً بكل الأسعار + نصّي + context كافي)، بترتيب ثابت وcache 5 دقائق مع stale bounded وfallback/quarantine وقت التشغيل.
- **إدارة المستندات (9 endpoints):** list/search/filter، get، upload، patch category/status، replace، reprocess، delete، versions، audit — مع `audit_logs`، منع التعديل أثناء processing، حد 20MB، ومنع النسخ المكررة.
- **إدارة الموظفين (6 endpoints):** قائمة الموظفين مع إيميلاتهم من `auth.users` وفلترة role/بحث نصي، إضافة موظف بإيميل مولّد تلقائياً من الاسم الإنجليزي (ولاحقة رقمية عند التكرار) وباسورد مؤقت ترجع مرة واحدة، تعديل الاسم/role (الإيميل مش بيتغيّر)، reset password، حذف نهائي، وسجل عمليات لكل موظف (`GET /{id}/audit` — شغال حتى بعد حذفه) — مع `audit_logs` (add/edit_employee/reset_password/delete_employee)، رفض الأسماء غير الإنجليزية (400)، وcompensating delete.
- **توليد إيميل الموظف آمن:** النقط المتكررة/الطرفية الناتجة من المسافات والترقيم بتتنضّف (`Ahmed . Ali` → `ahmed.ali`)، والاسم اللي مالوش local-part أو أطول من 64 حرف بيترفض 400 برسالة محددة — قبل كده كان بيوصل لـSupabase كإيميل غير صالح فيرجع 502 مضلل. وكتابة `add_employee` بقت atomic مع إنشاء صف الـ`profile` في transaction واحدة.
- **Guard آخر Admin deterministic:** كل تعديل role/حذف لموظف بياخد `pg_advisory_xact_lock` ويفحص عدد الـadmins في نفس الـtransaction — ممنوع تصفير الـadmins (409) حتى مع طلبات متوازية، والـaudit بيتكتب atomic مع العملية.

## Backend — الـAgent

- **LangGraph (10 nodes):** `reset_turn_state → load_history → rewrite_question → decide_category → check_permission → select_action → (retrieve → self_check → respond) | tool_gate` — الرفض و"مش لاقي" (من الـretrieval أو الـself-check) مخارج شرطية زي الأول.
- **إعادة صياغة السؤال (`rewrite_question`):** بتحوّل سؤال المتابع لسؤال مستقل قبل الـcategory routing؛ الـnodes اللي بعدها بتقرا `standalone_question` بدل `question`. مفيش history = مفيش LLM call (توفير quota)، وفشل النداء/الـparse = fallback للسؤال الأصلي (fail-open).
- **سجل tools + HITL:** طلب الإجراء الواضح بيتحدد deterministic من `app/agent/tools.py` قبل نداء category LLM (trigger keywords + action/info cues — بدون LLM call إضافي) وبيعدي على `check_permission` (بما فيه `allowed_roles`) و`select_action` و`tool_gate`؛ `tool_gate` بيعمل `interrupt()` قبل أي tool بـ`requires_approval=True`. `create_it_ticket` هو أول tool: بيكتب تذكرة في `it_tickets` + سطر audit (`create_it_ticket`/`it_ticket`) في transaction واحدة، والـemployee_id من الـJWT مش من arguments.
- **self-check بين الـretrieval والإجابة:** node بتسأل الـLLM «الـchunks دي فيها إجابة فعلية للسؤال؟» وبترد "مش لاقي" لو لأ — بدل ما الموديل يخترع إجابة من context مالوش علاقة. **بيشتغل بس في نطاق الشك** (top-1 بين 0.60 و0.70) عشان مايضاعفش استهلاك الـLLM quota: فوق 0.70 الثقة كافية، وتحت 0.60 الـretrieval أصلاً رد "مش لاقي". فشل النداء أو رد غير مفهوم = fail-open (بنكمّل للرد العادي ونسجّل في اللوج).
- **توجيه category بـLLM مع allowlist:** أي فشل أو رد غير معروف → fallback آمن (scope الـrole كامل)، وفحص الصلاحية كود deterministic.
- **Memory:** آخر 10 رسايل من جدول `messages` لتغذية التوجيه والإجابة؛ والـ`AsyncPostgresSaver` بيحفظ interrupts في Postgres (`thread_id` = `conversation_id`) عشان الموافقة تفضل بعد restart.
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
- **موافقات HITL في الشات:** `approval_required` بيظهر كفقاعة مراجعة inline بملخص مفهوم لتذكرة IT، مع Approve/Cancel وحالة تحميل؛ نتيجة `/approve` JSON بتظهر كرسالة assistant عادية، والإدخال بيتعطل لحد القرار. حالات 404/409 ليها رسائل واضحة. الواجهة الحالية لسه بتعرض إلغاءً آمناً عند استعادة محادثة آخر رسالة فيها user فقط؛ الـbackend بقى بيرجّع `pending_approval`/`has_pending_approval`/`last_turn_incomplete` في `GET /conversations/{id}`، وربط الواجهة بالحقول الجديدة مش ضمن التغيير الحالي.
- **Tech-Stack.md — تصحيح drift وتوثيق جديد:** رجّعنا توثيق `GET /me` و`@supabase/supabase-js` وملاحظة JWKS-first/HS256 لأنها موجودة في الكود وكانت ناقصة من الملف؛ وأضفنا subsection يشرح HITL والـ`AsyncPostgresSaver` الفعلي. `rewrite_question` كان موثقاً بالفعل في وصف الفلو، فماضفناش تكرار.
- **التحقق اليدوي (2026-11-25):** `GET /models` رجع HTTP 200. `npm run dev` اختار 3001 ثم انتهى لأن Next.js أبلغ عن instance قائم على 3000؛ تحققنا أن 3000 يرد HTTP 200 واستخدمناه. أُرسلت رسالة `create_it_ticket`؛ ظهر ملخص الموضوع والوصف كنص مفهوم بلا JSON خام، والموافقة أنشأت التذكرة وأظهرت رسالة المساعد مع ID. تجربة ثانية أظهرت `Request cancelled` و`Action cancelled at your request.`. في تجربة الاستعادة، غادرنا المحادثة المعلّقة ثم عدنا إليها؛ ظهر زر Cancel فقط بلا Approve، وبعد التحقق ألغينا الطلب لتنظيف الحالة.
- **مبدّل اللغة:** en/ar مع تحديث المسار بـ`replace` و`dir` تلقائي.
- **صفحة إدارة المستندات:** جدول/filters/search، رفع واستبدال، تاريخ الإصدارات، audit log، status badges، وpolling للمعالجة.
- **صفحة إدارة الموظفين:** جدول + فلترة بالدور + بحث بالاسم/الإيميل (debounce)، إضافة موظف مع تحقق الاسم الإنجليزي، تعديل الاسم/الدور (الإيميل ثابت) مع تحذير عند سحب صلاحية الـadmin من حسابك انت، إعادة تعيين الباسورد (الباسورد الجديد بيظهر مرة واحدة)، حذف نهائي بتأكيد يعرض أثره ورفض آخر Admin كرسالة جوه المودال، سجل عمليات لكل موظف، ومودال الكريدنشيالز مرة واحدة مع النسخ.

## البيانات والبنية

- **Seed idempotent للحسابات التجريبية:** admin/sales/hr في `auth.users` + `profiles`.
- **Migrations:** 001 (`messages.sources`)، 002 (RLS)، 003 (`audit_logs` + حالات المستندات + bucket خاص 20MB + policies)، 004 (`audit_logs.actor_id`/`documents.uploaded_by` → `ON DELETE SET NULL` + عمليات الموظفين في `audit_logs.action`)، **005 (ضمان نسخة Active واحدة: إصلاح المكرر + partial unique index) — اتنفّذ على Supabase**، **006 (`it_tickets` + توسيع CHECKs بتاع `audit_logs` + RLS) — اتنفّذ على Supabase (2026-11-25)**، **007 (checkpointer tables بتاع LangGraph: `checkpoints`/`checkpoint_blobs`/`checkpoint_writes` + RLS) — اتنفّذ على Supabase (2026-11-25)**، **008 (`conversations.pinned_at` + index ترتيب القائمة) — اتنفّذت على Supabase.**
- **اعتماديات مثبتة:** إصدارات pypdf/python-docx/pdf/docx/frontmatter/splitters وreact-markdown/remark-gfm مسجلة في ملفات المتطلبات.

---

**ملاحظة تحقق:** صفحات الإدارة والشات متحققة statically (lint + types + build) واختبارات الـbackend التشغيلية عدّت على Supabase الحقيقية؛ `scripts/test_employee_names.py` و`scripts/test_self_check.py` و`scripts/test_eval_metrics.py` و`scripts/test_query_rewrite.py` بيغطوا الحالات الحدّية أوفلاين، و`scripts/test_active_version_constraint.py` (بيشتغل جوه transaction وبيعمل rollback) و`scripts/test_activation_rollback.py` (مسار الاستبدال) و`scripts/test_reprocess_rollback.py` (إعادة المعالجة على نفس الصف) بيغطوا ضمان النسخة الواحدة Active، و`scripts/test_hitl_approval.py` بيغطي مسار الموافقة كامل على الداتابيز الحقيقية (LLM و/models متعمولهم patch — صفر quota)، والـwalkthrough البصري النهائي على المستخدم. self-check node متحقق منه أوفلاين — سلوكه على الموديل الحقيقي محتاج تجربة واعية بالـquota.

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

## 2026-11-25 — Phase 2: إعادة صياغة السؤال + HITL (موافقة بشرية قبل tool)

**اتنفّذ:**
- `rewrite_question` node قبل الـcategory routing: سؤال متابع → سؤال مستقل، والـnodes اللي بعده بتقرا `standalone_question` عبر `_effective_question` (منطقها ما اتغيّرش). أول دور = صفر LLM calls، وفشل النداء/الـparse = السؤال الأصلي.
- سجل tools (`app/agent/tools.py`): `ToolSpec` بـ`requires_approval`/`trigger_keywords`/`build_arguments`/`run`؛ `select_action` deterministic (بدون LLM call إضافي)؛ `tool_gate` هو الـnode الوحيد اللي بينفذ tool وبيسأل `interrupt()` قبل أي `requires_approval=True`.
- `create_it_ticket` (mock): تذكرة في `it_tickets` + audit `create_it_ticket`/`it_ticket` في transaction واحدة؛ الـemployee_id من الـJWT (`state["user_id"]`) مش من arguments.
- `POST /chat/{conversation_id}/approve` (`Command(resume={"approved": bool})`): ownership 404، pending check 409، lock لكل محادثة ضد double-resume، والنتيجة بتتحفظ كرسالة assistant. `/chat` بيرجع event `approval_required` (`{tool, arguments}`) ويحفظ سؤال الموظف بس، وأي `/chat` جديد على نفس المحادثة أثناء pending بيرجع 409 (مش بيكتب فوق الـcheckpoint).
- `MemorySaver` (in-process) على الـgraph للـinterrupt بس؛ `thread_id` = `conversation_id` (بيتولّد قبل الـgraph، و`create_conversation` بقى يقبل id صريح).
- `migrations/006_it_tickets.sql` (جدول + CHECKs + RLS) — **اتنفّذ على Supabase**.

**الاختبارات (كلها عدّت):**
- `scripts/test_query_rewrite.py`: 4/4 أوفلاين (LLM متعمول patch) — parse/fallback، اختيار tool، رسالة الإلغاء، وrewrite مع/بدون history.
- `scripts/test_hitl_approval.py`: 6/6 على Supabase الحقيقية (LLM و/models متعمولهم patch) — موافقة (تذكرة + audit + رسالة)، إلغاء (مفيش تذكرة/audit)، 409 لسؤال جديد أثناء pending (والموافقة بعده لسه شغالة)، 409 للتكرار، 404 لمحادثة موظف تاني، 404 لمحادثة مش موجودة.
- subset من `scripts/test_agent_routing.py` (`--only offline,hr_denial,not_found,memory`): 4/4 — الـmemory اتأكدت بعد إضافة `rewrite_question`، والـdenied/not_found اتأكدوا بعد إعادة تنظيم `/chat`.

## 2026-11-25 — Durable checkpointer (AsyncPostgresSaver) + ownership verification

**اللي اتغيّر:**
- `MemorySaver` (in-process) → `AsyncPostgresSaver` من **`langgraph-checkpoint-postgres==3.2.1`** (+ `psycopg-pool==3.3.3`)، على نفس `DATABASE_URL` بتاع `app/db/session.py` (مفيش connection string تاني ولا credentials في الكود).
- الـpool بيتفتح/يتقفل في FastAPI lifespan: `open_checkpointer`/`close_checkpointer` في `app/agent/graph.py`، مربوطين في `app/main.py`. `thread_id = conversation_id` زي ما هو، والـ`JsonPlusSerializer(allowed_msgpack_modules=...)` فاضل.
- `build_graph(checkpointer=None)` للفحص الهيكلي (`test_self_check`)، و`get_compiled_graph()` بيرجّع الـgraph اللي الـlifespan فتحه (`RuntimeError` لو مش مفتوح).
- Windows: `WindowsSelectorEventLoopPolicy` shim في `main.py` (psycopg async مش بيشتغل على ProactorEventLoop؛ `uvicorn --reload` بيستخدم selector أصلاً، ولينكس الإنتاج مش متأثر).
- `chat.py`: `await stream.aclose()` على مسار الـinterrupt (مايفضلش async generator معلّق على الـpool).
- **`migrations/007_langgraph_checkpoints.sql` — اتنفّذ على Supabase:** `checkpoint_migrations` + `checkpoints` + `checkpoint_blobs` + `checkpoint_writes` + indexes + `task_path` + v=0..9. **RLS مفعّل من غير policies** (anon/authenticated بيشوفوا 0 صفوف — اتأكد بـ`SET ROLE`؛ الـbackend `postgres` BYPASSRLS). الـmigration بيستخدم `CREATE INDEX` عادي بدل `CONCURRENTLY` (مكافئ على جداول جديدة وفاضية، وبيشتغل في SQL Editor).
- `requirements.txt`: اتضاف `langgraph-checkpoint-postgres==3.2.1` و`psycopg-pool==3.3.3` (`pip check` نظيف).

**الاختبارات (كلها عدّت):**
- `scripts/test_checkpointer_restart.py` (جديد): phase 1 بيعمل pending interrupt (7 checkpoint rows في Postgres)، الخروج من الـapp بيقفل الـpool؛ phase 2 بيفتح pool + graph **جداد** (lifespan جديد) و`/approve` بيستأنف → تذكرة + audit + رسالة. ده سيناريو الـrestart الفعلي.
- `scripts/test_hitl_approval.py`: **6/6** على الـcheckpointer الجديد — منها حالة الملكية المشدّدة: موظف تاني على محادثة فيها pending → 404، مفيش تذكرة، والـpending بيفضل للمالك اللي بيوافق بعده.
- `scripts/test_self_check.py`: عدّى (`build_graph()` بدون checkpointer).

**التحقق من الملكية (خطوة 2) — الإنفاذ مؤكد:**
- `approve()` بينادي `_require_owned_conversation(user.user_id, conversation_id)` **قبل** أي `aget_state`/`ainvoke`.
- `_require_owned_conversation` → `find_conversation` (`app/db/conversation_store.py:45-55`) بـSQL parameterized: `WHERE id = :conversation_id AND user_id = :user_id` → None لو مش بتاعة الموظف → 404.
- الـ`user_id` جاي من الـJWT **المتحقق منه** (`verify_supabase_jwt`: signature + aud + iss، مش decode بس) عبر `sub` (`app/auth/dependencies.py:58-59`).
- يعني موظف تاني بـauth صالح على `/chat/X/approve`: `find_conversation` بيرجع None → 404 قبل لمس الـcheckpoint، فالـresume عمره ما بيتنفذ لحسابه. الاختبار بيأكد 404 + مفيش تذكرة + الـpending بيفضل.

## 2026-11-27 — Phase 4: تحقق الـreload + RAGAS حقيقي + LangSmith tracing

**Part A — تحقق الـ`uvicorn --reload` traceback (أولاً):**
- **النتيجة: الـ`--reload` benign — مفيش traceback.** instance جديد على 8001 بـ`--reload` بدأ نضيف: `Started reloader process ... using WatchFiles` → `Started server process` → `Application startup complete`، و`GET /models` رجع **HTTP 200** قبل وبعد reload حيّ (لمست `app/main.py`). المخرج الوحيد وقت الـreload هو `WARNING: WatchFiles detected changes ... Reloading...` — سلوك WatchFiles طبيعي.
- **بس كشف التحقق عن fragility حقيقية (اتصلحت):** `uvicorn app.main:app` **من غير `--reload`** كان بيقع على ويندوز بـ`Psycopg cannot use the 'ProactorEventLoop'`. السبب الجذري: **uvicorn 0.54 بيعيد `ProactorEventLoop` كـloop factory على ويندوز بغضّ النظر عن الـevent loop policy** (اتأكد بـ`Config.get_loop_factory()`)، فالـpolicy في `app/main.py:24-25` (وقت الاستيراد) ما بتأثرش، والـ`--reload` كان بيشتغل بالصدفة (subprocess). ده بالظبط "المشكلة الحقيقية المتنكرة كضوضاء" اللي التاسك حذّر منها — بس النسخة بتاعتها الحقيقية كانت في مسار no-reload مش الـreload.
- **الإصلاح:** `backend/run.py` جديد — بيجبر uvicorn يستخدم `SelectorEventLoop` ( بيتخطّى `get_loop_factory` على ويندوز) قبل ما الـloop يتعمل. اتأكد: `python run.py` (من غير reload) بيبدأ نضيف و`/models` → 200. الـ`--reload` لسه شغال زي ما هو، والـpolicy في `main.py` فضلت (بلا ضرر، بتغطي TestClient/sync).
- **تنظيف بيئة:** كان فيه `uvicorn --reload` قديم على 8000 (PID 25672) و`next dev` على 3000 (PID 26748) — اتعرف عليهم واستخدمت instance جديد على 8001 بدل إعادة استخدام القديم.

**Part B.1 — RAGAS حقيقي (مش retrieval ranking):**
- **باغ اتصلح في الـharness:** `final_state = chunk` جوه `_run_stream` كان بيخلق local (ناقص `nonlocal`) فالـcontexts دايمًا 0 — اتصلح بـ`nonlocal final_state`. النتيجة: contexts بقت 5 فعلية.
- **تغيير الموديلات:** `google/gemma-4-31b-it:free` كان بيرجع 429 من الـshared pool بتاع المزوّد؛ التوليد بقى `baidu/ernie-5.5-flash-preview:free` والقاضي `nvidia/nemotron-3-ultra-550b-a55b:free`.
- **أرقام مقيسة فعلية (subset = PP-01، PP-03):** PP-01: faithfulness 1.0 / answer_relevancy 0.927 / context_precision 1.0 / context_recall 1.0. PP-03: 1.0 / 0.816 / 0.5 / 1.0.
- **التكلفة الفعلية:** 20 طلب OpenRouter (11 لـPP-01 + 9 لـPP-03) من أصل 50 → المتبقي 5، مش كفاية لـCI-01 (~9)، فالـsubset اتوقف عند سؤالين حقيقيين (مش تخمين). النتائج في `backend/eval/ragas_results.json`، والتفاصيل في `docs/Evaluation.md §2`.
- **تحسين التكلفة (لإكمال الـset):** القاضي اتنقل من OpenRouter لـ**Gemini free tier** (`gemini-3.8-flash`)، فالتكلفة على OpenRouter بقت **1 طلب/سؤال (التوليد بس)** بدل ~11. الـjudge اتأكد (Faithfulness smoke = 1.0). الـ34 كامل بقى ~34 طلب (يدخل في حد اليوم بعد الضبط).
- **CI-01 (آخر حالة reference):** pending — حصة OpenRouter النهاردة خلصت (0/50). **اتجدول auto-run بعد إعادة الضبط (00:20 UTC)** لإكمال الـ3/3 وتحديث الـdocs.
- **تحسينات الـharness:** `--ids` flag لتشغيل أسئلة محددة، ودمج النتائج مع الملف القديم بدل المسح، ومسارات relative بدل hardcoded.

**Part B.2 — LangSmith tracing:**
- **القرار:** LangSmith (مش Langfuse) — `langsmith` مثبت أصلاً وتكامل LangGraph native (env vars بس، صفر كود graph)، free 5k traces/شهر. اتوثّق في `Tech-Stack.md §7` (كان "يتحدد لاحقاً").
- **التوصيل:** env-driven (`LANGSMITH_TRACING`/`LANGSMITH_API_KEY`/`LANGSMITH_PROJECT`) — LangGraph بيبعت trace تلقائي لكل turn (كل node ظاهر + الـinterrupt). اتضاف لـ`.env.example` (مقفول افتراضياً).
- **فحص حساسية (llm-security):** الـ`AgentState` فيه `user_id` (UUID من الـJWT المتحقق منه، مش token)، `role`، السؤال/الرد (بيانات وهمية)، `conversation_id`، `model` (اسم). **مفيش auth tokens ولا API keys ولا PII حقيقي** في الـtrace payloads.
- **المشي اليدوي (walkthrough) — تم (2026-11-27):** بعد توفير `LANGSMITH_API_KEY` وتفعيل `LANGSMITH_TRACING=true`، instance جديد على 8001 بـ`--reload` + login admin demo + `/chat` turn واحد → HTTP 200. الـtrace ظهر كامل على لوحة LangSmith (project `company-ai-assistant`) بـ13 run، كل node خطوة مستقلة وكلها success: `LangGraph` → `load_history` → `rewrite_question` → `decide_category` → `check_permission` → `select_action` → `retrieve` → `self_check` → `respond` (+ routing nodes). فحص الحساسية: مفيش tokens/PII في الـstate.

**ملفات اتعملت/اتعدلت:**
- `backend/scripts/evaluate_ragas.py` — إصلاح nonlocal bug + موديلات + `--ids` + دمج + مسارات relative.
- `backend/eval/ragas_results.json` — نتائج RAGAS الحقيقية (سؤالين).
- `docs/Evaluation.md` — قسم RAGAS الحقيقي + التكلفة الفعلية.
- `docs/Tech-Stack.md` — §7 LangSmith قرار نهائي.
- `backend/.env.example` — متغيرات LangSmith الثلاثة.
- `backend/run.py` — مشغّل محلي بيجبر SelectorEventLoop على ويندوز (بيصلّح no-reload).

**الحالة:** ✅ Part A (reload benign + no-reload fragility اتصلحت بـrun.py) + Part B.1 (RAGAS حقيقي) + Part B.2 (LangSmith توصيل + walkthrough تم على اللوحة).

---

## 2026-11-27 (متابعة) — إلغاء الـauto-run + تحقيقات Phase 4

### 0) حالة الـscheduled auto-run (الأهم أولاً)
- **كان مجدولاً** (`wku_21e8aaacc001...`) الساعة 00:20 UTC، **ولم يكن قد أطلق بعد** (كان متبقّي ~4 ساعات).
- **بيحتاج جلسة agent نشطة** عشان يطلق (`schedule_wakeup` بيستأنف session حيّ بس) — **مش بيشتغل مستقل** عن وجود حد بيتفرّج.
- **ماغيّرش أي حاجة** (ما أطلقش): الـHEAD هو commit اليدوي `28f4c87 "Edits and debugging"`، و**working tree نضيف** — مفيش أي تعديل/staging/commit حصل منه.
- **اتلغى دلوقتي** — اتأكد إن مفيش أي wakeups pending. **CI-01 مش هيشتغل لوحده**؛ يتعمل يدوياً بعد إعادة ضبط حصة OpenRouter.

### 1) شرح الـscheduled auto-run بتاع CI-01
كان الهدف إكمال آخر حالة reference (CI-01) بعد إعادة ضبط حصة OpenRouter (00:00 UTC)، لأن الـjudge دلوقتي Gemini (مجاني) والتكلفة الوحيدة OpenRouter = 1 طلب توليد. كان هيعمل: تشغيل `--ids CI-01`، دمج النتيجة في `ragas_results.json`، وتحديث `Evaluation.md`/`PROGRESS.md`. **اتلغى** لأنه كان بيعدّل docs وjson تلقائياً (بيخالف قاعدة "مفيش تعديل من غير إذن صريح"). يفضل متاح كخطوة يدوية.

### 2) شذوذ PP-03 (context_precision = 0.5)
- المرجع: "خصم الكاش 12%". الـtop-5 (كلها من `payment-policies`): [1] ساحلي (بدون خصم — contrast)، [2] جدول الخطط、**فيه "Cash Plan … خصم 12%" (الإجابة)**، [3] رسوم الحجز، [4] تحت الإنشاء، [5] سياسة الإلغاء.
- **2 بس من 5** في الموضوع → **0.5 سلوك top-5 طبيعي على category صغيرة**، مش عطل retrieval ولا توليد (faithfulness 1.0، answer_relevancy 0.816، الإجابة 12% صح). الـcategory فيها chunks قليلة فالـtop-5 لازم يجرّب حاجات مجاورة.

### 3) تصحيح الـbacklog بتاع Windows + توثيق run.py
- entry الـbacklog اتحدّث: uvicorn 0.54 بيعمل ProactorEventLoop على ويندوز بغضّ النظر عن الـpolicy؛ `run.py` هو الإصلاح؛ **الإنتاج (Linux §8) ما اتأثرش ولا بيحتاجه**.
- `run.py` اتضاف لـTech-Stack §2 (قسم Local Development) + الـdocstring بتاعه بيقول صراحة إن الإنتاج Linux مش متأثر.

### 4) blast radius بتاع تبديل موديل التوليد
- `GEN_MODEL`/`JUDGE_MODEL` موجودين **بس** في `scripts/evaluate_ragas.py` (والـresults json). `/models` بيبني قائمته ديناميكياً من OpenRouter (`list_free_models`) — **مستقل تماماً**. تبديل موديل الـRAGAS **ما لمسش** الـchat dropdown ولا أي كود تاني.

### 5) توثيق قرار RAGAS judge في Tech-Stack §7
- اتضاف سطر: القاضي = Gemini `gemini-3.8-flash` (مش OpenRouter)، السبب فصل الحصة (cost/quota isolation)، **judge-only** مش employee-facing، embeddings على `gemini-embedding-001`.

**ملفات اتعدلت:** `docs/PROGRESS.md` (backlog + entry ده)، `docs/Tech-Stack.md` (§2 Local Dev + §7 judge)، `backend/run.py` (docstring).

---

## 2026-12-02 — Phase 5: تجهيز النشر الإنتاجي (Deployment Prep — Artifacts & Docs)

**تم:**
- حسم قرارين معلقين: إسقاط الـguardrails عمداً من نطاق Phase 5 (`PRD.md` §11 و§12)، واعتماد **Render** لاستضافة الـbackend مع توثيق الـcold-start بعد 15 دقيقة خمول (`Tech-Stack.md` §8).
- إضافة `render.yaml` لتشغيل الـbackend على Linux بـ`uvicorn app.main:app --host 0.0.0.0 --port $PORT` (بدون `run.py` الخاص بويندوز)، وإضافة `GET /health` ودعم `CORS_ORIGINS` في `backend/app/main.py` و`backend/.env.example`.
- التحقق من إعدادات Vercel للـfrontend (`frontend/next.config.ts` لا يحتاج `vercel.json`؛ يكفي ضبط Root Directory على `frontend` وإضافة متغيرات `NEXT_PUBLIC_*`).
- إنشاء `README.md` في الجذر (وصف المشروع، ما يثبته للـreviewer، ملخص الـstack، خطوات التشغيل المحلي، وplaceholders للـLive Demo وDemo Video) و`docs/Architecture.md` بمخطط Mermaid للمسار الكامل (Auth + LangGraph + HITL + pgvector).
- إضافة `.github/workflows/ci.yml` لتشغيل `ruff` والاختبارات الأوفلاين (`test_eval_metrics`، `test_employee_names`، `test_self_check`) للـbackend، و`npm run lint` + `npm run build` للـfrontend.

**ملفات اتعملت/اتعدلت:**
- `docs/PRD.md` — إزالة guardrails من Phase 5 وتوضيح السبب في §12
- `docs/Tech-Stack.md` — تثبيت Render كخيار نهائي في §8 مع توثيق trade-off الـcold start
- `render.yaml` — إعدادات Render Web Service للـFastAPI backend
- `backend/app/main.py` — إضافة `CORS_ORIGINS` وendpoint `/health`
- `backend/.env.example` — توثيق `CORS_ORIGINS`
- `README.md` — README رئيسي للمشروع
- `docs/Architecture.md` — مخطط Mermaid للبنية الفعلية
- `.github/workflows/ci.yml` — GitHub Actions CI workflow

**الحالة:** ✅ تم (تجهيز الملفات والتوثيق فقط — النشر الفعلي يدوي عبر Render/Vercel)

---

## 2026-12-03 — Render → Railway (تغيير هدف استضافة الـbackend)

**تم:**
- استبدال Render بـRailway: **مفيش كارت مطلوب** عند التسجيل (Render بدأ يطلب كارت أثناء محاولة النشر في المشروع ده)، وبناء Python أصلي **من غير Docker**.
- حذف `render.yaml`، وإضافة `backend/Procfile` لضبط الـstart command (`uvicorn app.main:app --host 0.0.0.0 --port $PORT`). Railpack بيكتشف `requirements.txt` تلقائياً لكن **مش بيستنتج** الـstart command الصحيح (مفيش `main.py` في جذر `backend/`)، فالملف ضروري فعلاً. اخترنا `Procfile` مش `railway.json`: الـConfig as Code (`railway.json`/`railway.toml`) بقى deprecated ومش بيتقرأ للـservices الجديدة، بينما Railpack بيكتشف الـProcfile تلقائياً. الـhealthcheck اختياري من Dashboard (Deploy → Healthcheck Path = `/health`).
- توثيق trade-off الـFree tier (رصيد usage-based: $5 لأول 30 يوم ثم ~$1/شهر) والحاجة لـServerless/sleep وقت الخمول في `Tech-Stack.md` §8، وتحديث `README.md`، وتصحيح docstring الـ`/health`.
- تأكيد إن `.env.example` وCORS/env في `backend/app/main.py` **منصّة-agnostic**: مجرد متغيرات بيئة بيقراها FastAPI، مفيش أي افتراض خاص بـRender.

**ملفات اتعملت/اتعدلت:**
- `render.yaml` — محذوف
- `backend/Procfile` — جديد: start command (Railpack يكتشفه تلقائياً)
- `docs/Tech-Stack.md` — §8 بقى Railway + trade-off الـfree credit
- `README.md` — Railway بدل Render
- `backend/app/main.py` — docstring الـhealth لـRailway
- `docs/PROGRESS.md` — entry ده

**الحالة:** ✅ تم (docs/config فقط — نشر Railway الفعلي يدوي)

---

## 2026-12-05 — Login: اختصار حساب Sales demo + تلميح الإيميل الدائم

**تم:**
- إضافة زر `Fill Sales demo credentials` (secondary / sm) في صفحة الدخول بيملأ إيميل وباسورد حساب Sales فقط، من غير ما يبعت الفورم — الزائر لسه بيضغط `Sign in` بنفسه.
- إضافة تلميح دائم تحت الفورم (`text-xs text-muted`) بيعرض **الإيميل فقط** (`sales@reelestate.demo`) — الباسورد مش ظاهر في أي نص ثابت.
- مصدر الحقيقة الوحيد للكريدنشيالز هو `docs/demo-accounts.md`: سكربت build-time (`scripts/generate-demo-account.mjs`) بيقرا منه صف Sales وبيولّد `features/auth/demoAccount.generated.ts`. الزر والتلميح بيستخدموا نفس الـgenerated object (مفيش نسخة يدوية تانية).
- صفحة `/login` (Server Component) هي اللي بتستورد الـgenerated account وتمرّره لـ`LoginForm` كـprop — Admin/HR مش بيوصلوا للـcomponent ولا للـDOM خالص.
- إضافة نسخ en/ar للنصوص، مع `dir="ltr"` على الإيميل عشان يظهر صح في الواجهة العربية.
- إضافة اختبارات Node (`node --test`) للـparser، ولمزامنة الـgenerated file مع الـdocs، وللتأكد إن إيميلات Admin/HR مش بتتسرّب للـgenerated config.

**ملفات اتعملت/اتعدلت:**
- `frontend/scripts/demoAccounts.mjs` — parser لجدول `docs/demo-accounts.md`
- `frontend/scripts/generate-demo-account.mjs` — مولّد `demoAccount.generated.ts` من الـdocs (بيشتغل قبل `dev`/`build`)
- `frontend/scripts/demoAccounts.test.mjs` — اختبارات parser + sync + عدم تسريب Admin/HR
- `frontend/features/auth/demoAccount.generated.ts` — ملف متولّد (Sales فقط)
- `frontend/features/auth/types.ts` — نوع `DemoAccount`
- `frontend/features/auth/components/LoginForm.tsx` — زر الملء + التلميح الدائم + رسالة تأكيد a11y
- `frontend/app/[locale]/(auth)/login/page.tsx` — تمرير حساب Sales للفورم
- `frontend/messages/en.json` / `frontend/messages/ar.json` — نصوص الزر/التلميح
- `frontend/package.json` — سكربتات `generate:demo` و`predev` و`prebuild` و`test`
- `docs/PROGRESS.md` — entry ده

**ملاحظات/قرارات اتاخدت أثناء التنفيذ:**
- **تنبيه (متغطّاش/ماتصلّحش عمداً):** صف **Admin** في `docs/demo-accounts.md` لسه مكتوب فيه `Demo@2026!`، لكن الباسورد اتغيّر برّه الـdocs — فالملف stale بالنسبة لـAdmin. الحساب ده **مش مستخدم** في شاشة الدخول (Sales فقط)، والملف نفسه خارج نطاق المهمة فماتعدّلش.
- الـgenerated file بيتم توليده قبل كل build/dev؛ لو `docs/demo-accounts.md` مش موجود في بيئة البناء (مثلاً Vercel root = `frontend`) السكربت بيسيب النسخة المتولّدة المرفوعة بدل ما يفشل البناء.
- التحقق من production build اتعمل بـNext (webpack/Turbopack) مع mock لـGoogle Fonts لأن بيئة التنفيذ مش بتوصل `fonts.googleapis.com`؛ ده قيد بيئة مش متعلق بالتغيير.
- تم التأكد إن تسجيل الدخول بـSales credentials فعلاً ناجح عبر Supabase Auth (`sales@reelestate.demo`)، وإن الإيميل ظهر في HTML الـproduction للّغتين من غير Admin/HR.

**الحالة:** ✅ تم

---

## 2026-12-15 — عزل حالة كل turn + not-found guard + مصادر الدور الحالي

**تم:**
- إضافة `reset_turn_state` كأول node في أي `/chat` جديد (قبل `load_history`) بيمسح `history` و`standalone_question` و`decided_category` و`is_general` و`permission_result` و`denial_message` و`retrieved_chunks` و`retrieval_ok` و`answerable` وحقول الـtool/action، ويسيب حقول الإدخال (`user_id`, `role`, `question`, `conversation_id`, `model`) زي ما هي. القيم الافتراضية بقت في `new_turn_state_defaults()` في `state.py` وبتتستخدم في الـreset وفي input الـ`/chat` مع بعض. الاستئناف من `/approve` بيبدأ من `tool_gate` فمابيعدّيش من الـreset.
- `_await_outcome` بقى بيتخطى أول `values` snapshot لأن LangGraph بيبعته قبل أي node وبيضم الـinput على الـcheckpoint القديم؛ من غير ده كان outcome قديم (مثلاً `is_general=True` أو `retrieval_ok=True`) ممكن يرجّع الدور الجديد بدري بحالة الدور اللي فات.
- `respond` بقى بيمسك prefix الرد لو لسه ممكن يكون `NOT_FOUND_MESSAGE`؛ لو الرد النهائي طلع الـnot-found بالظبط بيعمل إعادة واحدة بس ببرومبت أشد، ولو الإعادة برضه not-found بيبعت الرسالة الحتمية مرة واحدة. الحد الأقصى محاولتين إجمالاً للرد (بدون استهلاك quota زيادة).
- المصادر بقت بتتحسب في `chat.py` من الدور الحالي بس، وبتفضى للرد العام ولأي رد `NOT_FOUND_MESSAGE` ولأي حالة مش grounded؛ نفس القائمة بتتحفظ وبتتبعت في `done`.
- root-cause لمشكلة payment plans: الـchunks في الداتابيز سليمة (الجدول والعناوين موجودين) والدرجات عدّت الـrelevance gate (0.71)، لكن المستند بيقول "الوحدات السكنية" ومفيهوش ذكر صريح لـvillas؛ الـprompt القديم كان بيرفض بمجرد عدم وجود إجابة حرفية، وكان فيه تعارض بين قاعدة اللغة وقاعدة رسالة not-found الثابتة. اتحدّث الـprompt يوضح إنه يجاوب أي جزء مدعوم من الـcontext (بما فيه الجداول/اللغة المختلفة)، وإن رسالة not-found هي الاستثناء الوحيد لقاعدة اللغة، مع تعليمات retry الأشد.
- إضافة `backend/scripts/test_turn_isolation.py` يغطي الـreset، ترابط الـgraph، دور تاني على نفس الـthread، تخطي أول `values` snapshot في `_await_outcome`، not-found retry (بما فيه split tokens وempty stream)، ومصادر الردود العامة/not-found. وأضيف للسكريبتات الأوفلاين في CI.

**ملفات اتعملت/اتعدلت:**
- `backend/app/agent/state.py` — الأنواع optional للحقول اللي بتترجع None بعد الـreset
- `backend/app/agent/nodes.py` — `reset_turn_state` + not-found guard + streaming buffer + retry prompt
- `backend/app/agent/graph.py` — `START → reset_turn_state → load_history`
- `backend/app/api/chat.py` — `_sources_for_answer` وربطها بالـsaving/SSE
- `backend/app/llm/prompts.py` — قواعد grounding أوضح + تعليمات retry الأشد
- `backend/scripts/test_turn_isolation.py` — اختبارات أوفلاين جديدة
- `.github/workflows/ci.yml` — تشغيل `test_turn_isolation` مع اختبارات backend الأوفلاين
- `docs/PROGRESS.md` — entry ده

**ملاحظات/قرارات اتاخدت أثناء التنفيذ:**
- مفيش تغيير في أسماء/شكل SSE ولا في عقد `/approve`، ومفيش dependency جديدة ولا migration.
- التحقق المحلي: `py_compile` عدّى، وسكريبت `test_turn_isolation` كله عدّى محلياً مع stubs لوحدات `psycopg`/`psycopg_pool` (عشان الـimport المباشر لـ`app.agent.graph` لسه متوقف بسبب Application Control DLL block على `psycopg_binary._psycopg` / `ormsgpack`)؛ لازم يتشغّل من غير stubs في CI أو WSL كتحقق نهائي للـimport الحقيقي.

**الحالة:** تم

---

## 2026-12-16 — طلب الإجراء reachable + pending approval/incomplete في تفاصيل المحادثة

**تم:**
- root-cause: `decide_category` كان بيرجّع `general` لطلبات الإجراء الطبيعية زي "محتاج أعمل تذكرة IT"، و`route_after_category` بيودّي `general` لـ`general_response` فبيتخطى `check_permission` و`select_action` و`tool_gate`. الـkeyword triggers كانت موجودة في `select_action` بس ومش بتتنادى في المسار ده. اتأكد من محادثات محفوظة (الرد كان "راجع فريق الدعم").
- `decide_category` بقى بيفحص الـtool deterministic **قبل** نداء الـcategory LLM: `select_tool` بيستخدم `ToolSpec.matches` اللي بقى محتاج trigger keyword + action cue ومن غير info cue (عشان "إزاي أفتح تذكرة؟" يفضل معلومات). طلب الإجراء الواضح بيرجّع `pending_tool` و`is_general=False` ويعدي على نفس مسار الصلاحية/الاختيار/الـgate بدون أي LLM call إضافي؛ السؤال العادي/المعلومات لسه بيتصنّف بالـLLM زي الأول.
- `ToolSpec` زاد عليه `allowed_roles` (`None` = كل الأدوار)، و`check_tool_permission` بيرجّع رسالة رفض واضحة. `check_permission` بيفحص صلاحية الـtool قبل أي approval (حاليًا `create_it_ticket` من غير تقييد — مفيش تقييد موثّق في الـPRD)، و`select_action` بيعيد استخدام `pending_tool` اللي اتحدد في `decide_category` بدل ما يعيد الاختيار.
- `GET /conversations/{id}` بقى async وبيضيف: `pending_approval: {tool, arguments} | null` و`has_pending_approval: bool` — مصدرهم `graph.aget_state` + `snapshot.next` + `snapshot.interrupts` (نفس فحص `/approve`)؛ و`last_turn_incomplete: bool` = آخر رسالة user ومفيش pending. مفيش DB marker ولا migration ولا تغيير في عقد 404/SSE/`/approve`.
- إضافة `backend/scripts/test_action_routing_pending.py` (real graph + InMemorySaver، الـLLM/retriever/tool run متعمولهم patch): طلب إجراء إنجليزي/عربي → interrupt بدون category call، سؤال معلومات → general بدون tool، approve ينفّذ مرة واحدة بهوية الـauth ثم 409، cancel مفيش تنفيذ، role مرفوض قبل approval، وتفاصيل المحادثة pending/incomplete/404. أضيف لسكريبتات CI الأوفلاين.

**ملفات اتعملت/اتعدلت:**
- `backend/app/agent/tools.py` — action/info cues، `is_action_request`، `allowed_roles`، `check_tool_permission`، `ToolSpec.matches`
- `backend/app/agent/nodes.py` — deterministic tool intent في `decide_category` + فحص tool في `check_permission` + reuse في `select_action`
- `backend/app/api/conversations.py` — `PendingApproval`، الحقول الجديدة، `aget_state`، `run_in_threadpool`
- `backend/scripts/test_action_routing_pending.py` — اختبارات أوفلاين جديدة
- `.github/workflows/ci.yml` — تشغيل الاختبار الجديد مع offline backend tests
- `docs/Tech-Stack.md` و`docs/Architecture.md` — توثيق الفلو والحقول الجديدة
- `docs/PROGRESS.md` — entry ده

**ملاحظات/قرارات اتاخدت أثناء التنفيذ:**
- مفيش تغيير في أسماء/شكل SSE ولا عقد `/approve`، ومفيش dependency جديدة ولا migration.
- `last_turn_incomplete` مشتق من الرسايل ومش بيفرّق بين دور لسه شغال (in-flight) ودور فشل؛ `has_pending_approval` هو الفاصل الحاسم للموافقة الحقيقية. successful retry بيمسح الحالة تلقائيًا لأن آخر رسالة تبقى assistant.
- التحقق المحلي: `py_compile` عدّى، والاختبار الجديد عدّى محلياً مع stubs لـ`langgraph.checkpoint.postgres`/`psycopg` بسبب Application Control DLL block؛ `ruff` مش متاح محلياً. الاختبارات الجديدة والقديمة محتاجة تشغيل غير stubbed في CI/WSL، ومفيش نداءات LLM حقيقية.

**الحالة:** تم التنفيذ والتحقق الأوفلاين محلياً؛ التحقق النهائي في CI/WSL مطلوب

---

## 2026-12-16 — ربط الـfrontend بحالة الموافقة/الرد الناقص + إصلاح New chat والتنقل بين المحادثات

**تم:**
- الـfrontend بقى بياخد حالة الموافقة والرد الناقص من حقول الـbackend (`pending_approval`/`has_pending_approval`/`last_turn_incomplete`) بدل تخمين الموافقة من آخر رسالة user. اتشال `recoveryOnly`، والموافقة المجهولة بقت قابلة للإلغاء فقط، والموافقة بـ`create_it_ticket` هي الوحيدة القابلة للموافقة.
- أي رد ناقص (`last_turn_incomplete`) بيظهر تنبيه واضح فوق شريط الإدخال بالعربي والإنجليزي مع طلب إعادة إرسال السؤال. مفيش retry تلقائي لأن مفيش endpoint إعادة توليد في الـbackend، وإعادة الإرسال التلقائي كانت هتكرر رسالة المستخدم المحفوظة.
- اتضاف `ChatSessionProvider` في `app/[locale]/(chat)/layout.tsx` و`ChatPanel` مشترك للصفحتين، فالجلسة تفضل mounted بين `/chat` و`/chat/{id}`؛ الـURL بيتحدث بعد أول رد من غير remount ولا إعادة جلب history.
- `useChat` اتعاد بناؤه بإدارة session/version + `AbortController`: تبديل المحادثة أو بدء New chat يلغي الـstream الحالي، يفكّ قفل الـcomposer، يفضّي الرسايل والتنبيه، ويمنع أي chunks قديمة من التأثير على المحادثة الجديدة. زر New chat بيفضّي المحادثة حتى لو الـroute الحالي `/chat`.
- اختبارات `node --test` جديدة لـ`conversationSnapshotFromDetail` و`conversationIdFromChatPath`: عدم اختراع موافقة من رسالة user فقط، عرض تفاصيل الموافقة الحقيقية، fallback الإلغاء عند flag بدون تفاصيل، إظهار incomplete بدون موافقة، وتمييز `/chat` من `/chat/{id}`.

**ملفات اتعملت/اتعدلت:**
- `frontend/features/chat/hooks/useChat.ts` — session/abort guards، history من snapshot الـbackend، incomplete notice
- `frontend/features/chat/lib/conversationHistory.ts` و`frontend/features/chat/lib/chatRoute.ts` — mapping وroute parsing
- `frontend/features/chat/components/ChatSessionProvider.tsx` و`ChatPanel.tsx` — جلسة مشتركة وواجهة مشتركة
- `frontend/features/chat/components/ChatComposer.tsx` و`ApprovalPrompt.tsx` — تنبيه incomplete وموافقات backend-driven
- `frontend/features/conversations/api/conversations.ts` و`frontend/features/chat/types.ts` — حقول وتypes
- `frontend/store/chatStore.ts` و`frontend/components/shared/Sidebar.tsx` — `startNewChat` وإعادة الضبط
- `frontend/app/[locale]/(chat)/layout.tsx` وصفحتي `chat` و`chat/[conversationId]` — provider مشترك وصفحات رقيقة
- `frontend/messages/en.json` و`frontend/messages/ar.json` — نصوص التنبيه وحذف نصوص recovery غير المستخدمة
- `frontend/scripts/chatState.test.mjs` — اختبارات `node --test`
- `docs/PROGRESS.md` — entry ده

**ملاحظات/قرارات اتاخدت أثناء التنفيذ:**
- مفيش تغيير في الـbackend ولا أسماء/عقد SSE ولا dependency جديدة ولا commit.
- استثناءات lint محلية مقصودة (`react-hooks/set-state-in-effect`) عند إعادة ضبط الحالة المتزامنة مع تغيّر route/New chat، لأنها مزامنة مع location خارجي وليست derived state.
- التحقق المحلي: `npm test` (8/8)، `npm run lint`، و`npx tsc --noEmit` كلهم عدّوا. تحذير Node عن `MODULE_TYPELESS_PACKAGE_JSON` مجرد overhead للـ`.ts` imports في الاختبارات ومش فشل.
- التحقق التفاعلي في المتصفح (أول رد ثم URL بدون reload، New chat، تبديل محادثة أثناء stream، موافقة معلقة قديمة/جديدة، incomplete) لسه محتاج تشغيل يدوي/E2E.

**الحالة:** التنفيذ والفحوصات الثابتة تمت؛ اختبار المتصفح اليدوي/E2E مطلوب

---

## 2026-12-16 — تنظيف Sources وتفضيل الموديل وأخطاء الـstream في الـfrontend

**تم:**
- **Sources:** الـbadges بقت badge واحد لكل `doc_id + version` مهما تعددت الـchunks. الـbadge بقى `<button>` فيه `aria-expanded`/`aria-controls` ويفتح region مرتبط يعرض اسم المستند والإصدار وعدد المقاطع المستخدمة والأقسام الفريدة المستخرجة من `section` metadata (مع fallback واضح لو مفيش تفاصيل أقسام). الـUI بيستخدم tokens الـDesign-System ويدعم RTL/الوضع الليلي، والـdoc title والأقسام عليها `translate="no"`.
- **Model preference:** اختيار الموديل بقى يتخزن لكل مستخدم في `localStorage` بمفتاح `company-ai-assistant:chat-model:v1:{userId}` عن طريق `useModels`، ويرجع تلقائياً عند تحميل القائمة لو لسه متاح. لو المحفوظ اختفى بيتم fallback لأول موديل متاح مع تحديث التفضيل وإظهار تنبيه `modelChanged`؛ لو التخزين متاحش (blocked/private mode) الاختيار بيفضل شغال in-memory. مسار 422 فاضل بعرض `notices.modelUnavailable` بتاعه من غير ما يتغير عقد SSE.
- **Stream errors:** `event: error` بقى يتصنف من نصه إلى `emptyAnswer` / `modelFailed` / `retrievalFailed` / `generic` (تطابق تام مع رسائل الـbackend المعروفة فقط)، والـUI بيعرض رسالة محلية محددة لكل نوع في العربي والإنجليزي بدل الرسالة العامة، وأي نص تقني/غير معروف بيتعرض كـ`generic` من غير تسريب نص الـbackend.
- اختبارات `node --test` جديدة في `frontend/scripts/chatLogic.test.mjs` لتجميع المصادر (بما فيها نفس المستند بإصدارين وsection metadata بأشكال مختلفة)، تخزين الموديل لكل مستخدم وfallback وحالات التخزين الممنوع، وتصنيف أخطاء الـstream.

**ملفات اتعملت/اتعدلت:**
- `frontend/features/chat/components/MessageBubble.tsx` — badges المصادر القابلة للفتح بالتفاصيل + عرض الأخطاء المصنفة
- `frontend/features/chat/hooks/useModels.ts` و`frontend/store/chatStore.ts` — استرجاع/حفظ تفضيل الموديل لكل مستخدم و`modelChanged`
- `frontend/features/chat/hooks/useChat.ts` و`frontend/features/chat/types.ts` — `modelChanged` في `ChatNotice`، تصنيف `error` event، و`errorKind` على الرسالة
- `frontend/features/chat/components/ChatPanel.tsx` و`ChatComposer.tsx` — تمرير/عرض تنبيه تغيّر الموديل
- `frontend/features/chat/lib/sources.ts` و`modelPreference.ts` و`chatErrors.ts` — المنطق النقي القابل للاختبار
- `frontend/scripts/chatLogic.test.mjs` — الاختبارات الجديدة
- `frontend/messages/en.json` و`frontend/messages/ar.json` — نصوص تفاصيل المصادر والتنبيه والأخطاء المحددة (وحذف `errors.model` القديم)
- `docs/PRD.md` و`docs/Design-System.md` — توثيق سلوك المصادر وتفضيل الموديل
- `docs/PROGRESS.md` — entry ده

**ملاحظات/قرارات اتاخدت أثناء التنفيذ:**
- مفيش تغيير في الـbackend ولا أسماء/عقد SSE ولا API ولا migration ولا dependency جديدة ولا commit. مالمسناش `ChatSessionProvider` ولا الراوتينج ولا الـsidebar ولا منطق الموافقة.
- تعارض موثّق: الـPRD/Design-System كانوا بيوصفوا source badge إنه قابل للضغط، لكن الكود الفعلي كان `<li>` ثابت فيه tooltip بس. اتصلح لـbutton حقيقي مع region مرتبط، من غير tooltip-only (أفضل للكيبورد واللمس).
- تكرار أسماء المستندات جوه نص الإجابة مش مشكلة frontend: `MarkdownContent` بيعرض النص كما هو، والتعليمات في `backend/app/llm/prompts.py` بتطلب ذكر عنوان المستند بعد كل claim. الحل لو مطلوب يبقى في الـprompt/الموديل مش في الـUI.
- الـSSE `event: error` بيبعت `message` بس من غير `code`/`type`، والـbackend بيحوّل أخطاء OpenRouter كلها (بما فيها rate limit) لرسالة `MODEL_ERROR_MESSAGE`؛ فالـUI يقدر يميز الأنواع المعروفة بالنص فقط ومش قادر يفصل rate limit عن غيره. HTTP 422 لسه له مسار `modelUnavailable` مختلف.
- `ux-writing` مش متاح منه غير `SKILL.md` (referenced voice-tone kit مش موجود)؛ تم اتباع مبادئ الـskill في النصوص. Web Interface Guidelines اتجابت واتراجع عليها التغييرات؛ مفيش findings جديدة في النطاق المعدّل.
- التحقق المحلي: `npm test` (14/14)، `npm run lint`، `npx tsc --noEmit`، و`npm run build` كلهم عدّوا.
- مفيش DOM/react test renderer ضمن الاعتماديات، فمفيش hook-mount tests للـ`useModels`/`useChat` من غير dependency جديدة؛ البديل اختبارات للمنطق النقي + checklist يدوي.

**الحالة:** التنفيذ والفحوصات الثابتة تمت؛ اختبار المتصفح اليدوي/E2E لتفضيل الموديل بين المستخدمين، تفضيل محفوظ اختفى، رسائل أخطاء SSE، وسلوك source chips بالكيبورد/RTL/الوضع الليلي لسه مطلوب

---

## 2026-12-16 — Backend: إعادة تسمية/تثبيت/حذف نهائي للمحادثات

**تم:**
- **Migration 008 (`migrations/008_conversation_management.sql`):** عمود `conversations.pinned_at` (nullable timestamptz) + index `idx_conversations_user_list` على `(user_id, pinned_at desc nulls last, created_at desc)`. الـmigration idempotent ومفيش تغيير في RLS policies: `conversations_select_owner`/`conversations_update_owner` بيغطوا العمود الجديد، والحذف backend-only عن قصد (مفيش policy DELETE لـauthenticated).
- **Store (`app/db/conversation_store.py`):**
  - `ConversationSummary` زاد فيه `pinned: bool = False` (متوافق مع الاختبارات/العملاء القدام).
  - `list_conversations` بيرتّب `pinned_at DESC NULLS LAST, created_at DESC, id DESC` — المثبّتة الأول والأحدث تثبيتاً، وبعدها الأحدث إنشاءً.
  - `update_conversation(conversation_id, user_id, title=..., pinned=...)`: UPDATE واحدة بشرط الملكية؛ `pinned=None` بيسيب الحالة، `True` يستخدم `COALESCE(pinned_at, now())` (تثبيت idempotent)، `False` يفضيها.
  - `delete_conversation(conversation_id, user_id)`: في transaction واحدة (`sessionmaker.begin`) بيمسح المحادثة بشرط `id + user_id` (والرسايل cascade)، وبعدها `checkpoint_writes`/`checkpoint_blobs`/`checkpoints` لنفس `thread_id = conversation_id`. أي فشل = rollback للكل؛ محادثة غير مملوكة بترجع `False` من غير لمس الـcheckpoints.
- **API (`app/api/conversations.py`):** `PATCH /conversations/{id}` لتعديل `title` (trim، 1..200 حرف) و/أو `pinned` (لازم حقل واحد على الأقل؛ null صريح/فاضي/طويل = 422؛ 404 لغير المالك)، و`DELETE /conversations/{id}` (204، 404 لغير المالك). الحذف بياخد نفس `thread_lock` المشترك مع `/approve` (`app/core/thread_locks.py`) عشان مايتنفذش بالتوازي مع resume شغال.
- **العنوان التلقائي:** بيحصل بس عند إنشاء المحادثة في `/chat` (`create_conversation` insert)؛ الأدوار الجاية بتضيف رسايل بس، فإعادة التسمية اليدوية عمرها ما تتكتب فوقها.
- **اختبارات أوفلاين:** `scripts/test_conversation_management.py` (ترتيب pinned، validation، PATCH/DELETE ownership، معاملة الحذف والـcheckpoints، وعدم overwrite للعنوان في الأدوار الجاية) + إضافته لـCI.

**ملفات اتعملت/اتعدلت:**
- `backend/app/db/migrations/008_conversation_management.sql` (جديد)
- `backend/app/core/thread_locks.py` (جديد — القفل المشترك بين `/approve` والحذف)
- `backend/app/db/conversation_store.py` و`backend/app/db/schema.sql`
- `backend/app/api/conversations.py` و`backend/app/api/chat.py`
- `backend/scripts/test_conversation_management.py` و`.github/workflows/ci.yml`
- `docs/PRD.md` و`docs/Tech-Stack.md` و`docs/Architecture.md` و`README.md` و`docs/PROGRESS.md`

**ملاحظات/قرارات:**
- مفيش audit_logs لإعادة التسمية/التثبيت/الحذف (المحادثات ملك الموظف ومش ضمن actions الـaudit المعتمدة).
- مفيش تغيير في عقد SSE أو pending approval؛ الحذف بيمسح الـinterrupt/checkpoint للمحادثة بدل ما يسيبه يتيم.
- القفل in-process بيحمي worker واحد (زي الموجود)؛ race الـ`/chat` المتزامن عبر workers لسه في الـBacklog. migration 008 **لسه ما اتنفّذتش على Supabase** ولازم تتنفّذ يدوياً.

**الحالة:** التنفيذ واختبارات الأوفلاين تمت؛ migration 008 محتاج تنفيذ على Supabase، ومفيش DB integration test اتعمل في البيئة دي.

---

## 2026-12-16 — Frontend: إدارة المحادثات (إعادة تسمية/تثبيت/حذف)

**تم:**
- **قائمة إجراءات:** كل صف محادثة في الـsidebar بقى فيه زرار 3 نقط بيفتح `Menu` مشترك (`role="menu"`) فيه Rename وPin/Unpin وDelete. القائمة بتترسم في portal على `body` عشان transform/overflow الـsidebar مايقصّوهاش، وبتتحسب RTL/LTR وتفتح فوق لو المساحة تحت مش كفاية. الكيبورد مدعوم (أسهم/Home/End/Escape/Tab مع رجوع الـfocus للزرار)، والعنصر المعطّل أثناء الطلب بيتجاهل الضغط.
- **API types:** `ConversationSummary` زاد فيه `pinned`، واتضافت `updateConversation` (PATCH) و`deleteConversation` (DELETE مع اعتبار 404 نجاح لأن المحادثة مش موجودة خلاص).
- **تثبيت تفاؤلي:** التثبيت بينقل المحادثة فوراً لأول مجموعة المثبّتة، وإلغاء التثبيت بيرجّعها لمكانها حسب `created_at DESC`/`id DESC` زي ترتيب الـbackend، ولو الطلب فشل بيحصل rollback مع رسالة خطأ محددة لكل إجراء. المثبّتة بتظهر تحت heading "Pinned"/"المثبّتة" وبعدها باقي المحادثات، ومفيش heading فاضي.
- **إعادة التسمية:** مودال فيه حقل عنوان مسبوق بعنوان المحادثة الحالية، تحقق inline: trim، ممنوع فاضي، وحد أقصى 200 code point (مطابق لعدّ Python)، مع أخطاء محددة للفشل/404. الحفظ بيحدّث الصف من رد الـPATCH من غير إعادة جلب القائمة.
- **الحذف:** مودال تأكيد بيعرض اسم المحادثة وتحذير إن الحذف نهائي ومش قابل للتراجع، مع loading أثناء الطلب؛ الفشل بيسيب العنصر ويعرض رسالة جوه المودال. حذف محادثة غير مفتوحة مش بيلمس المحادثة المفتوحة. حذف المحادثة المفتوحة بينادي `prepareForDeletion` (يلغي الـstream الحالي، يبطل callbacks القديمة، ويفك pending approval) قبل الـDELETE، وبعد النجاح بينقل لمحادثة جديدة فاضية.
- **Provider:** `ChatSessionProvider` اتنقل حوالين `AppShell` في `(chat)/layout.tsx` عشان `ConversationList` في الـsidebar توصل للجلسة، مع `useOptionalChatSession` عشان صفحات الـadmin (بره الـprovider) تفضل شغالة.
- **Bug fix:** فشل التحميل الأول للقائمة بقى يعرض رسالة الخطأ بدل ما يفضل على "Loading conversations…" للأبد.
- **Tests:** 9 اختبارات `node --test` جديدة للمنطق النقي (تجميع/ترتيب، pin/unpin + rollback، merge، حذف، deletion effect، تحقق العنوان بعدّ الـcode points) + نصوص en/ar.

**ملفات اتعملت/اتعدلت:**
- `frontend/features/conversations/api/conversations.ts` — `pinned` + `updateConversation`/`deleteConversation`
- `frontend/features/conversations/lib/conversationList.ts` (جديد) — التجميع/الترتيب/الـvalidation/deletion effect
- `frontend/features/conversations/hooks/useConversations.ts` (جديد) — تحميل القائمة وإجراءات pin/rename/delete مع optimistic rollback
- `frontend/features/conversations/components/ConversationItem.tsx` و`ConversationList.tsx` — زرار القائمة، مجموعات Pinned، المودالز، رسائل الخطأ
- `frontend/features/conversations/components/RenameConversationModal.tsx` و`DeleteConversationModal.tsx` (جديد)
- `frontend/components/ui/Menu.tsx` (جديد) و`icons.tsx` (`MoreIcon`/`PinIcon`)
- `frontend/components/ui/Modal.tsx` و`Input.tsx` — `initialFocusRef` ودعم `ref` لحقل الإدخال
- `frontend/features/chat/hooks/useChat.ts` و`ChatSessionProvider.tsx` و`app/[locale]/(chat)/layout.tsx` — `prepareForDeletion`/`isConversationActive`/optional hook ونقل الـprovider
- `frontend/messages/en.json` و`ar.json` — نصوص القائمة والمودالز والأخطاء
- `frontend/scripts/conversationManagement.test.mjs` (جديد) — اختبارات الإدارة
- `docs/PRD.md` و`docs/Design-System.md` و`docs/Tech-Stack.md` و`docs/PROGRESS.md` — التوثيق والـentry

**ملاحظات/قرارات:**
- مفيش تغيير في الـbackend ولا API contracts ولا SSE ولا dependency جديدة ولا migration جديدة ولا commit. الـbackend كان جاهز من المهمة السابقة؛ **migration 008 لسه لازم تتنفّذ على Supabase** وإلا أي قراءة/تعديل يعتمد على `pinned_at` هيفشل.
- `Menu` اتضاف كـcomponent مشترك في `components/ui` لأنه action menu مختلف عن `Dropdown` (listbox اختيار)، والمودالز بتترسم في portal برضه عشان الـsidebar الموبايل عليه transform.
- الحذف النهائي مش فيه Undo عن قصد (قرار الـPRD)؛ استخدمنا مودال تأكيد بأسلوب `DeleteEmployeeConfirm`. 404 في الحذف بيتعامل كنجاح، وفي إعادة التسمية بيهمسج رسالة إن المحادثة مش موجودة.
- التحقق المحلي: `npm test` (23/23)، `npm run lint`، `npx tsc --noEmit`، و`npm run build` كلهم عدّوا. تحذير Node عن `MODULE_TYPELESS_PACKAGE_JSON` مجرد overhead للـ`.ts` imports في الاختبارات ومش فشل.
- اختبار المتصفح اليدوي/E2E لسه مطلوب: قائمة الإجراءات بالكيبورد واللمس، RTL/الوضع الليلي، تثبيت/فك تثبيت مع فشل الشبكة، إعادة التسمية/الحذف، وحذف محادثة مفتوحة أثناء streaming أو pending approval.

**الحالة:** التنفيذ والفحوصات الثابتة تمت؛ اختبار المتصفح اليدوي/E2E وتنفيذ migration 008 على Supabase مطلوبين

---

## 2026-12-16 — Database: تطبيق migration 008 + migration runner

**تم:**
- **تطبيق migration 008:** `008_conversation_management.sql` اتنفذت على قاعدة بيانات المشروع (Supabase) عبر `DATABASE_URL` من `backend/.env`؛ العمود `conversations.pinned_at` (nullable timestamptz) والـindex `idx_conversations_user_list` على `(user_id, pinned_at DESC NULLS LAST, created_at DESC)` موجودين والـindex valid. مفيش تغيير في RLS: `conversations` عليها RLS enabled وpolicies `insert_owner`/`select_owner`/`update_owner` زي ما هي (مفيش DELETE policy).
- **Migration runner جديد:** `backend/scripts/apply_migrations.py` بيقرا `backend/app/db/migrations/*.sql` بالترتيب، بيسجّل المطبّق في `public.app_migrations` (عليه RLS مفعّل ومفيش grants لـ`anon`/`authenticated`)، بيعمل baseline لـ001–007 (اللي اتطبقت يدويًا قبل وجود الـrunner) من غير إعادة تنفيذهم، بينفذ كل migration معلّقة في transaction واحدة مع تسجيلها، وبيوقف عند أول خطأ. إعادة التشغيل idempotent (`no pending migrations`) ومابيطبعش `DATABASE_URL` ولا أي secrets.
- migration 008 كانت آخر خطوة مطلوبة عشان backend/frontend conversation management يشتغلوا على Supabase.

**ملفات اتعملت/اتعدلت:**
- `backend/scripts/apply_migrations.py` (جديد)
- `README.md` — تصحيح مسار الـmigrations إلى `backend/app/db/migrations/` وإضافة أمر التطبيق
- `docs/Tech-Stack.md` — توثيق الـrunner وطريقة الاستخدام
- `docs/PROGRESS.md` — الـentry ده

**التحقق:**
- قبل التطبيق (قراءة فقط): `conversations` = 38 صف، `messages` = 118 صف، وعمود `pinned_at` والـindex وجدول `public.app_migrations` مش موجودين.
- بعد التطبيق: `conversations` = 38 صف، `messages` = 118 صف (بدون تغيير)، `pinned_at` nullable و0 صفوف معمولها backfill (NULL طبيعي)، والـindex valid/ready.
- `public.app_migrations` فيه 001..008، وعليه RLS enabled ومفيش grants لـ`anon`/`authenticated`، وإعادة تشغيل `python -m scripts.apply_migrations` طلعت `no pending migrations`.
- `ruff check scripts/apply_migrations.py` عدّى.
- ملاحظة: اختبار DB integration للـAPI محتاج تشغيل مع السيرفر/MCP؛ والـmigration نفسها متطبقة ومتحققة.

**الحالة:** migration 008 متطبقة على Supabase والـrunner جاهز؛ مفيش commit (مطلوب).

---

## 2026-12-16 — Backend: فلترة موديلات OpenRouter + fallback/quarantine + cache resilient

**تم:**
- **فلترة مؤهلة صارمة في `app/llm/openrouter_client.py`:** الموديل لازم يكون مجاني فعلاً (كل `pricing` = 0 و`prompt`/`completion` موجودين صريحين، مفيش `overrides`، وأي بند زي `request`/`web_search` غير صفر يستبعده)، نصّي الإدخال والإخراج، `"tools"` في `supported_parameters`، و`context_length >= 65,536` (أسوأ grounded prompt محسوب من الحدود الفعلية ≈49,800 tokens + هامش tokenizers). الردود الناقصة/الغريبة بتتخطّى بدل ما تفشل القائمة كلها.
- **ترتيب ثابت وافتراضي حتمي:** القائمة مرتبة بـ`(-context_length, id)`؛ أول عنصر هو الافتراضي في الواجهة بدل الاعتماد على ترتيب OpenRouter المتغيّر.
- **Cache resilient:** TTL خمس دقايق زي قبل، مع خدمة آخر قائمة ناجحة (stale) لو refresh فشل لحد ساعة كحد أقصى ثم رفع الخطأ؛ الـcache بيرجّع copies عشان الكولر مايعدّلش القائمة المخزنة. `force_refresh=True` بيتخطّى الـTTL بس لسه بيستفيد من الـstale عند الفشل.
- **Runtime fallback محدود:** `complete_chat` و`stream_chat_completion` بيختاروا الموديل المطلوب ثم بدائل مؤهلة — بحد أقصى 3 موديلات في النداء. الـfallback بيحصل على 429/5xx/شبكة/رد فاضي أو stream فاضي **قبل أول token فقط**؛ بعد ما يتبعت token مفيش retry/fallback لنص مكرر. أخطاء 400/401/403 بترجع فوراً بدون fallback.
- **Quarantine مؤقت:** الموديل اللي يفشل مؤقتاً بيتخطّى لدقيقتين في الاختيار والافتراضي والـfallback، والنجاح بيشيله من الـquarantine. كل الموديلات quarantined → محاولة واحدة بس بدل loop على الكل في retries.
- **Eval alignment:** `scripts/evaluate_ragas.py` بقى يختار موديل التوليد وقت التشغيل من نفس `list_free_models()`/`choose_default_model()` بدل `GEN_MODEL` الثابت، ولو مفيش مؤهل يفشل برسالة واضحة؛ الاسم المختار بيتسجل في النتائج.
- **اختبارات أوفلاين:** `scripts/test_model_selection.py` الجديد يغطي الفلترة/الترتيب/حد الـcontext، TTL/stale/force refresh، الـquarantine والـcandidate order، fallback في complete/stream قبل أول token فقط، وربط `/chat` validation بالقائمة. اتضاف لـCI.

**ملفات اتعملت/اتعدلت:**
- `backend/app/llm/openrouter_client.py`
- `backend/scripts/evaluate_ragas.py`
- `backend/scripts/test_model_selection.py` (جديد)
- `.github/workflows/ci.yml`
- `docs/Tech-Stack.md` و`docs/PRD.md` و`docs/Evaluation.md` و`docs/PROGRESS.md`

**ملاحظات/قرارات:**
- مفيش تغيير في عقد `GET /models` (`id/name/context_length`) ولا SSE events ولا frontend ولا migration ولا dependency جديدة ولا commit؛ فلتر الـbackend كفاية إن الواجهة تفضل شغالة، والافتراضي بقى أول عنصر في القائمة المرتبة.
- `_MIN_MODEL_CONTEXT_LENGTH = 65,536` مختار من أسوأ حالة محسوبة (اعتبار متحفظ إن الـ10 history messages كلهم عند سقف 4096 tokens)؛ على OpenRouter الحالي أصغر موديل مؤهل context=100,000، فالحد مش بيستبعد حد من القائمة الحالية بس بيحمي من تغييرات مستقبلية.
- الـquarantine in-memory لكل worker (TTL دقيقتين) ومش persisted — مقصود لأنه transient failure مش حالة داتابيز.
- التحقق المحلي: `python -m scripts.test_model_selection` + كل اختبارات CI الأوفلاين عدّوا، و`ruff check --select E9,F63,F7,F82 app scripts` عدّى. فحص read-only على `/models` الحقيقي رجّع 14 موديل مؤهل بنفس الفلتر.

**الحالة:** التنفيذ والفحوصات الأوفلاين تمت؛ مفيش اختبار live chat/completions اتعمل (حفاظاً على الـquota)، ومفيش commit.

---

## 2026-12-16 — أكواد أخطاء SSE + تنبيه موديل الإجابة البديل + منع تكرار أسماء المستندات

**تم:**
- **عقد أخطاء SSE مغلق:** `app/core/chat_errors.py` بيحدد `rate_limited` / `model_failed` / `empty_answer` / `retrieval_failed` / `internal_error`. `event: error` بقى يبعت `{message, code}` مع إبقاء نص `message` القديم زي ما هو؛ 429 من OpenRouter بعد استنفاد بدائل الـfallback بيتصنّف `rate_limited`، وباقي فشل الموديل `model_failed`. الـfrontend بيصنّف بالـ`code` أولاً، ولو الكود مش موجود/غير معروف بيرجع لمطابقة النص القديم، وأي رسالة تقنية غير معروفة تفضل `generic` من غير تسريب. اتضافت رسالة rate-limit محددة عربي/إنجليزي.
- **موديل الإجابة الفعلي:** `stream_chat_completion` بقى يرجّع `ChatCompletionStream` عليه `model_used` (الموديل اللي بعت أول token فعلاً بعد أي fallback)؛ `respond`/`general_response` بيبعتوا `answer_model` داخلياً، و`done` بيضم `answered_model` اختياري. الـfrontend يقارنه بالموديل المختار وقت الإرسال ويعرض تنبيه `fallbackModelUsed` live-only فوق مربع الكتابة من غير تغيير التفضيل المحفوظ.
- **المصادر في نص الإجابة:** اتشال أمر الـprompt القديم بذكر عنوان المستند بعد كل claim (وكمان عبارة "with citations" في تعليمات الـretry)، واتستبدل بمنع تكرار أسماء المستندات/الإصدارات والأقواس المرجعية inline مع الإبقاء على قواعد grounding/اللغة/not-found/حقن الـprompt؛ المصادر تظهر كـchips تحت الرد.
- **اختبارات أوفلاين:** `backend/scripts/test_chat_contract.py` الجديد يغطي أكواد الأخطاء (429/فشل موديل/رد فاضي)، `answer_model` و`done.answered_model`، تمرير/توليد أكواد SSE، وعقد الـprompt. اتحدّثت توقعات `test_turn_isolation.py` و`test_model_selection.py` (تتبع `model_used`)، واتضافت اختبارات `node --test` لأولوية الـ`code`/الـfallback القديم وتنبيه الموديل البديل. السكريبت الجديد اتضاف لـCI.

**ملفات اتعملت/اتعدلت:**
- `backend/app/core/chat_errors.py` (جديد) و`backend/app/llm/openrouter_client.py` و`backend/app/agent/nodes.py` و`backend/app/api/chat.py` و`backend/app/llm/prompts.py`
- `backend/scripts/test_chat_contract.py` (جديد) و`backend/scripts/test_turn_isolation.py` و`backend/scripts/test_model_selection.py` و`.github/workflows/ci.yml`
- `frontend/features/chat/api/chat.ts` و`lib/chatErrors.ts` و`lib/modelPreference.ts` و`hooks/useChat.ts` و`components/ChatComposer.tsx` و`components/MessageBubble.tsx`
- `frontend/messages/ar.json` و`messages/en.json` و`frontend/scripts/chatLogic.test.mjs`
- `docs/Tech-Stack.md` و`docs/PRD.md` و`docs/Design-System.md` و`docs/PROGRESS.md`

**ملاحظات/قرارات:**
- مفيش تغيير في DB schema أو migrations أو عقد `/approve` أو `GET /models` أو dependencies جديدة، ومفيش commit. مفيش تفريق per-minute/per-day للـrate limit لأنه مش قابل للتحديد بثقة من خطأ OpenRouter.
- `answered_model` بيتبعت بس لما stream فعلي يبعت token؛ الردود الحتمية (capability/not-found بدون LLM/الموافقة) مش بتبعت الموديل، والتنبيه live-only فالـhistory بعد reload مش بيعرضه.
- اختبارات `test_chat_contract` + CI backend الأوفلاين + `test_general_query`/`test_query_rewrite` عدّوا، و`ruff --select E9,F63,F7,F82` عدّى. Frontend: `npm test` (25/25)، `npx tsc --noEmit`، `npm run lint`، و`npm run build` عدّوا. `test_agent_routing` timeout (مش من ضمن CI) ومش متحقق منه هنا.

**الحالة:** التنفيذ والفحوصات الثابتة تمت؛ اختبار المتصفح اليدوي/E2E لتنبيه الـfallback ورسالة rate limit لسه مطلوب.

---

## 2026-12-17 — Demo readiness: reset script + doc accuracy + model-list verification

**تم:**
- إضافة `backend/scripts/reset_demo_conversations.py`: dry run افتراضي بيطبع عدد المحادثات لكل حساب demo، و`--confirm` مطلوب للحذف الفعلي؛ بيطابق إيميلات `docs/demo-accounts.md` فقط، وبيعيد استخدام `conversation_store.delete_conversation` (المحادثة + الرسايل + checkpointer في transaction)، ومش بيلمس أي مستخدم/مستند/موظف تاني ومش بيطبع secrets.
- اختبار أوفلاين `backend/scripts/test_reset_demo_conversations.py` (مطابقة الإيميلات الموثقة فقط، dry run بدون حذف، إلزام `--confirm`، والحذف scoped للمالك) + إضافته لـCI.
- dry run فقط (من غير حذف): admin = 6، sales = 30، hr = 3 محادثات.
- تصحيح التوثيق: Admin password في `docs/demo-accounts.md` اتعلّم إنه غير مطابق للحساب الحالي (عند المالك) مع إبقاء Sales/HR؛ README/Tech-Stack/Architecture اتوضّح فيهم إن RLS طبقة ثانوية والـbackend بيتصل بـ`postgres` فيتخطاها؛ Architecture اتحدّث Render → Railway؛ ملخص migrations في PROGRESS اتحدّث إن 008 اتنفّذت؛ README اتضاف فيه سطر تسجيل الدخول (Sales فقط) واستخدام سكريبت الـreset، ومسار/أمر الـmigrations اتأكد إنهم مطابقين للكود.
- مراجعة read-only لفلترة الموديلات: الفلترة الصارمة، حد الـcontext 65,536، الترتيب/الافتراضي الحتمي، fallback/حد 3 محاولات، quarantine دقيقتين، cache/stale، أقصى عدد LLM calls، وربط الـeval بنفس القائمة — كلها متحققة من الكود (التقرير التفصيلي برّه الـlog).
- فحص read-only واحد على `https://openrouter.ai/api/v1/models`: إجمالي 473 موديل، المؤهل 14 موديل (أصغر context 100,000 وأكبر 1,048,576)، والافتراضي الأول `z-ai/glm-5.3:free`.

**ملفات اتعملت/اتعدلت:**
- `backend/scripts/reset_demo_conversations.py` (جديد) — reset لمحادثات الديمو (dry run + `--confirm`)
- `backend/scripts/test_reset_demo_conversations.py` (جديد) — اختبارات أوفلاين للاختيار والـdry run والـconfirm
- `.github/workflows/ci.yml` — تشغيل اختبار الـreset مع اختبارات backend الأوفلاين
- `README.md` — تصحيح RLS + سطر Sales-only login + استخدام reset script (مسار/أمر migrations متأكدين)
- `docs/demo-accounts.md` — Admin password مش مطابق للحساب الحالي (الباسورد مع المالك)
- `docs/Tech-Stack.md` — تصحيح وصف RLS/الصلاحيات
- `docs/Architecture.md` — Render → Railway + تصحيح وصف RLS
- `docs/PROGRESS.md` — تحديث ملخص 008 + entry ده

**ملاحظات/قرارات اتاخدت أثناء التنفيذ:**
- مفيش تغيير في أي password ولا كتابة أي باسورد حقيقي في docs/output، ومفيش schema/migration ولا تغيير في login/frontend/chat/agent/conversation behavior، ومفيش commit.
- الـreset بيعيد استخدام `delete_conversation` كما هو، فكل محادثة بتتحذف في transaction مستقلة تضم المحادثة والرسايل والـcheckpointer؛ مفيش transaction واحدة على مستوى كل الحسابات.
- لم يتم تشغيل وضع الحذف الفعلي (`--confirm`)؛ الـdry run فقط هو اللي اتنفّذ.

**الحالة:** التنفيذ واختبارات الأوفلاين تمت؛ الحذف الفعلي متبقٍ على المالك

---

## 2026-12-17 — Bug fix: conversation rename failed with 500 (nullable pinned SQL parameter)

**السبب الجذري:**
- إعادة التسمية بتبعت `PATCH /conversations/{id}` بـ`{title}` فقط، فالـbackend بيمرّر `pinned=None` إلى `update_conversation` (`app/api/conversations.py:93-98`).
- الـSQL في `app/db/conversation_store.py:81` كان بيستخدم `WHEN :pinned IS NULL` من غير type cast. مع psycopg، القيمة `None` بتتبعت من غير OID، فـPostgres بيرمي `psycopg.errors.AmbiguousParameter: could not determine data type of parameter $3` → 500 لكل rename. الـpin بيبعت bool فيشتغل، والـdelete مش بيستخدم الـSQL ده (اتأكدنا منهم read-only/compile-only).
- CORS والـroute والـrequest schema كانوا سليمين: `main.py:66` فيها `PATCH`/`DELETE`، والـpreflight رجع 200، والـpath `/conversations/{id}` مطابق للـfrontend. المشكلة الحقيقية كانت `CAST` الناقص للـparameter.

**الإصلاح:**
- `CAST(:pinned AS boolean)` في استخدامي `:pinned` جوه `update_conversation` عشان psycopg/Postgres يحددوا النوع حتى مع `None`.
- الـfrontend modal بقى يفرّق بين validation (422) وnetwork failure (فشل fetch) وnot found (404) وserver error بدل ما يحوّل كل حاجة لرسالة "check your connection"، مع نصوص EN/AR جديدة في `messages/en.json` و`messages/ar.json`.

**ملفات اتعدلت:**
- `backend/app/db/conversation_store.py` — type cast للـ`:pinned`
- `backend/scripts/test_conversation_management.py` — assertion على الـCAST + CORS preflight لـPATCH/DELETE + request/response shape للـrename
- `frontend/features/conversations/lib/conversationList.ts` و`components/RenameConversationModal.tsx` — تصنيف أخطاء الـrename
- `frontend/messages/en.json` و`frontend/messages/ar.json` — رسائل الأخطاء حسب الحالة
- `frontend/scripts/conversationManagement.test.mjs` — اختبار تصنيف الأخطاء
- `docs/PROGRESS.md` — الـentry ده

**الاختبارات:**
- `python -m scripts.test_conversation_management` عدّى (9 checks)، بما فيها preflight لـPATCH/DELETE وrequest/response shape للـrename.
- فحص SQL مباشر على الـDB الحقيقية بـ`update_conversation` بقيم random non-matching: `title` و`pinned=True/False` و`title+pinned` كلهم عدّوا من غير `AmbiguousParameter`.
- `npm test` عدّى (26 tests، منهم اختبار تصنيف أخطاء الـrename الجديد)، و`npm run lint` / `npx tsc --noEmit` / `npm run build` عدّوا.
- `ruff check --select E9,F63,F7,F82 app scripts` عدّى. (الـ`--confirm` reset script لم يتشغل.)

**ملاحظة نشر:** الـbackend المحلي لازم يتعمل له restart، والـRailway لازم يتعمل له redeploy عشان تعديل الـSQL يشتغل. الـfrontend على Vercel لازم يتعمل له redeploy برضه عشان رسائل الخطأ الجديدة تظهر.

**الحالة:** الإصلاح والاختبارات الأوفلاين تمت؛ مفيش commit.

---

## 2026-12-17 — Model filter: remove tools requirement after LLM-call audit

**تم:**
- **Audit نداءات الـLLM:** كل نداءات OpenRouter (`rewrite_question`/`decide_category`/`self_check`/`respond`/`general_response`) بتمر عبر `complete_chat`/`stream_chat_completion` وتبعت `model` + `messages` + (`stream`/`max_tokens`) نص عادي فقط — مفيش `tools`/`tool_choice`/`response_format`/function calling. اختيار الأدوات وتنفيذها deterministic في `select_tool`/`tool_gate`، و`LangChain create_agent` مش مستخدم. RAGAS judge بيستخدم Gemini خارج OpenRouter بـInstructor JSON structured output (مش tools)، والـembeddings بـGemini `embed_content`، و`evaluate_retrieval.py` من غير LLM، و`diagnose_empty_responses.py` POST خام بدون tools.
- **إزالة شرط tools فقط:** `openrouter_client._is_eligible_model` بقى يفلتر بالمجاني الفعلي + النص + context، وشيلنا شرط `"tools" in supported_parameters` فقط؛ باقي السلوك (الترتيب/الافتراضي/cache/fallback/quarantine) زي ما هو.
- **فحص read-only واحد:** `GET https://openrouter.ai/api/v1/models` رجع 473 موديل؛ قبل التعديل 14 مؤهل وبعد التعديل 14 مؤهل؛ مفيش أسماء موديلات اتضافت (كل المؤهلين قبل كده كانوا بيدعموا tools)؛ الافتراضي فضل `z-ai/glm-5.3:free`.

**ملفات:** `backend/app/llm/openrouter_client.py`، `backend/scripts/test_model_selection.py`، `backend/scripts/evaluate_ragas.py`، `docs/Tech-Stack.md`، `docs/Evaluation.md`، `docs/PRD.md`، `docs/PROGRESS.md`.

**الاختبارات:** `python -m scripts.test_model_selection` عدّى؛ كل اختبارات CI الأوفلاين + ruff.
**الحالة:** done؛ مفيش commit ومفيش أي chat/completions call.

---

## 2026-12-17 — Docs correction: `LangChain create_agent` is not used

راجعنا الـdocs لكل ذكر لـ`create_agent`/tool-calling. `docs/Tech-Stack.md` يوضّح إن الـagent مبني من LangGraph nodes مباشرة (`app/agent/nodes.py`)، واختيار الأدوات deterministic عبر `select_tool` والتنفيذ/الموافقة عبر `tool_gate`، من غير `LangChain create_agent` ولا tool-calling من الموديل. مفيش statements تانية مخالفة في باقي الـdocs، ومفيش تغيير كود ولا commit.

---

## Backlog — مشاكل معروفة مؤجلة

- **ترتيب شاشة المستندات بعد التعطيل (`updated_at`):** تعطيل نسخة بيحدّث `updated_at` (`set_document_status` و`activate_document_version`)، فالنسخة القديمة (الآن Inactive) بتطلع فوق النسخة الحالية Active في قائمة إدارة المستندات (`ORDER BY d.updated_at DESC` في `document_store.list_documents`). ده مش جزء من ضمان النسخة الواحدة — سلوك متوارث. الحل المطلوب واحد من: عدم تحديث `updated_at` عند التعطيل، أو الترتيب بـ`created_at`/`version` بدل `updated_at`.
- **race بين طلبات `/chat` المتزامنة على نفس المحادثة:** `_reject_if_pending_approval` (في `app/api/chat.py`) بيعمل `aget_state` قراية بس، فطلبين `/chat` متزامنين على نفس المحادثة ممكن يعدّوا الفحص قبل ما أي واحد فيهم يسجّل pending interrupt، والتاني يكتب فوق checkpoint الأول (الموافقة الأولى بتضيع). الـ`asyncio.Lock` الحالي بيحمي `/approve` بس، مش الـturn كله. الحل: قفل لكل thread حوالين الـ`/chat` turn (in-process) + قفل DB advisory بـ`thread_id` (multi-worker)، أو كتابة شرطية (compare-and-set) على الـcheckpoint. مش متغطّى باختبار حالي.
- **retention/تنظيف الـcheckpoints (مفيش TTL):** جداول LangGraph الأربعة من migration 007 (`checkpoint_migrations` و`checkpoints` و`checkpoint_blobs` و`checkpoint_writes`) مفيهاش آلية تنظيف؛ checkpoints المحادثات المحلولة أو المتروكة بتتراكم بلا حد، بما فيها نص المحادثة و`retrieved_chunks`. ده قرار مقبول ومحدود النطاق لحجم مشروع portfolio ده، مش سهو. الحل الفعلي لاحقاً يبقى job دوري يمسح بيانات الـcheckpoints للمحادثات بعد N يوم من حلّها (مع تنظيف الجداول التابعة لنفس `thread_id`)؛ مش هيتنفّذ دلوقتي.
- **Windows event-loop shim (اتحدّث 2026-11-27):** كان مكتوب قبل كده إن الشيم "اتحقّق منه من غير حاجة". **ده بقى قديم/مش دقيق.** الحقيقة: **uvicorn 0.54 على ويندوز بيعيد `ProactorEventLoop` كـloop factory بغضّ النظر عن الـevent loop policy** (اتأكد بـ`Config.get_loop_factory`)، فالـpolicy في `app/main.py:24-25` ما بتساعدش مسار no-reload، والـcheckpointer (psycopg async) كان بيقع بـ"Psycopg cannot use the 'ProactorEventLoop'". الـ`--reload` كان بيشتغل بالصدفة (subprocess بيعيد الاستيراد). **الإصلاح:** `backend/run.py` (مشغّل محلي بيجبر `SelectorEventLoop` على ويندوز). **مهم:** الإنتاج (Linux، Tech-Stack §8) **ما اتأثرش ولا بيحتاج `run.py`** — ده local dev launcher لويندوز بس. الـglue code ده لسه خاص بمنصة معينة ويستاهل مراجعة لو اتراجع الـdeployment environment.
