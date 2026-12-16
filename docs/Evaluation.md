# تقويم الجودة (Evaluation)

يحتوي هذا الملف على مقاييس الجودة المقيسة فعلياً على الداتابيز الحقيقية (Supabase)، بصيغة "قبل وبعد" لكل تحسين.

## 1. تقييم الاسترجاع (Retrieval) — قائم قبل هذه المهمة

الملف المنفّذ: `backend/scripts/evaluate_retrieval.py` (لا يستهلك أي طلبات LLM يومياً — Gemini embeddings فقط).
الdataset: `backend/eval/golden_dataset.json` — 34 سؤال (24 ليها إجابة، 8 بلا إجابة، 2 حالات صلاحية).

| المقياس | قبل (0.938/0.883) | بعد تطبيق migration 005 | المصدر |
|---|---|---|---|
| hit@5 | 24/24 (100%) | 24/24 (100%) | `evaluate_retrieval.py` |
| MRR | 0.938 | 1.000 | `evaluate_retrieval.py` |
| precision@5 | 0.883 | 1.000 | `evaluate_retrieval.py` |
| الأسئلة السلبية المرفوضة | 6/8 | 6/8 | `evaluate_retrieval.py` |
| حالات الصلاحية المرفوضة | 2/2 | 2/2 | `evaluate_retrieval.py` |

**الفجوة التي كشفها القياس:** نسختين من `payment-policies` كانتا Active والقديمة (2025.1) كانت ترجع قبل الحالية في 3 أسئلة. MRR (0.938 بدلاً من 1.0) كشفها — hit@5 كان 100% ومضلل. اتُصلّح في الكود + migration 005، وأصبحت الأرقام hit@5 24/24 وMRR 1.000 وprecision@5 1.000.

---

## 2. تقييم RAGAS (جديد — PRD §9 / Tech-Stack §7)

PRD §9 يطلب قياس **faithfulness، answer relevancy، context precision، context recall** على الـgolden dataset.

### الملف المنفّذ
`backend/scripts/evaluate_ragas.py` — يشغّل كل سؤال ذهبي عبر مسار الاسترجاع+tوليد الفعلي للـagent (`build_graph(None)` puis `astream`) ويلتقط:
- السؤال
- الرد المولَّد فعلاً (من node `respond` عبر OpenRouter)
- السياقات المسترجعة فعلاً (من `retrieved_chunks`)
- المرجع (ground truth) من `backend/eval/ragas_references.json` حيث يتوفر

للحفاظ على عزل جودة RAG عن دقة التوجيه، تُثبّت الـcategory المتوقعة من الـdataset (نفس Philosophie `evaluate_retrieval.py`: "الcategory هنا هي الصح المتوقع، مش قرار الموديل").

**موديل التوليد:** مش اسم ثابت في السكريبت — بيتختار وقت التشغيل من نفس قائمة/فلتر المنتج (`list_free_models()` ثم `choose_default_model()`: مجاني فعلاً + نصّي + tools + context كافي)، ولو الموديل فشل مؤقتاً الـclient بيعمل fallback/quarantine على بديل مؤهل. الاسم المختار بيتسجل في `generation_model` بمخرجات `ragas_results.json`. لو مفيش موديل مؤهل السكريبت بيفشل برسالة واضحة بدل ما يبعت لموديل مدفوع.

### зависимости المضافة
- `backend/requirements.txt`: أُضيف `ragas==0.4.4` (مع التعديلات الناتجة: `openai==1.109.1`، `rich==13.9.4`، `tenacity==8.5.0` — راجع Commit diff).
- `pip check` نضيف: لا كسور.
- الاستيرادات (`app.agent.graph`, `app.llm.openrouter_client`, `app.rag.retrieval`, `ragas`) ناجحة.

### تكلفة الطلبات (LLM as judge)
كل سؤال يحتاج إلى:
- **توليد الرد:** طلب OpenRouter واحد عادةً (الموديل المؤهل المختار من نفس فلتر المنتج)؛ لو فشل مؤقتاً قبل أول token ممكن يحصل fallback محدود لموديل مؤهل تاني.
- **قاضي RAGAS (لكل مقياس):** faithfulness ≈ 2 طلبات، answer relevancy ≈ 1 طلب (+ إسقاطات)، context precision ≈ طلب لكل سياق (حتى 5)، context recall ≈ 1 طلب.
- **الإجمالي التقديري:** حوالي 4–9 طلبات لكل سؤال (يعتمد على عدد السياقات)، بالإضافة إلى طلب التوليد.

### حالة الحصص (Quota) — النتيجة الفعلية (2026-11-27)
في تاريخ التشغيل الفعلي (2026-11-27):
- حد OpenRouter المجاني: 50 طلب/يوم.
- المستهلك قبل التشغيل: 21 → المتبقي 29.
- **تكلفة مقيسة فعلية: 11 طلب لـPP-01 + 9 طلب لـPP-03 = 20 طلب** (delta=11 ثم delta=9).
- بعد التشغيل: 45/50 مستهلك، المتبقي 5 — **مش كفاية لسؤال CI-01 الثالث (~9 طلبات)**، فالـsubset اتوقف عند سؤالين حقيقيين بدل ما نخمّن التكلفة الكاملة.
- **مشكلة بيئية (اتحلّت جزئياً):** موديلات Google المجانية (`gemma-4-31b-it:free`) كانت بترجع 429 من الـshared pool بتاع المزوّد (`upstream_provider_shared_pool`)، فاتغيّر التوليد لـ`baidu/ernie-5.5-flash-preview:free` والقاضي لـ`nvidia/nemotron-3-ultra-550b-a55b:free` — موديلات غير Google لتفادي نفس التقطين. الـembeddings بتاعة القاضي على Gemini (مجانية، خارج حد OpenRouter).

