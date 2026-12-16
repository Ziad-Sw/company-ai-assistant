"""
Wrapper رفيع حوالين OpenRouter (Tech-Stack.md قسم 4 — الموديلات المجانية بس).

- قائمة الموديلات: httpx مباشرة على /models (metadata endpoint، مش محتاج الـSDK).
- المحادثة: openai SDK (OpenAI-compatible) على نفس الـbase URL بـOPENROUTER_API_KEY.
"""

import logging
import math
import time
from collections.abc import AsyncGenerator
from functools import lru_cache

import httpx
from openai import APIError, AsyncOpenAI

from app.core.config import get_settings

logger = logging.getLogger(__name__)

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
_MODELS_TIMEOUT_SECONDS = 15
_MODELS_CACHE_TTL_SECONDS = 300
# لو OpenRouter /models فشل، بنخدم آخر قائمة ناجحة لحد ساعة — بعد كده بنفشل
# عشان مايفضلش عندنا catalog قديم موديلات اختفت من فترة طويلة.
_MODELS_STALE_MAX_AGE_SECONDS = 3600
# موديل فشل مؤقتاً (429/5xx/شبكة/رد فاضي) بيتخطّى في الاختيار والـfallback
# لمدة دقيقتين. المدة قصيرة عن قصد: الموديلات المجانية بترجع بسرعة، والـcatalog
# نفسه بيتجدد كل 5 دقايق.
_MODEL_QUARANTINE_SECONDS = 120
_MAX_QUARANTINE_ENTRIES = 64
# أقصى عدد موديلات في نداء واحد: الموديل المطلوب + بديلين. كل موديل بياخد
# محاولة واحدة لكل دالة، فالـfallback محدد ومالوش loop مفتوح.
_MAX_MODEL_ATTEMPTS = 3
# أدنى context مسموح. أسوأ حالة grounded prompt محسوبة من الحدود الفعلية:
# 10 رسايل history × 4096 output tokens = 40,960 + 5 chunks × 650 = 3,250
# + system/question/XML ≈ 1,500 + output 4096 ≈ 49,800 tokens. 65,536 بتدي
# هامش للـtokenizers المختلفة (العربي/الإنجليزي) وللـoverhead.
_MIN_MODEL_CONTEXT_LENGTH = 65_536
# 400/401/403 مش مشكلة موديل — fallback لموديل تاني مش هينفع (طلب غلط أو
# credentials غلط)، فبنفشل فوراً بدل ما نصرف محاولات على كل الموديلات.
_NON_FALLBACK_STATUS_CODES = frozenset({400, 401, 403})

_models_cache: tuple[float, list[dict]] | None = None
_model_failures: dict[str, float] = {}
# سقف لطول الرد: موديل مجاني داخل في loop مايفضلش ماسك الـconnection والـworker من غير نهاية.
# 2048 كانت بتتفصّد بالكامل في reasoning tokens على الموديلات الـreasoning
# (المقاس فعلياً على nemotron في scripts/diagnose_empty_responses.py:
# reasoning=2048 وcontent=0 مع finish_reason=length) — 4096 بيسيب مساحة للـcontent.
_MAX_OUTPUT_TOKENS = 4096
# رد الـcategory decision قصير (token واحد)، بس الـreasoning بتاع الموديلات
# المجانية بيتحسب من نفس الحد — 512 كانت بتتنافس والـcontent بييجي فاضي مع
# finish_reason=stop (اتقاست فعلياً على nemotron في اختبارات الـrouting)،
# فالحد بقى بنفس سقف الرد العادي.
_DECISION_MAX_TOKENS = 2048


@lru_cache
def _get_client() -> AsyncOpenAI:
    return AsyncOpenAI(
        base_url=OPENROUTER_BASE_URL,
        api_key=get_settings().openrouter_api_key.get_secret_value(),
    )


