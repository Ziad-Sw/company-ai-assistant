"""
اختبارات أوفلاين لفلترة موديلات OpenRouter والـcache والـfallback/quarantine.

طريقة التشغيل (من فولدر backend/، والـvenv مفعّلة):
    python -m scripts.test_model_selection

مفيش شبكة ولا DB ولا quota: رد /models الخام fixture، والـOpenRouter client
متعمول patch. بيغطي:
  - الفلترة الصارمة: مجاني فعلاً بكل الأسعار، مفيش overrides، نص بس،
    وcontext كافي — من غير شرط دعم tools.
  - الترتيب الثابت (الأكبر context ثم id) والافتراضي.
  - cache: TTL، stale bounded fallback، وforce refresh.
  - quarantine المؤقت واختيار الموديلات والـfallback.
  - fallback في complete_chat/stream_chat_completion قبل أي token فقط.
  - ربط /chat validation بنفس القائمة.
"""

import asyncio
import sys
import time
from types import SimpleNamespace

import httpx
from fastapi import HTTPException
from openai import APIError

from app.api import chat
from app.llm import openrouter_client
from app.rag.chunking import CHUNK_SIZE_TOKENS

failures = 0


def check(condition: bool, message: str) -> None:
    global failures
    if not condition:
        failures += 1
        print(f"[FAIL] {message}")


def _pricing(**overrides: object) -> dict:
    prices = {
        "prompt": "0",
        "completion": "0",
        "request": "0",
        "image": "0",
        "image_output": "0",
        "audio": "0",
        "audio_output": "0",
        "input_audio_cache": "0",
        "input_cache_read": "0",
        "input_cache_write": "0",
        "input_cache_write_1h": "0",
        "internal_reasoning": "0",
        "web_search": "0",
        "overrides": None,
    }
    prices.update(overrides)
    return prices


def _model(
    model_id: str,
    *,
    context_length: int = 100_000,
    pricing: dict | None = None,
    inputs: list[str] | None = None,
    outputs: list[str] | None = None,
    supported_parameters: list[str] | None = None,
) -> dict:
    return {
        "id": model_id,
        "name": model_id,
        "context_length": context_length,
        "pricing": _pricing() if pricing is None else pricing,
        "architecture": {
            "input_modalities": ["text"] if inputs is None else inputs,
            "output_modalities": ["text"] if outputs is None else outputs,
        },
        "supported_parameters": ["tools"] if supported_parameters is None else supported_parameters,
    }


def _reset_state() -> None:
    openrouter_client._models_cache = None
    openrouter_client._model_failures.clear()


def check_filtering() -> None:
    raw = [
        _model("small", context_length=100_000),
        _model("large", context_length=1_000_000),
        _model("medium", context_length=200_000),
        _model("duplicate", context_length=200_000),
        _model("duplicate", context_length=999_999),
        _model("paid-request", pricing=_pricing(request="0.000001")),
        _model("missing-completion", pricing={"prompt": "0"}),
        _model("empty-pricing", pricing={}),
        _model("tiered", pricing=_pricing(overrides=[{"min_prompt_tokens": 1000, "prompt": "0.1"}])),
        _model("audio-out", outputs=["audio"]),
        _model("no-text-input", inputs=["image"], outputs=["text"]),
        _model("without-tools", supported_parameters=["temperature"]),
        _model("too-small", context_length=32_768),
        _model("bad-price", pricing=_pricing(request="free")),
        {"id": "missing-name", "context_length": 100_000},
        "not-a-model",
    ]
    raw.append({key: value for key, value in _model("missing-parameters", context_length=120_000).items() if key != "supported_parameters"})
    models = openrouter_client.filter_free_models(raw)
    ids = [model["id"] for model in models]
    check(
        ids == ["large", "duplicate", "medium", "missing-parameters", "small", "without-tools"],
        f"filtered/sorted ids = {ids!r}",
    )
    check(models[1]["context_length"] == 200_000, "duplicate id kept the wrong entry")
    check(openrouter_client.choose_default_model(models) == "large", "default is not the largest context")

    worst_case_tokens = (
        10 * openrouter_client._MAX_OUTPUT_TOKENS
        + 5 * CHUNK_SIZE_TOKENS
        + openrouter_client._MAX_OUTPUT_TOKENS
        + 1_500
    )
    check(
        openrouter_client._MIN_MODEL_CONTEXT_LENGTH >= worst_case_tokens,
        f"minimum context {openrouter_client._MIN_MODEL_CONTEXT_LENGTH} < worst case {worst_case_tokens}",
    )
    print("[PASS] strict eligibility filtering without tools requirement, deterministic order, context bound")