### النتائج المقيسة الفعلية (subset = PP-01، PP-03)

| السؤال | faithfulness | answer_relevancy | context_precision | context_recall |
|---|---|---|---|---|
| PP-01 (نسبة الدفعة المقدمة Plan A) | 1.000 | 0.927 | 1.000 | 1.000 |
| PP-03 (خصم الدفع الكاش) | 1.000 | 0.816 | 0.500 | 1.000 |

**قراءة النتائج:** الـfaithfulness وcontext_recall = 1.0 في الحالتين (الإجابة مطابقة للمصدر والسياق مغطّي المرجع). الـanswer_relevancy أعلى في PP-01 (0.927) وأقل في PP-03 (0.816) لأن السؤال بيجرّب الحالتين (سكني/ساحلي). الـcontext_precision في PP-03 = 0.5 لأن 5 سياقات مسترجعة، نصّها غير ذي صلة مباشرة بالمرجع المختصر — ده سلوك retrieval طبيعي (top-5) مش خطأ توليد.

**التكلفة الإجمالية الفعلية:** 20 طلب OpenRouter من أصل 50 (المتبقي 5). الـsubset اتوقف عند سؤالين بسبب الحد اليومي.

### تحسين التكلفة (2026-11-27) — القاضي على Gemini

التكلفة الكبيرة كانت القاضي (LLM judge) على OpenRouter (~9–11 طلب/سؤال). **اتنقل القاضي لـGemini free tier** (`gemini-3.8-flash` عبر نفس الـendpoint بتاع الـembeddings)، فالتكلفة الوحيدة على OpenRouter بقت **التوليد بس = 1 طلب/سؤال**. النتيجة:
- الـ34 سؤال كامل = **34 طلب OpenRouter** بس (يدخل في حد الـ50/يوم بعد إعادة الضبط)، بدل ~300+.
- الـjudge اتأكد شغال (Faithfulness smoke = 1.0 على Gemini 3.8).
- الـsubset اتوقف عند سؤالين لأن حصة النهاردة خلصت (0/50) — مش مشكلة تصميم.

### إعادة التشغيل
بعد إعادة ضبط حصة OpenRouter اليومية (00:00 UTC)، التشغيل الكامل:
```
python -m scripts.evaluate_ragas            # الـ34 سؤال (subset references تلقائياً)
python -m scripts.evaluate_ragas --ids CI-01   # سؤال واحد محدد
```
النتائج بتندمج مع `ragas_results.json` (نفس الـid يتحدّث، الجديد يتضاف) — مش بيتمسح اللي اتعمل قبل كده.

### تنسيق المخرجات
يُكتبت النتائج إلى `backend/eval/ragas_results.json` تحتوي على: الموديل المستخدم للتوليد والقاضي، عدد طلبات OpenRouter قبل/بعد، والدرجات لكل سؤال (faithfulness, answer_relevancy, context_precision, context_recall).

### الصفوف المرجعية (Ground-truth)
`backend/eval/ragas_references.json` يحتوي على مراجع مكتوبة يدوياً من المستندات الفعلية للحالات PP-01، PP-03، CI-01 (مستخدمة في context precision/recall التي تحتاج مرجع).

---

## 3. التتبع (Tracing) — PRD §9 / Tech-Stack §7

أُضيفت الفقرة في Tech-Stack §7: تم اختيار **LangSmith** للتتبع (المكتبة `langsmith` مثبتة بالفعل كثانية langgraph، وتتكامل مع LangGraph عبر العدادات)، مع تفعيل مشروط عبر متغيرات البيئة (`LANGSMITH_TRACING=true`، `LANGSMITH_API_KEY`، `LANGSMITH_PROJECT`). راجع Tech-Stack §7 للتفاصيل.

### المشي اليدوي (Walkthrough) — 2026-11-27

- **التوصيل:** env-driven بالكامل (`LANGSMITH_TRACING=true` + `LANGSMITH_API_KEY` + `LANGSMITH_PROJECT=company-ai-assistant`) — صفر تعديل في كود الـgraph؛ LangGraph بيبعت trace تلقائي لكل turn.
- **التجربة:** instance backend جديد على 8001 بـ`--reload`، تسجيل دخول admin demo، و`/chat` turn واحد ("إيه نسبة الدفعة المقدمة في Plan A؟") → HTTP 200، `X-Conversation-Id: dfcb3b62-1ad7-4d60-a701-0b1a3c29da05`.
- **النتيجة على اللوحة (LangSmith project `company-ai-assistant`):** الـtrace ظهر كامل بـ13 run، كل node كخطوة مستقلة وكلها `status=success`:
  `LangGraph` (root) → `load_history` → `rewrite_question` → `decide_category` → `check_permission` → `route_after_permission` → `select_action` → `route_after_action` → `retrieve` → `route_after_retrieve` → `self_check` → `route_after_self_check` → `respond`.
- **فحص الحساسية:** الـstate بيتحمل فيه `user_id` (UUID بس، مش JWT)، `role`، نص السؤال/الرد (بيانات وهمية)، `conversation_id`، `model` (اسم) — **مفيش auth token ولا API key ولا PII** جوه الـtrace payloads.
- الـinterrupt path (HITL) مش متفعّل في التجربة دي (سؤال معرفة عادي) — التتبع بيغطيه تلقائياً لو حصل (نفس الـgraph).