async def list_free_models(force_refresh: bool = False) -> list[dict]:
    """
    يرجّع الموديلات المؤهّلة من OpenRouter: [{"id", "name", "context_length"}].

    المؤهّل = مجاني **فعلاً** (كل أسعاره صفر ومفيش overrides)، نصّي الإدخال
    والإخراج، بيدعم tools، وcontext كافي لأسوأ prompt. القائمة مرتبة ترتيب
    ثابت: الأكبر context الأول ثم الـid — عشان أول موديل (الافتراضي في الواجهة)
    مايتغيّرش مع ترتيب OpenRouter.

    النتيجة متخزنة in-memory بـTTL خمس دقايق — /chat بيحقق منها في كل request،
    والـcache بيمنع إن كل رسالة تصرف request لـOpenRouter. `force_refresh=True`
    بيتخطّى الـcache لو محتاجين قائمة حديثة. لو الـrefresh فشل بنخدم آخر قائمة
    ناجحة لحد ساعة (`_MODELS_STALE_MAX_AGE_SECONDS`).

    Raises:
        httpx.HTTPError: OpenRouter مش متاح أو رجّع status غلط، ومفيش cache صالح.
        ValueError, KeyError: OpenRouter رجّع 200 بس بشكل مش متوقع، ومفيش cache صالح.
    """
    global _models_cache
    now = time.monotonic()
    if not force_refresh:
        fresh_models = _fresh_cached_models(now)
        if fresh_models is not None:
            return _copy_models(fresh_models)
    try:
        models = await _fetch_free_models()
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        if _models_cache is not None and now - _models_cache[0] <= _MODELS_STALE_MAX_AGE_SECONDS:
            logger.warning(
                "OpenRouter /models refresh failed; serving stale cache (%ds old): %r",
                now - _models_cache[0],
                exc,
            )
            return _copy_models(_models_cache[1])
        raise
    _models_cache = (now, models)
    return _copy_models(models)


def _fresh_cached_models(now: float) -> list[dict] | None:
    if _models_cache is None or now - _models_cache[0] >= _MODELS_CACHE_TTL_SECONDS:
        return None
    return _models_cache[1]


def _copy_models(models: list[dict]) -> list[dict]:
    return [dict(model) for model in models]


async def _fetch_free_models() -> list[dict]:
    async with httpx.AsyncClient(timeout=_MODELS_TIMEOUT_SECONDS) as client:
        response = await client.get(f"{OPENROUTER_BASE_URL}/models")
        response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("OpenRouter /models response is missing a data list")  # noqa: TRY004 — شكل رد خارجي مش نوع argument
    return filter_free_models(payload["data"])


def filter_free_models(raw_models: list[object]) -> list[dict]:
    """يفلتر رد OpenRouter الخام ويرجّع قائمة مرتبة بالعقد العام للـAPI."""
    eligible: list[dict] = []
    seen: set[str] = set()
    for raw_model in raw_models:
        if not isinstance(raw_model, dict) or not _is_eligible_model(raw_model):
            continue
        model_id = raw_model["id"]
        if model_id in seen:
            continue
        seen.add(model_id)
        eligible.append(
            {
                "id": model_id,
                "name": raw_model["name"],
                "context_length": raw_model["context_length"],
            }
        )
    # ترتيب ثابت: الأكبر context الأول، والـid بيكسر التعادل. OpenRouter
    # مابيضمنش ترتيب ثابت، والواجهة بتاخد أول موديل كافتراضي.
    eligible.sort(key=lambda model: (-model["context_length"], model["id"]))
    return eligible


def _is_eligible_model(model: dict) -> bool:
    model_id = model.get("id")
    name = model.get("name")
    context_length = model.get("context_length")
    supported_parameters = model.get("supported_parameters")
    return (
        isinstance(model_id, str)
        and bool(model_id.strip())
        and isinstance(name, str)
        and bool(name.strip())
        and isinstance(context_length, int)
        and not isinstance(context_length, bool)
        and context_length >= _MIN_MODEL_CONTEXT_LENGTH
        and _is_free(model.get("pricing"))
        and _is_text_chat(model.get("architecture"))
        and isinstance(supported_parameters, list)
        and "tools" in supported_parameters
    )