def check_cache() -> None:
    _reset_state()
    original_fetch = openrouter_client._fetch_free_models
    calls = {"count": 0}
    current = [_model("A", context_length=1_000_000)]

    async def fake_fetch() -> list[dict]:
        calls["count"] += 1
        return current

    openrouter_client._fetch_free_models = fake_fetch  # type: ignore[assignment]
    try:
        async def run_cases() -> None:
            nonlocal current
            fresh = await openrouter_client.list_free_models()
            check(calls["count"] == 1, "first call did not fetch")
            check([model["id"] for model in fresh] == ["A"], f"fresh result = {fresh!r}")
            fresh[0]["name"] = "mutated"
            cached = await openrouter_client.list_free_models()
            check(calls["count"] == 1, "fresh cache caused another fetch")
            check(cached[0]["name"] == "A", "returned model dicts alias the cache")

            current = [_model("B", context_length=1_000_000)]
            refreshed = await openrouter_client.list_free_models(force_refresh=True)
            check(calls["count"] == 2, "force_refresh did not fetch")
            check([model["id"] for model in refreshed] == ["B"], f"refresh result = {refreshed!r}")

            openrouter_client._models_cache = (
                time.monotonic() - openrouter_client._MODELS_CACHE_TTL_SECONDS - 1,
                [_model("stale")],
            )

            async def failing_fetch() -> list[dict]:
                raise httpx.HTTPError("down")

            openrouter_client._fetch_free_models = failing_fetch  # type: ignore[assignment]
            stale = await openrouter_client.list_free_models()
            check([model["id"] for model in stale] == ["stale"], "stale cache was not served")

            openrouter_client._models_cache = (
                time.monotonic() - openrouter_client._MODELS_STALE_MAX_AGE_SECONDS - 1,
                [_model("too-old")],
            )
            try:
                await openrouter_client.list_free_models()
            except httpx.HTTPError:
                pass
            else:
                check(False, "expired stale cache did not raise")

            openrouter_client._models_cache = None
            try:
                await openrouter_client.list_free_models()
            except httpx.HTTPError:
                pass
            else:
                check(False, "fetch failure without cache did not raise")

        asyncio.run(run_cases())
    finally:
        openrouter_client._fetch_free_models = original_fetch  # type: ignore[assignment]
        _reset_state()
    print("[PASS] cache TTL, stale bound, and force refresh")


