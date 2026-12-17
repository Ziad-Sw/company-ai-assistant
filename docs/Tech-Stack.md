# Tech Stack — Company AI Assistant

> هذا الملف بيوثّق الـtechnology stack الكامل لمشروع "Company AI Assistant" — مساعد ذكي داخلي لموظفي شركة real estate وهمية، بـRAG وAgent وصلاحيات حسب الدور. أي موديل/أداة AI بتشتغل على الكود لازم تقرأ الملف ده الأول قبل أي تعديل.

---

## 1. Frontend

| التقنية | الاستخدام |
|---|---|
| **Next.js (React)** | بُني من الصفر (مش من template) — App Router |
| **TypeScript** | إلزامي لكل الكود |
| **Tailwind CSS** | الـstyling الأساسي، مبني على التوكنز في `Design-System.md` |
| **Zustand** | state management — `authStore` (role, user, token)، `chatStore` (active conversation, streaming buffer) |
| **@supabase/supabase-js** | عميل Supabase Auth: حفظ الجلسة وتجديد الـaccess token تلقائياً |
| **next-intl** | دعم اللغتين عربي/إنجليزي |
| **SSE / Fetch Streaming** | لعرض رد الـAI بشكل streaming زي ChatGPT/Claude |

الواجهة بتتبنى بمنطق شبيه بـClaude.ai (شات + sidebar لتاريخ المحادثات + dropdown لاختيار الموديل)، لكن بألوان ومطابقة بصرية خاصة بالمشروع — راجع `Design-System.md`.

## 2. Backend

| التقنية | الاستخدام |
|---|---|
| **FastAPI (Python)** | الـAPI الأساسي |
| **Uvicorn** | الـserver |
| **Pydantic** | تعريف الـschemas والـstructured outputs |
| **SQLAlchemy + psycopg** | الاتصال بـPostgres (Supabase) |
| **python-dotenv** | قراءة الـsecrets من `.env` (مش من ملفات تتترفع على GitHub) |

**Endpoints الأساسية:**
- `POST /chat` — streaming SSE عبر الـLangGraph agent (409 لو المحادثة فيها عملية معلّقة محتاجة موافقة)؛ الأحداث: `token {text}`، `done {sources, answered_model?}`، `denied {message}`، `error {message, code}`، و`approval_required {tool, arguments}`
- `POST /chat/{conversation_id}/approve` — استئناف إجراء معلّق على موافقة بشرية (HITL) بـ`{approved: bool}`؛ JSON `{message, sources}`، 404 لو مش محادثة الموظف، و409 لو مفيش pending
- `GET /me` — هوية الموظف الحالي من الـJWT المتحقق منه و`profiles` (`user_id`, `role`, `full_name`)
- `GET /conversations` — تاريخ محادثات الموظف الحالي؛ المثبّتة الأول (الأحدث تثبيتاً) وبعدها الأحدث إنشاءً، وكل عنصر فيه `pinned`
- `GET /conversations/{conversation_id}` — الرسايل + `pending_approval` (`{tool, arguments}` أو null) + `has_pending_approval` + `last_turn_incomplete`؛ الـpending مصدره الـinterrupt الحقيقي في الـcheckpointer، والـincomplete للدور اللي آخره رسالة user ومفيش pending
- `PATCH /conversations/{conversation_id}` — إعادة تسمية (`title` بعد trim، من 1 لـ200 حرف) و/أو تثبيت/فك تثبيت (`pinned: bool`)؛ بيرجّع `ConversationSummary` المحدّث، و404 لو المحادثة مش بتاعة الموظف
- `DELETE /conversations/{conversation_id}` — حذف نهائي (204)؛ بيحذف المحادثة ورسايلها (cascade) وكل صفوف الـcheckpointer للـthread في transaction واحدة، و404 لو مش بتاعة الموظف
- `GET /models` — قائمة الموديلات المجانية المتاحة من OpenRouter (ديناميكي)
- `GET /admin/documents` — قائمة كل المستندات، مع فلترة بالـcategory والبحث بالاسم
- `POST /admin/documents` — رفع مستند جديد (Admin فقط)
- `PATCH /admin/documents/{id}` — تعديل category / تعطيل (Inactive) / تفعيل
- `POST /admin/documents/{id}/replace` — استبدال بنسخة جديدة (version جديد، القديم يتحفظ في السجل ويتحول Inactive تلقائياً بمجرد نجاح المعالجة بالكامل — راجع §3)
- `POST /admin/documents/{id}/reprocess` — إعادة extract/chunk/embed
- `DELETE /admin/documents/{id}` — حذف نهائي
- `GET /admin/documents/{id}/audit` — سجل من عدّل/رفع/حذف وإمتى
- `GET /admin/employees` — قائمة كل الموظفين، مع فلترة بالـrole والبحث بالاسم/الإيميل
- `POST /admin/employees` — إنشاء حساب موظف جديد (Admin فقط)، بيولّد إيميل + password مؤقت (مع فحص تكرار الاسم/الإيميل)
- `PATCH /admin/employees/{id}` — تعديل الاسم و/أو الـrole
- `POST /admin/employees/{id}/reset-password` — توليد باسورد مؤقت جديد (يُعرض مرة واحدة)
- `DELETE /admin/employees/{id}` — حذف نهائي (مرفوض لو الموظف ده آخر Admin في النظام)
- `GET /admin/employees/{id}/audit` — سجل العمليات على الموظف ده