def _is_free(pricing: object) -> bool:
    # الـrouters (openrouter/auto وغيره) سعرها "-1" = متغير، مش مجاني.
    # "overrides" فيها أسعار tiered للـprompts الطويلة، فموديل عنده overrides
    # ممكن يتحاسب فوق عدد tokens معين حتى لو السعر الأساسي صفر.
    if not isinstance(pricing, dict) or pricing.get("overrides"):
        return False
    # prompt/completion لازم موجودين وصريحين صفر: dict فاضي أو ناقص fields
    # مايتعاملش كمجاني بالغلط.
    if not _is_zero_price(pricing.get("prompt")) or not _is_zero_price(pricing.get("completion")):
        return False
    return all(
        key == "overrides" or _is_zero_price(value)
        for key, value in pricing.items()
    )


def _is_zero_price(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return False
    try:
        price = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(price) and price == 0


def _is_text_chat(architecture: object) -> bool:
    # موديلات النص بس: الـoutput لازم يكون نصي بالكامل (بيستبعد موديلات الـaudio
    # زي Lyria)، والـinput لازم يقبل text (موديلات الـvision النصية عادية —
    # إحنا بنبعت text بس).
    if not isinstance(architecture, dict):
        return False
    inputs = architecture.get("input_modalities") or []
    outputs = architecture.get("output_modalities") or []
    return isinstance(inputs, list) and isinstance(outputs, list) and "text" in inputs and outputs == ["text"]


def choose_default_model(models: list[dict]) -> str | None:
    """أول موديل صالح مش في quarantine (أو أول موديل لو كله متعطل مؤقتاً)."""
    ordered = _order_models(models, time.monotonic())
    return ordered[0]["id"] if ordered else None


def _order_models(models: list[dict], now: float) -> list[dict]:
    healthy: list[dict] = []
    quarantined: list[dict] = []
    for model in models:
        target = quarantined if _is_quarantined(model["id"], now) else healthy
        target.append(model)
    return [*healthy, *quarantined]


def _is_quarantined(model: str, now: float) -> bool:
    expires_at = _model_failures.get(model)
    if expires_at is None:
        return False
    if expires_at <= now:
        _model_failures.pop(model, None)
        return False
    return True


def _quarantine_model(model: str, now: float | None = None) -> None:
    now = time.monotonic() if now is None else now
    _model_failures.pop(model, None)
    _model_failures[model] = now + _MODEL_QUARANTINE_SECONDS
    while len(_model_failures) > _MAX_QUARANTINE_ENTRIES:
        _model_failures.pop(next(iter(_model_failures)))


def _clear_model_failure(model: str) -> None:
    _model_failures.pop(model, None)


async def _model_candidates(requested_model: str | None) -> list[str]:
    """الموديل المطلوب + بدائل مؤهلة، مع تخطّي اللي في quarantine."""
    try:
        models = await list_free_models()
    except (httpx.HTTPError, ValueError, KeyError):
        # /chat كان لسه متحقق من الموديل من نفس الـcache؛ لو الـcache اختفى
        # دلوقتي، محاولة الموديل المطلوب أفضل من فشل فوري.
        return [requested_model] if requested_model else []
    if not models:
        return [requested_model] if requested_model else []

    now = time.monotonic()
    ids = [model["id"] for model in models]
    healthy = [model["id"] for model in models if not _is_quarantined(model["id"], now)]
    candidates: list[str] = []
    if requested_model is not None and requested_model in healthy:
        candidates.append(requested_model)
    candidates.extend(model_id for model_id in healthy if model_id not in candidates)
    if not candidates:
        # كل الموديلات quarantined: منحاول واحد بس بدل ما نلف على الكل كل retry.
        fallback = requested_model if requested_model in ids else ids[0]
        candidates.append(fallback)
    return candidates[:_MAX_MODEL_ATTEMPTS]


def _should_try_next_model(exc: APIError) -> bool:
    return getattr(exc, "status_code", None) not in _NON_FALLBACK_STATUS_CODES


class ChatCompletionStream:
    """Async iterator للنص مع تسجيل الموديل اللي بعت أول token فعلاً."""

    def __init__(self, model: str, messages: list[dict]) -> None:
        self.model_used: str | None = None
        self._iterator = self._stream(model, messages)

    def __aiter__(self) -> AsyncGenerator[str, None]:
        return self._iterator

    async def _stream(self, model: str, messages: list[dict]) -> AsyncGenerator[str, None]:
        candidates = await _model_candidates(model)
        if not candidates:
            raise ValueError("مفيش موديل OpenRouter مؤهل متاح دلوقتي")

        for index, candidate in enumerate(candidates):
            emitted = False
            try:
                stream = await _get_client().chat.completions.create(
                    model=candidate, messages=messages, stream=True, max_tokens=_MAX_OUTPUT_TOKENS
                )
                # async with: لو العميل قفل الاتصال في النص، الـstream لـOpenRouter يتقفل هو كمان.
                async with stream:
                    async for chunk in stream:
                        if chunk.choices and chunk.choices[0].delta.content:
                            if not emitted:
                                self.model_used = candidate
                            emitted = True
                            yield chunk.choices[0].delta.content
            except APIError as exc:
                if emitted:
                    _quarantine_model(candidate)
                    raise
                if not _should_try_next_model(exc):
                    raise
                _quarantine_model(candidate)
                if index + 1 == len(candidates):
                    raise
                logger.warning(
                    "OpenRouter stream failed; trying next eligible model (model=%s, next=%s): %r",
                    candidate,
                    candidates[index + 1],
                    exc,
                )
                continue

            if emitted:
                _clear_model_failure(candidate)
                return
            _quarantine_model(candidate)
            logger.warning("Empty answer stream; trying next eligible model (model=%s)", candidate)


def stream_chat_completion(model: str, messages: list[dict]) -> ChatCompletionStream:
    """
    يبعت المحادثة لـOpenRouter بـstream=True ويرجّع النص قطعة قطعة أول ما توصل.

    لو الموديل فشل قبل أي token (429/5xx/شبكة/stream فاضي) بندوّر على بديل
    مؤهل — بحد أقصى `_MAX_MODEL_ATTEMPTS` موديلات. لو اتبعت token بالفعل
    مفيش fallback (مش هنكرر نص للمستخدم)، والخطأ بيطلع للـnode اللي بيحوّله
    لـerror event. `model_used` بيسجل الموديل اللي بعت أول token فعلاً.

    Raises:
        openai.APIError: فشل من OpenRouter ومفيش بديل آمن.
        ValueError: مفيش موديل مؤهل ومفيش موديل مطلوب.
    """
    return ChatCompletionStream(model, messages)


async def complete_chat(model: str, messages: list[dict]) -> str:
    """
    رد كامل من غير streaming — لنداءات الـagent القصيرة زي تحديد الـcategory
    (الـwrapper التاني فوق streaming-only، وده مش بديل له).

    لو الموديل رجّع رد فاضي أو فشل مؤقتاً، بندوّر على بديل مؤهل — بحد أقصى
    `_MAX_MODEL_ATTEMPTS` موديلات. الرد الفاضي مش خطأ في حد ذاته: موديلات
    مجانية بترجع ساعات content فاضي ومعاه reasoning كامل (مشكلة موثّقة من
    اختبارات Phase 1)، والـcaller بيعمل fallback الآمن بتاعه لو الكل فاضي.

    Raises:
        openai.APIError: فشل من OpenRouter ومفيش بديل آمن.
        ValueError: مفيش موديل مؤهل ومفيش موديل مطلوب.
    """
    candidates = await _model_candidates(model)
    if not candidates:
        raise ValueError("مفيش موديل OpenRouter مؤهل متاح دلوقتي")

    for index, candidate in enumerate(candidates):
        try:
            response = await _get_client().chat.completions.create(
                model=candidate, messages=messages, max_tokens=_DECISION_MAX_TOKENS
            )
        except APIError as exc:
            if not _should_try_next_model(exc):
                raise
            _quarantine_model(candidate)
            if index + 1 == len(candidates):
                raise
            logger.warning(
                "OpenRouter completion failed; trying next eligible model (model=%s, next=%s): %r",
                candidate,
                candidates[index + 1],
                exc,
            )
            continue

        content = response.choices[0].message.content if response.choices else None
        if content:
            _clear_model_failure(candidate)
            return content
        _quarantine_model(candidate)
        logger.warning("Empty completion; trying next eligible model (model=%s)", candidate)
    return ""