def check_quarantine_and_candidates() -> None:
    _reset_state()
    models = [
        _model("A", context_length=1_000_000),
        _model("B", context_length=900_000),
        _model("C", context_length=800_000),
        _model("D", context_length=700_000),
    ]
    openrouter_client._models_cache = (time.monotonic(), models)

    async def candidates(requested: str | None) -> list[str]:
        return await openrouter_client._model_candidates(requested)

    check(asyncio.run(candidates("B")) == ["B", "A", "C"], "requested model is not first")
    check(asyncio.run(candidates(None)) == ["A", "B", "C"], "default candidate order changed")
    check(asyncio.run(candidates("D")) == ["D", "A", "B"], "candidate list exceeded the attempt cap")

    models = models[:3]
    openrouter_client._models_cache = (time.monotonic(), models)
    now = time.monotonic()
    openrouter_client._quarantine_model("A", now)
    openrouter_client._quarantine_model("B", now)
    check(asyncio.run(candidates("B")) == ["C"], "quarantined requested model was not skipped")
    check(openrouter_client.choose_default_model(models) == "C", "default did not skip quarantined models")

    openrouter_client._quarantine_model("C", now)
    check(asyncio.run(candidates("B")) == ["B"], "all-quarantined fallback should try only one model")

    openrouter_client._model_failures["A"] = now - 1
    check(openrouter_client.choose_default_model(models) == "A", "expired quarantine was not cleared")
    _reset_state()
    print("[PASS] quarantine and bounded candidate selection")


class _FakeStream:
    def __init__(self, pieces: list[str], error: APIError | None = None) -> None:
        self._pieces = pieces
        self._error = error

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args) -> bool:
        return False

    def __aiter__(self):
        return self._iterate()

    async def _iterate(self):
        for piece in self._pieces:
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=piece))])
        if self._error is not None:
            raise self._error


class _FakeCompletions:
    def __init__(self, outcomes: dict[str, object]) -> None:
        self.outcomes = outcomes
        self.calls: list[str] = []

    async def create(self, **kwargs):
        model = kwargs["model"]
        self.calls.append(model)
        outcome = self.outcomes[model]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class _FakeClient:
    def __init__(self, outcomes: dict[str, object]) -> None:
        self.completions = _FakeCompletions(outcomes)
        self.chat = SimpleNamespace(completions=self.completions)


def _completion(content: str | None):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))] if content is not None else []
    )


class _StatusError(APIError):
    def __init__(self, status_code: int) -> None:
        super().__init__("boom", request=None, body=None)
        self.status_code = status_code


def check_complete_fallback() -> None:
    _reset_state()
    openrouter_client._models_cache = (
        time.monotonic(),
        [_model("A", context_length=1_000_000), _model("B", context_length=900_000)],
    )
    original_client = openrouter_client._get_client

    client = _FakeClient(
        {
            "A": APIError("boom", request=None, body=None),
            "B": _completion("ok"),
        }
    )
    openrouter_client._get_client = lambda: client  # type: ignore[assignment]
    try:
        answer = asyncio.run(openrouter_client.complete_chat("A", []))
        check(answer == "ok", f"fallback answer = {answer!r}")
        check(client.completions.calls == ["A", "B"], f"calls = {client.completions.calls!r}")
        check(openrouter_client._is_quarantined("A", time.monotonic()), "failed model was not quarantined")
        check(not openrouter_client._is_quarantined("B", time.monotonic()), "successful model was quarantined")

        openrouter_client._model_failures.clear()
        client = _FakeClient({"A": _completion(None), "B": _completion("from B")})
        openrouter_client._get_client = lambda: client  # type: ignore[assignment]
        answer = asyncio.run(openrouter_client.complete_chat("A", []))
        check(answer == "from B", f"empty fallback answer = {answer!r}")
        check(client.completions.calls == ["A", "B"], "empty completion did not fall back")

        openrouter_client._model_failures.clear()
        client = _FakeClient({"A": _StatusError(401), "B": _completion("should not happen")})
        openrouter_client._get_client = lambda: client  # type: ignore[assignment]
        try:
            asyncio.run(openrouter_client.complete_chat("A", []))
        except APIError:
            pass
        else:
            check(False, "auth error did not raise")
        check(client.completions.calls == ["A"], "auth error incorrectly tried another model")
        check(not openrouter_client._is_quarantined("A", time.monotonic()), "auth error quarantined the model")
    finally:
        openrouter_client._get_client = original_client  # type: ignore[assignment]
        _reset_state()
    print("[PASS] complete_chat fallback and non-fallback errors")


