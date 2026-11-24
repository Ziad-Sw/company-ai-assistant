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
- `POST /chat` — streaming، بيعدي على الـLangGraph agent
- `GET /conversations` — تاريخ محادثات الموظف الحالي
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

## 3. Database & Vector Store

**Supabase (Postgres + pgvector + Auth)** — مجاني، بيدّي الداتابيز والمصادقة في مكان واحد.

> ⚠️ ملاحظة مهمة: مشروع Supabase الـFree بيتعمله **pause بعد أسبوع من عدم النشاط** (البيانات بتفضل، لازم إعادة تفعيل يدوي). لازم تتراعى دي وقت الـdemo/الإنترفيو.

**الجداول المقترحة:**

| الجدول | المحتوى |
|---|---|
| `profiles` | id (uuid، PK، references `auth.users(id)`)، role (sales/hr/admin)، full_name، created_at — الإيميل مش عمود هنا، بييجي من `auth.users` وبيتدمج في طبقة التطبيق وقت الحاجة |
| `conversations` | id، user_id، title، created_at |
| `messages` | id، conversation_id، role (user/assistant)، content، created_at |
| `documents` | id، doc_id، title، category، access roles المسموحة، version، status (Active/Inactive/Processing/Failed)، uploaded_by، created_at |
| `chunks` | id، document_id، content، embedding (vector)، metadata (jsonb: category, section, page) |
| `eval_runs` | id، golden_question، expected_source، actual_answer، score، created_at |
| `audit_logs` | id، actor_id (مين عمل العملية)، action (upload/edit/replace/deactivate/delete/reprocess لـdocuments، أو add/edit/reset-password/delete لـemployees)، target_type (document/employee)، target_id، created_at |

**الـ3 Categories المعتمدة لبيانات الشركة:**

| Category | Sales | HR | Admin |
|---|:---:|:---:|:---:|
| `property_listings` | ✅ | ❌ | ✅ |
| `payment_policies` | ✅ | ❌ | ✅ |
| `company_info_support` | ✅ | ✅ | ✅ |

**طبقتين حماية للصلاحيات:** (1) فحص deterministic داخل الـLangGraph node قبل تنفيذ أي tool، (2) Row Level Security (RLS) في Postgres نفسه — حتى لو حصل bug في الكود، الداتابيز ترفض البيانات مش مصرح بيها.

**حماية إضافية على جدول `profiles`:** قبل أي `DELETE` أو `UPDATE` لـ`role` على موظف من نوع `admin`، لازم فحص deterministic (مش قرار LLM) إن عدد الـadmins المتبقيين بعد العملية ≥ 1 — وإلا العملية تترفض على مستوى الـAPI قبل ما توصل للداتابيز أصلاً.

**ضمان: نسخة واحدة Active فقط لكل مستند (`doc_id`)، في أي لحظة — زي بالظبط فلسفة الحماية المزدوجة فوق، بس على نسخ المستندات مش الصلاحيات:**
- **(1) قيد على مستوى الداتابيز نفسها:** partial unique index على `documents(doc_id) WHERE status = 'active'` — بيمنع بنيوياً وجود صفين Active لنفس الـ`doc_id` في نفس الوقت، حتى لو حصل bug في كود التطبيق أو حد عدّل في الداتابيز يدوي.
- **(2) فحص deterministic في كود التطبيق:** كل مسار بيفعّل نسخة جديدة لمستند (الـseed/ingest، الرفع الجديد، `POST /admin/documents/{id}/replace`، `reprocess`، وتفعيل نسخة من الـ`PATCH`) بيمر من **دالة واحدة مشتركة** (`activate_document_version`) بتعطّل باقي النسخ وتفعّل الجديدة **في transaction واحدة** (التعطيل الأول لأن الـpartial unique index بيتفحص مع كل statement) — بس **بعد نجاح المعالجة الكاملة (Extracting → Chunking → Embedding) مش قبلها**. لو فشلت المعالجة في أي خطوة، مفيش نداء خالص والنسخة القديمة تفضل (أو ترجع) Active، عشان الموظفين ميتقطعش عنهم مصدر المعلومة لحظة واحدة.
- السلوك المنتج (المستخدم-facing) كامل موثّق في `PRD.md` قسم 7 و10.5 — الملف ده بيوثّق بس الآلية التقنية اللي بتفرضه.