**Local Development (Windows فقط) — `backend/run.py`:**
- uvicorn 0.54 على ويندوز بيعمل `ProactorEventLoop` افتراضياً (بغضّ النظر عن الـevent loop policy)، والـcheckpointer (psycopg async) محتاج `SelectorEventLoop` — فمسار no-reload العادي (`uvicorn app.main:app`) بيقع على ويندوز. الـ`--reload` بيشتغل بالصدفة.
- `python run.py` (من `backend/`، والـvenv مفعّلة) = مشغّل محلي بيجبر `SelectorEventLoop` على ويندوز، بيصلّح no-reload.
- **الإنتاج (Linux، §8) ما اتأثرش ولا بيحتاج `run.py`** — ده local dev launcher لويندوز بس.

## 3. Database & Vector Store

**Supabase (Postgres + pgvector + Auth)** — مجاني، بيدّي الداتابيز والمصادقة في مكان واحد.

> ⚠️ ملاحظة مهمة: مشروع Supabase الـFree بيتعمله **pause بعد أسبوع من عدم النشاط** (البيانات بتفضل، لازم إعادة تفعيل يدوي). لازم تتراعى دي وقت الـdemo/الإنترفيو.

**الجداول المقترحة:**

| الجدول | المحتوى |
|---|---|
| `profiles` | id (uuid، PK، references `auth.users(id)`)، role (sales/hr/admin)، full_name، created_at — الإيميل مش عمود هنا، بييجي من `auth.users` وبيتدمج في طبقة التطبيق وقت الحاجة |
| `conversations` | id، user_id، title، pinned_at (nullable — migration 008)، created_at |
| `messages` | id، conversation_id، role (user/assistant)، content، created_at |
| `documents` | id، doc_id، title، category، access roles المسموحة، version، status (Active/Inactive/Processing/Failed)، uploaded_by، created_at |
| `chunks` | id، document_id، content، embedding (vector)، metadata (jsonb: category, section, page) |
| `eval_runs` | id، golden_question، expected_source، actual_answer، score، created_at |
| `it_tickets` | id، employee_id (references `profiles(id)`)، subject، description، created_at — أول tool محتاج موافقة بشرية (`create_it_ticket`) |
| `audit_logs` | id، actor_id (مين عمل العملية)، action (upload/edit/replace/deactivate/delete/reprocess لـdocuments، add/edit/reset-password/delete لـemployees، أو create_it_ticket)، target_type (document/employee/it_ticket)، target_id، created_at |
| `checkpoints`/`checkpoint_blobs`/`checkpoint_writes` | جداول LangGraph checkpointer (migration 007) — بتخزّن state المحادثة والـpending interrupts؛ RLS مفعّل بدون policies (الـbackend `postgres` بس) |

**حد حجم الملف:** 20MB للرفع (`max_file_size` على الـbucket، migration 003).

