"""أكواد أخطاء SSE المشتركة بين الـAPI والـagent — عقد ثابت للـfrontend."""

from openai import APIError

ERROR_CODE_RATE_LIMITED = "rate_limited"
ERROR_CODE_MODEL_FAILED = "model_failed"
ERROR_CODE_EMPTY_ANSWER = "empty_answer"
ERROR_CODE_RETRIEVAL_FAILED = "retrieval_failed"
ERROR_CODE_INTERNAL_ERROR = "internal_error"


def error_code_for_api_error(exc: APIError) -> str:
    """429 من OpenRouter = rate limit؛ أي فشل موديل تاني = model_failed."""
    return ERROR_CODE_RATE_LIMITED if getattr(exc, "status_code", None) == 429 else ERROR_CODE_MODEL_FAILED