## 4. LLM & Embeddings

| | الاختيار | التفاصيل |
|---|---|---|
| **LLM (المحادثة والـAgent)** | **OpenRouter** — الموديلات المجانية فقط | عن طريق OpenAI-compatible client؛ الـdropdown بيتملا ديناميكياً من الـmodels API ويعرض المجاني بس. حد: 50 request/يوم (20/دقيقة) بدون شراء، 1000/يوم بعد شراء $10 مرة واحدة (اختياري، مؤجل القرار) |
| **Embeddings** | **Gemini embedding API** (`gemini-embedding-001`) | مجاني، متعدد اللغات (بيخدم دعم عربي/إنجليزي) — **منفصل تماماً عن الـLLM**: الـembeddings بتحوّل النص لـvectors للبحث، مش بتولّد ردود |

⚠️ مش كل الموديلات المجانية في OpenRouter بتدعم tool calling — لازم التأكد من صفحة الموديل قبل إضافته للـdropdown.

## 5. Agent Orchestration

| الأداة | الدور |
|---|---|
| **LangGraph** | الـorchestration الكامل: الـstate (هوية الموظف، role، الـconversation)، الـconditional routing (فحص الصلاحية قبل أي tool)، HITL interrupts (موافقة بشرية لإجراءات حساسة)، الـmemory بين الرسائل |
| **LangChain `create_agent`** | يُستخدم **جوه nodes الـLangGraph** تحديداً — الـharness الجاهز للـtool-calling بدل كتابة ReAct loop يدوي. مبني رسمياً فوق LangGraph، مش بديل له |

**الـTool الأساسي:** `search_knowledge_base(query, category)` — الـagent هو اللي بيختار الـcategory المناسبة بناءً على فهمه لسؤال الموظف. ده اللي بيحوّل المشروع من RAG عادي لـAgentic فعلي.

الـretrieval مبنيش على افتراض إن قاعدة البيانات دايماً نضيفة — ضمان النسخة الواحدة Active (§3) هو اللي بيضمن إن `search_knowledge_base` مش هيرجع غير من مصدر واحد موثوق لكل مستند، من غير ما يحتاج منطق فلترة إضافي في طبقة الاسترجاع نفسها.

**منطق الفلو المختصر:**
```
سؤال → الـagent يحدد category (قرار agentic)
     → فحص صلاحية الـrole (كود ثابت، مش قرار LLM)
     → مسموح؟ تنفيذ search_knowledge_base → إجابة
     → مش مسموح؟ رفض واضح ومباشر يوضح السبب (مش رد غامض)
```

## 6. Authentication & Roles

- **Supabase Auth** — JWT-based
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
| **RAGAS** | قياس جودة الـRAG: faithfulness، answer relevancy، context precision/recall — على golden dataset (30-50 سؤال) |
| **Langfuse أو LangSmith** | tracing لكل خطوة في الـagent (يتحدد لاحقاً أيهم، حسب حدود الـfree tier وقتها) |

## 8. Deployment

**Live deployment** (رابط شغال، مش Docker محلي بس):
- Frontend: Vercel
- Backend: Railway أو Render
- Database: Supabase (hosted أصلاً)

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
│   │   /conversations     → ConversationList, ConversationItem (sidebar history)
│   │   /admin-documents    → DocumentTable, DocumentFilters, DocumentUploader, CategoryPicker, VersionHistoryModal, AuditLogPanel
│   │   /admin-employees     → EmployeeTable, EmployeeFilters, EmployeeForm, GeneratedCredentials, ResetPasswordModal, DeleteEmployeeConfirm, AuditLogPanel
│   ├── components/
│   │   /ui              → Button, Dropdown, Avatar, Modal (من design-system.md)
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