**ترتيب الـmigrations وتطبيقها:** ملفات `backend/app/db/migrations/*.sql` بتتطبق بالترتيب من فولدر `backend/` والـvenv مفعّلة:
```bash
python -m scripts.apply_migrations
```
- الـrunner (`backend/scripts/apply_migrations.py`) بيسجّل الـmigrations المطبقة في `public.app_migrations`، والجدول ده عليه RLS مفعّل ومفيش صلاحيات لـ`anon`/`authenticated`.
- أول تشغيل بيسجّل `001`–`007` كـlegacy baseline (كانت اتطبقت يدويًا من SQL Editor قبل وجود الـrunner) من غير إعادة تنفيذهم.
- كل migration معلّقة بتتنفذ في transaction واحدة مع تسجيلها، وأول خطأ بيوقف التشغيل. إعادة التشغيل idempotent (`no pending migrations`).
- الـoutput مابيطبعش `DATABASE_URL` ولا أي secrets.

**الـ3 Categories المعتمدة لبيانات الشركة:**

| Category | Sales | HR | Admin |
|---|:---:|:---:|:---:|
| `property_listings` | ✅ | ❌ | ✅ |
| `payment_policies` | ✅ | ❌ | ✅ |
| `company_info_support` | ✅ | ✅ | ✅ |

**الصلاحيات:** الفحص deterministic داخل الـLangGraph (`check_permission` + `resolve_categories`) هو طبقة الحماية الفعلية للـbackend (اللي بيتصل بـ`postgres` وبيتخطى RLS). وRow Level Security (RLS) في Postgres طبقة ثانوية للوصول المباشر/المستقبلي بـ`anon`/`authenticated` (policies في migration 002).

**حماية إضافية على جدول `profiles`:** قبل أي `DELETE` أو `UPDATE` لـ`role` على موظف من نوع `admin`، لازم فحص deterministic (مش قرار LLM) إن عدد الـadmins المتبقيين بعد العملية ≥ 1 — وإلا العملية تترفض على مستوى الـAPI قبل ما توصل للداتابيز أصلاً.

**ضمان: نسخة واحدة Active فقط لكل مستند (`doc_id`)، في أي لحظة — زي بالظبط فلسفة الحماية المزدوجة فوق، بس على نسخ المستندات مش الصلاحيات:**
- **(1) قيد على مستوى الداتابيز نفسها:** partial unique index على `documents(doc_id) WHERE status = 'active'` — بيمنع بنيوياً وجود صفين Active لنفس الـ`doc_id` في نفس الوقت، حتى لو حصل bug في كود التطبيق أو حد عدّل في الداتابيز يدوي.
- **(2) فحص deterministic في كود التطبيق:** كل مسار بيفعّل نسخة جديدة لمستند (الـseed/ingest، الرفع الجديد، `POST /admin/documents/{id}/replace`، `reprocess`، وتفعيل نسخة من الـ`PATCH`) بيمر من **دالة واحدة مشتركة** (`activate_document_version`) بتعطّل باقي النسخ وتفعّل الجديدة **في transaction واحدة** (التعطيل الأول لأن الـpartial unique index بيتفحص مع كل statement) — بس **بعد نجاح المعالجة الكاملة (Extracting → Chunking → Embedding) مش قبلها**. لو فشلت المعالجة في أي خطوة، مفيش نداء خالص والنسخة القديمة تفضل (أو ترجع) Active، عشان الموظفين ميتقطعش عنهم مصدر المعلومة لحظة واحدة.
- السلوك المنتج (المستخدم-facing) كامل موثّق في `PRD.md` قسم 7 و10.5 — الملف ده بيوثّق بس الآلية التقنية اللي بتفرضه.

**إعادة الرفع (idempotent ingestion):** أي رفع جديد لنفس الـ`doc_id` بيمسح الـchunks القديمة ويكتبها من الأول بعد الـembeddings — فمافيش تكرار chunks، والنسخة الجديدة تفضل Active لوحدها (شوف ضمان النسخة الواحدة فوق).

## 4. LLM & Embeddings

| | الاختيار | التفاصيل |
|---|---|---|
| **LLM (المحادثة والـAgent)** | **OpenRouter** — الموديلات المجانية المؤهلة فقط | عن طريق OpenAI-compatible client؛ الـdropdown بيتملا ديناميكياً من الـmodels API ويعرض المؤهل بس (مجاني فعلاً + نصّي + context كافي). حد: 50 request/يوم (20/دقيقة) بدون شراء، 1000/يوم بعد شراء $10 مرة واحدة (اختياري، مؤجل القرار) |
| **Embeddings** | **Gemini embedding API** (`gemini-embedding-001`) | مجاني، متعدد اللغات (بيخدم دعم عربي/إنجليزي) — **منفصل تماماً عن الـLLM**: الـembeddings بتحوّل النص لـvectors للبحث، مش بتولّد ردود |