def check_stream_fallback() -> None:
    _reset_state()
    openrouter_client._models_cache = (
        time.monotonic(),
        [_model("A", context_length=1_000_000), _model("B", context_length=900_000)],
    )
    original_client = openrouter_client._get_client

    async def collect(model: str) -> tuple[list[str], APIError | None, str | None]:
        pieces: list[str] = []
        raised: APIError | None = None
        stream = openrouter_client.stream_chat_completion(model, [])
        try:
            async for piece in stream:
                pieces.append(piece)
        except APIError as exc:
            raised = exc
        return pieces, raised, stream.model_used

    client = _FakeClient(
        {
            "A": APIError("boom", request=None, body=None),
            "B": _FakeStream(["from ", "B"]),
        }
    )
    openrouter_client._get_client = lambda: client  # type: ignore[assignment]
    try:
        pieces, raised, model_used = asyncio.run(collect("A"))
        check(pieces == ["from ", "B"], f"fallback stream pieces = {pieces!r}")
        check(raised is None, "fallback stream raised")
        check(model_used == "B", f"fallback answer model = {model_used!r}")
        check(client.completions.calls == ["A", "B"], "stream did not fall back before tokens")
        check(openrouter_client._is_quarantined("A", time.monotonic()), "stream failure not quarantined")

        openrouter_client._model_failures.clear()
        client = _FakeClient(
            {
                "A": _FakeStream([]),
                "B": _FakeStream(["empty ", "fallback"]),
            }
        )
        openrouter_client._get_client = lambda: client  # type: ignore[assignment]
        pieces, raised, model_used = asyncio.run(collect("A"))
        check(pieces == ["empty ", "fallback"], f"empty stream fallback = {pieces!r}")
        check(model_used == "B", f"empty fallback answer model = {model_used!r}")
        check(client.completions.calls == ["A", "B"], "empty stream did not fall back")

        openrouter_client._model_failures.clear()
        error = APIError("after token", request=None, body=None)
        client = _FakeClient(
            {
                "A": _FakeStream(["partial"], error),
                "B": _FakeStream(["should not happen"]),
            }
        )
        openrouter_client._get_client = lambda: client  # type: ignore[assignment]
        pieces, raised, model_used = asyncio.run(collect("A"))
        check(pieces == ["partial"], f"partial stream pieces = {pieces!r}")
        check(raised is error, "partial stream error did not propagate")
        check(model_used == "A", f"partial stream answer model = {model_used!r}")
        check(client.completions.calls == ["A"], "stream retried after emitting tokens")
    finally:
        openrouter_client._get_client = original_client  # type: ignore[assignment]
        _reset_state()
    print("[PASS] stream fallback only before the first token")


def check_chat_validation() -> None:
    _reset_state()
    original_fetch = chat.fetch_free_models_or_502

    async def fake_fetch() -> list[dict]:
        return [_model("eligible")]

    chat.fetch_free_models_or_502 = fake_fetch  # type: ignore[assignment]
    try:
        accepted = chat.ChatRequest(message="hello", model="eligible")
        check(asyncio.run(chat.require_free_model(accepted)) is accepted, "eligible model was rejected")
        rejected = chat.ChatRequest(message="hello", model="not-eligible")
        try:
            asyncio.run(chat.require_free_model(rejected))
        except HTTPException as exc:
            check(exc.status_code == 422, f"rejection status = {exc.status_code}")
        else:
            check(False, "unqualified model was accepted")
    finally:
        chat.fetch_free_models_or_502 = original_fetch  # type: ignore[assignment]
        _reset_state()
    print("[PASS] /chat validates against the filtered model list")


def main() -> int:
    check_filtering()
    check_cache()
    check_quarantine_and_candidates()
    check_complete_fallback()
    check_stream_fallback()
    check_chat_validation()
    if failures:
        print(f"\n{failures} failure(s).")
        return 1
    print("\nAll checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