**فلتر الموديلات المؤهلة (`GET /models`):** القائمة مش كل موديل عليه `:free` — لازم يستوفي كل الشروط دي:
- **مجاني فعلاً:** `prompt` و`completion` موجودين وصريحين صفر، وكل قيم `pricing` (زي `request` و`web_search` و`image` وغيرهم) صفر، ومفيش `overrides` (أسعار tiered للـprompts الطويلة). أي بند سعر غير صفر أو غير رقمي يستبعد الموديل.
- **نصّي:** `input_modalities` فيه `text` و`output_modalities` = `["text"]` بالظبط.
- **مش شرط tool calling:** كل نداءات الموديل نصية عادية (من غير `tools`/`tool_choice`/function calling)، واختيار الأدوات وتنفيذها deterministic في الكود (`select_tool`/`tool_gate`).
- **context كافي:** `context_length >= 65,536` — أسوأ grounded prompt محسوب من الحدود الفعلية (~49,800 tokens: 10 رسايل history بسقف 4096 + 5 chunks × 650 + system/question + output 4096) مع هامش للـtokenizers.
- **ترتيب ثابت:** الأكبر `context_length` أولاً ثم `id`؛ أول عنصر هو الافتراضي في الواجهة، فترتيب OpenRouter المتغيّر مالوش تأثير.

**كاش قائمة الموديلات:** `GET /models` بيعمل cache 5 دقائق لقائمة OpenRouter المؤهلة (بيتجدد كل 5 دقائق مش كل طلب) — بيقلّل نداءات الـmodels API. لو الـrefresh فشل، بيخدم آخر قائمة ناجحة لحد ساعة كحد أقصى ثم يفشل بوضوح.

**fallback وquarantine وقت التشغيل:** لو موديل رجع 429/5xx/خطأ شبكة أو stream فاضي **قبل أول token**، الـclient بيجرّب بديل مؤهل — بحد أقصى 3 موديلات في النداء الواحد (المطلوب + بديلين). الموديل الفاشل بيتحط في quarantine دقيقتين فبيتخطّى في الاختيار والـfallback. لو اتبعت token بالفعل مفيش fallback (مش هنكرر نص للمستخدم). أخطاء 400/401/403 مش مشكلة موديل، فبترجع فوراً بدون fallback أو quarantine.

## 5. Agent Orchestration

| الأداة | الدور |
|---|---|
| **LangGraph** | الـorchestration الكامل: الـstate (هوية الموظف، role، الـconversation)، الـconditional routing (فحص الصلاحية قبل أي tool)، HITL interrupts (موافقة بشرية لإجراءات حساسة)، الـmemory بين الرسائل |
| **LangChain `create_agent`** | **مش مستخدم** — الـagent مبني من LangGraph nodes مباشرة (`app/agent/nodes.py`) بنداءات LLM نصية عادية، واختيار الأدوات deterministic عبر `select_tool` من `app/agent/tools.py` والتنفيذ/الموافقة عبر `tool_gate`، مش عن طريق tool-calling من الموديل |

**الـTools (المنفّذ):** السجل في `app/agent/tools.py` — أول tool فعلي هو `create_it_ticket` (بموافقة بشرية). الـretrieval نفسه مش tool في السجل: هو node (`retrieve`) بيتنادى بعد `select_action` لما مفيش tool، والـcategory بتتحدد في `decide_category` قبل فحص الصلاحية.

الـretrieval مبنيش على افتراض إن قاعدة البيانات دايماً نضيفة — ضمان النسخة الواحدة Active (§3) هو اللي بيضمن إن الـretrieval مش هيرجع غير من مصدر واحد موثوق لكل مستند، من غير ما يحتاج منطق فلترة إضافي في طبقة الاسترجاع نفسها.

**منطق الفلو المختصر:**
```
سؤال → rewrite_question (سؤال مستقل — بدون LLM call لو مفيش history)
     → decide_category: طلب إجراء واضح؟ tool deterministic (بدون LLM) → check_permission
                         غير كده؟ الـagent يحدد category (قرار agentic)
     → فحص صلاحية الـrole والـtool (كود ثابت، مش قرار LLM)
     → select_action (كود ثابت: tool من السجل أو مسار RAG)
     → tool محتاج موافقة؟ tool_gate → interrupt() → /approve → تنفيذ + audit
     → غير كده؟ search/retrieve → إجابة
     → مش مسموح؟ رفض واضح ومباشر يوضح السبب (مش رد غامض)
```

- **طلب الإجراء deterministic:** `decide_category` بيفحص الـtool triggers + action/info cues قبل نداء الـLLM؛ الطلب الواضح زي "محتاج أعمل تذكرة IT" بيتحدد كـ`pending_tool` وبيعدي على `check_permission → select_action → tool_gate` حتى لو الـLLM كان هيرجّع `general`. سؤال المعلومات ("إزاي أفتح تذكرة؟") الـinfo cue بيغلب فيه فبيفضل في مسار الـcategory/الـgeneral. ده بيوفّر نداء category للطلبات الواضحة.
- **المسار العام (general):** `decide_category → (is_general) → general_response → END` — رد مباشر، **بدون** `check_permission` ولا `retrieve`؛ رد القدرات بيسرد بس `resolve_categories(role)`. طلبات الإجراء الواضحة مش بتدخل المسار ده لأنها بتتحسم deterministic قبل الـLLM.

**ضبط الحدود (قرارات auto — القيم مش في الـPRD، متقاسة من الداتا الحقيقية):**
- **حد صلة الـtop-1 = 0.60** (`RETRIEVAL_RELEVANCE_THRESHOLD`): درجة أقل من كده = "مفيش نتائج" (رد جاهز، بدون LLM). القيمة متقاسة من `scripts/measure_similarity.py` (off-topic ≤0.51، on-topic ≥0.71).
- **نطاق الشك = [0.60, 0.70)** (`SELF_CHECK_TRUSTED_SCORE`): عدّى حد الصلة بس مش ثقة كافية → هنا بس `self_check` بيسأل الـLLM. فوق 0.70 الثقة كافية، وتحت 0.60 الـretrieval رد أصلاً — فـLLM call بيقتصر على الحالات الرمادية (توفير quota).
- **الرد الفاضي:** سقف 4096 tokens للإجابة + fallback لموديل مؤهل تاني قبل أول token + إعادة محاولة واحدة لو الـstream رجع فاضي (موديلات reasoning المجانية بتسحب الميزانية في الـreasoning). فشل/فراغ بعد الإعادة = `error` event واضح بـ`code` من العقد المغلق: `rate_limited` (429 بعد استنفاد بدائل الـfallback)، `model_failed`، `empty_answer`، `retrieval_failed`، أو `internal_error`؛ حقل `message` القديم باقٍ للتوافق والـfrontend يفضّل `code` ويرجع لنص `message` للـstreams القديمة.
- **موديل الإجابة الفعلي:** `answered_model` في `done` اختياري وبيتحدد من الموديل اللي بعت أول token فعلاً بعد أي fallback (مش الموديل المطلوب). الـUI يقارنه بالموديل المختار وقت الإرسال ويعرض تنبيه live-only فوق مربع الكتابة لو اختلف، من غير ما يغيّر التفضيل المحفوظ؛ الـhistory بعد reload مش بيحتفظ بالمعلومة دي.
- **المصادر في نص الإجابة:** الـprompt بيطلب عدم تكرار أسماء المستندات/الإصدارات أو الأقواس المرجعية inline؛ المصادر تظهر مرة واحدة كـchips تحت الرد.

### Human-in-the-loop (HITL) approvals

كل أداة في `app/agent/tools.py` متعرفة كـ`ToolSpec` وبتحدد `requires_approval` و`allowed_roles` (None = كل الأدوار). `select_action` بيختار الأداة deterministically، و`check_permission` بيفحص `allowed_roles` قبل أي طلب موافقة، و`tool_gate` بيعمل `interrupt()` قبل تنفيذ أي أداة محتاجة موافقة. الأداة الحالية `create_it_ticket` mock: بتكتب التذكرة والـaudit في transaction واحدة، وبتاخد هوية الموظف من الـJWT المتحقق منه، مش من arguments.

لما الأداة تحتاج موافقة، `POST /chat` بيبعت SSE event `approval_required` ببيانات `{tool, arguments}` وبيحفظ رسالة الموظف. `POST /chat/{conversation_id}/approve` بياخد `{approved: bool}` ويستأنف بـ`Command(resume=...)`: الموافقة تنفذ الأداة، والإلغاء ماينفذش أي side effect ويرجع رسالة إلغاء؛ الرد JSON `{message, sources}` وبيتحفظ كرسالة assistant. الملكية بتترفض بـ404، ومحاولة الاستئناف من غير interrupt معلّق بـ409. `GET /conversations/{id}` بيقرا نفس الـinterrupt من الـcheckpointer (`pending_approval`/`has_pending_approval`)، ومش بيستنتج pending من شكل الرسايل؛ `last_turn_incomplete` بيتحسب للدور اللي آخره user ومفيش pending.

الـcheckpointer هو `AsyncPostgresSaver` من `langgraph-checkpoint-postgres==3.2.1` على نفس `DATABASE_URL` (migration 007)، والـpool بيتفتح/يتقفل في FastAPI lifespan؛ حالة الموافقة المعلّقة بتفضل بعد restart أو انتقال الطلب بين workers.

## 6. Authentication & Roles

- **Supabase Auth** — JWT-based
- **التحقق من JWT:** JWKS أولاً مع cache؛ لو الـJWKS مش متاح أو مفيش `kid` مطابق، fallback للتحقق بـ`HS256` باستخدام `SUPABASE_JWT_SECRET`. المساران بيتحققوا من التوقيع و`aud` و`iss`، والـfallback مش بيسمح بتوكن غير موقّع بالـsecret الصحيح.
- **مفيش Sign-up عام** — الموظف ميعملش حساب لنفسه
- **Admin بس يقدر يضيف موظفين**: يكتب الاسم بالإنجليزي + الـrole، النظام يولّد الإيميل تلقائي (`الاسم@reelestate.demo` — دومين وهمي، مش gmail.com، مع رقم تسلسلي عند تكرار الاسم) وpassword مؤقت، بيتعرض مرة واحدة بس بعد الإنشاء
- **إدارة كاملة لدورة حياة الموظف**: الـAdmin يقدر كمان يعدّل (اسم/role)، يعمل reset password، ويحذف أي موظف — تفاصيل الفلو الكامل في `PRD.md` قسم 10.6
- **حماية آخر Admin**: عملية `DELETE` على موظف Admin ترفض لو هو آخر حساب Admin متبقي في النظام (فحص deterministic قبل التنفيذ، مش قرار LLM)
- **3 حسابات Demo جاهزة** (seeded من Phase 0): Sales، HR، Admin — موثّقة في `docs/demo-accounts.md`
- **الأدوار:** `sales`، `hr`، `admin` — متخزنة في جدول `profiles`، وبتتحط في الـLangGraph state من أول خطوة (structured state، مش نص في الـprompt)
- **ملاحظة إنتاجية:** توليد الباسورد وعرضه من شاشة الـAdmin تبسيط مقصود لمشروع الـPortfolio. في نظام إنتاج حقيقي، البديل الأصح هو invite-by-email flow عبر `supabase.auth.admin.inviteUserByEmail()` — الموظف يحط الباسورد بنفسه من رابط دعوة، والـAdmin ميشوفش الباسورد خالص

## 7. Evaluation & Observability

| الأداة | الاستخدام |
|---|---|
| **RAGAS** | قياس جودة الـRAG: faithfulness، answer relevancy، context precision/recall — على golden dataset (30-50 سؤال). **القاضي (LLM judge) = Gemini `gemini-3.8-flash` (free tier)، مش OpenRouter** — فصل الحصة: judge-only، لا يُستخدم في أي رد employee-facing (التوليد في الـeval بيمر عبر OpenRouter = 1 طلب/سؤال عادةً، مع fallback محدود لموديل مؤهل لو فشل مؤقتاً قبل أول token، والقاضي على Gemini مجاني). الـembeddings بتاعة القاضي على `gemini-embedding-001`. |
| **LangSmith** | tracing لكل خطوة في الـagent — **القرار النهائي (2026-11-27):** LangSmith لأن `langsmith` مثبت أصلاً (تبعية لـlanggraph) والتكامل مع LangGraph native (env vars + callback من غير SDK إضافي)، الـfree tier 5k traces/شهر من غير كارت. التفعيل conditional عبر `LANGSMITH_TRACING`/`LANGSMITH_API_KEY`/`LANGSMITH_PROJECT` — مقفول افتراضياً. |

**قاعدة اختيار موديل الـeval (قرار auto — spec كان ساكت):** التوليد يستخدم موديل OpenRouter المؤهل اللي بيتختار وقت التشغيل من نفس list_free_models() وchoose_default_model() (يعني نفس فلتر المجاني/النص/context) — مش اسم ثابت ممكن يختفي من القائمة. لو الموديل رجع 429/5xx/شبكة أو رد فاضي قبل أول token، الـclient بيجرّب بديل مؤهل ضمن نفس الـfallback/quarantine بتاع المنتج بدل ما يوقف. القاضي ثابت على Gemini (gemini-3.8-flash) لأنه خارج حصة OpenRouter. الـgolden dataset بيرجع الـcategory المتوقعة (مش قرار الموديل) لعزل جودة الـRAG عن التوجيه.

## 8. Deployment

**Live deployment** (رابط شغال، مش Docker محلي بس):
- Frontend: Vercel
- Backend: **Railway** (القرار النهائي) — **مفيش كارت مطلوب** وقت التسجيل (على عكس Render اللي بدأ يطلب كارت أثناء محاولة النشر في المشروع ده)، وبيتبني Python natively **من غير Docker** (Railpack بيكتشف `requirements.txt`). الـRoot Directory بيتظبط على `backend`، والـstart command في `backend/Procfile` (Railpack بيكتشفه تلقائياً — مش محتاجين `railway.json`، وده deprecated ومش بيتقرأ للـservices الجديدة أصلاً).
- Database: Supabase (hosted أصلاً)

> **الـFree tier — trade-off مقصود:** الـFree في Railway رصيد usage-based مش free tier غير محدود — **$5 لأول 30 يوم** (Trial)، وبعدها حوالي **$1/شهر**. ده مقبول لمشروع Portfolio زياراته متقطعة ومش 24/7، بس معناه إن الخدمة **لازم تنام وقت الخمول** (Serverless / App-Sleeping) عشان تفضل جوه الرصيد المجاني، وأول طلب بعد النوم بيدفع تكلفة cold start.

## 9. Folder Structure

بنية **Feature-based**: كل feature قائم بذاته بكل حاجاته، والمشترك فقط في `/components`.

```
company-ai-assistant/
├── frontend/
│   ├── app/
│   │   /[locale]
│   │     /(auth)/login/page.tsx
│   │     /(chat)/chat/page.tsx
│   │     /(chat)/chat/[conversationId]/page.tsx
│   │     /(admin)/admin/documents/page.tsx
│   │     /(admin)/admin/employees/page.tsx
│   ├── features/
│   │   /auth            → components, hooks (useAuth, useSession), api, types.ts
│   │   /chat             → MessageBubble, ChatInput, ModelDropdown, StreamingIndicator; useChatStream
│   │   /conversations     → ConversationList, ConversationItem, RenameConversationModal, DeleteConversationModal; hooks/useConversations; lib/conversationList
│   │   /admin-documents    → DocumentTable, DocumentFilters, DocumentUploader, CategoryPicker, VersionHistoryModal, AuditLogPanel
│   │   /admin-employees     → EmployeeTable, EmployeeFilters, EmployeeForm, GeneratedCredentials, ResetPasswordModal, DeleteEmployeeConfirm, AuditLogPanel
│   ├── components/
│   │   /ui              → Button, Dropdown, Menu, Avatar, Modal, Input (من design-system.md)
│   │   /shared            → Sidebar, Header, LanguageSwitcher
│   ├── lib/
│   │   /api/client.ts    → fetch wrapper + auth token attach
│   │   utils.ts            → cn() helper
│   ├── store/
│   │   authStore.ts       → Zustand + persist
│   │   chatStore.ts        → Zustand (active conversation, streaming)
│   └── messages/            → en.json, ar.json (next-intl)
│
├── backend/
│   ├── app/
│   │   ├── api/            → /chat, /conversations, /models, /admin/documents, /admin/employees
│   │   ├── agent/            → LangGraph graph, nodes, tools (search_knowledge_base)
│   │   ├── rag/                → chunking, embeddings, retrieval
│   │   ├── db/                   → SQLAlchemy models, Supabase client
│   │   ├── auth/                   → role checks, JWT verification, last-admin guard
│   │   └── eval/                     → RAGAS scripts, golden dataset
│   └── tests/
│
├── data/                        → fake real estate company docs (raw + processed)
└── docs/                          → PRD.md, Tech-Stack.md, Design-System.md, demo-accounts.md
```

**القاعدة الأساسية (إلزامية):** أي component خاص بـfeature معين يروح جوه `features/[module]/components/`، مش `/components/[module]/`. الـ`/components/` ده للمشترك بين أكتر من موديول فقط.

## 10. Skills — تعليمات الاستخدام الإلزامية

الـSkills دي مش خاصة بأداة معينة — أي موديل/IDE بيشتغل على الكود (Cursor، Claude Code، غيرهم) لازم يطبّقها في المرحلة المناسبة. **القاعدة العامة: كل skill ليها وظيفة محددة، متستخدمش skill في غير سياقها.**

| Skill | يتفعّل إمتى | على إيه بالظبط |
|---|---|---|
| **Code Security** | **إلزامي** مع أي كود بيتعامل مع: user input، authentication، database queries، file operations، network requests، أو infrastructure config | خصوصاً: الـauth flow (login، JWT verification)، أي endpoint بيستقبل بيانات من المستخدم، أي SQL/ORM query، الـRLS policies، فحص آخر Admin، وفحص ضمان النسخة الواحدة Active (§3) |
| **Clean Code Guard** | بعد ما يتكتب/يتعدّل/يتريفاكتور أي كود production، **قبل** ما يتعرض أو يتعمله commit | كل كود Python (backend) وTypeScript (frontend) — Clean Code، SOLID، DRY، KISS، YAGNI |
| **Test Guard** | بعد ما تتكتب/تتعدّل أي tests، **قبل** commit | pytest للـbackend، Jest/Vitest للـfrontend |
| **Code Review** | وضع مراجعة عام — يُستخدم بدل التعديل المباشر لما المطلوب "مراجعة" مش "تنفيذ" | أي مرحلة فيها مراجعة كود قبل الدمج |
| **Frontend Design** | وقت بناء أو تعديل أي UI component جديد | كل مكونات `/components/ui` و`/features/*/components` |
| **UX Writing** | وقت كتابة أي نص ظاهر للمستخدم | رسائل الأخطاء، الـempty states، نص الأزرار، الـnotifications، رسالة رفض الصلاحية، رسالة منع حذف آخر Admin |
| **Web Design Guidelines** | بعد بناء أي صفحة/component، **قبل** التسليم | مراجعة الـaccessibility ومطابقة معايير الواجهة |

**ترتيب الاستخدام في أي مهمة تطوير:**
1. وقت الكتابة: **Code Security** (لو الكود حساس) + **Frontend Design** (لو UI)
2. بعد الكتابة مباشرة: **Clean Code Guard** (كود) أو **Test Guard** (تستات)
3. قبل التسليم النهائي: **Web Design Guidelines** (لو UI) + **UX Writing** (لو فيه نص مستخدم)
4. عند طلب مراجعة بدل تنفيذ: **Code Review**

## 11. Environment & Secrets

- `.env` — للـsecrets الحقيقية فقط (OpenRouter API key، Gemini API key، Supabase keys) — **لا يترفع على GitHub** (في `.gitignore`)
- `docs/demo-accounts.md` — حسابات الـdemo الوهمية (إيميلات/باسوردز مش حقيقية) — ممكن تترفع عادي، مش secret

## 12. Progress Tracking

- كل أداة كود بتشتغل على المشروع (Cursor، Qoder، opencode، إلخ) لازم في **آخر** كل مهمة تكتب ملخص لما تم إنجازه في ملف `docs/PROGRESS.md`
- **أول مرة الملف مش موجود:** الأداة تنشئه هي نفسها جوه `docs/` بنفس الـformat تحت
- **الـformat:** entry جديد (مش استبدال القديم) لكل مهمة، بالترتيب الزمني:

```markdown
## [التاريخ] — [اسم المرحلة/المهمة]

**تم:**
- وصف مختصر لكل حاجة اتعملت

**ملفات اتعملت/اتعدلت:**
- path/to/file.py — وصف سطر واحد

**ملاحظات/قرارات اتاخدت أثناء التنفيذ:** (لو فيه)
- أي قرار مش موجود في الـspec الأصلي واضطرت الأداة تاخده

**الحالة:** ✅ تم / ⚠️ تم جزئياً (التفاصيل)
```

- الهدف: أي شات جديد (أو أي حد تاني) يقدر يفهم تاريخ التنفيذ كامل من غير ما يرجع لكل البرومتات القديمة
