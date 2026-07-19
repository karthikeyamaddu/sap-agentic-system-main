"""
llm/providers/groq.py
=====================
Production-quality Groq provider adapter for the LLM Runtime Layer.

This is the ONLY file in the project that may import the Groq SDK.  No
agent, tool, runtime component, or test should depend on Groq SDK types.

Design
------
``GroqProvider`` subclasses :class:`~llm.base.BaseLLMProvider` and
implements all required provider methods.  SDK requests, responses, and
exceptions are normalised at this boundary.  The rest of the system sees
only :class:`~llm.models.LLMResponse` and :class:`~llm.exceptions.LLMError`
subclasses.

API key resolution mirrors ``GeminiProvider``:

1. Explicit ``api_key`` constructor argument.
2. ``GROQ_API_KEYS`` environment variable, comma-separated; first key is
   selected.
3. ``GROQ_API_KEY`` environment variable.

All available keys are stored internally as an immutable tuple for future
key rotation support.  Keys are never logged or exposed.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Iterator

try:  # pragma: no cover - exercised via mocks in the smoke test
    import groq as _groq_sdk
    from groq import Groq as _GroqClient
except Exception:  # pragma: no cover - allows import without optional SDK
    _groq_sdk = None
    _GroqClient = None

from llm.base import BaseLLMProvider
from llm.exceptions import (
    LLMAuthorizationError,
    LLMAuthenticationError,
    LLMConfigurationError,
    LLMConnectionError,
    LLMError,
    LLMModelNotFoundError,
    LLMProviderError,
    LLMRateLimitError,
    LLMResponseFormatError,
    LLMTimeoutError,
    LLMUnsupportedFeatureError,
    LLMValidationError,
    exception_from_provider,
    exception_from_status,
)
from llm.models import (
    FinishReason,
    GenerationConfig,
    LLMRequest,
    LLMResponse,
    ModelInfo,
    ResponseFormat,
    TokenUsage,
)
from llm.prompt_manager import PromptManager

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_PROVIDER_NAME = "groq"
_DEFAULT_MODEL = "llama-3.3-70b-versatile"

_FINISH_REASON_MAP: dict[str | None, FinishReason] = {
    None: FinishReason.UNKNOWN,
    "stop": FinishReason.STOP,
    "length": FinishReason.MAX_TOKENS,
    "tool_calls": FinishReason.TOOL_CALL,
    "function_call": FinishReason.TOOL_CALL,
    "content_filter": FinishReason.SAFETY,
}

_GROQ_LLAMA_3_3_70B = ModelInfo(
    provider=_PROVIDER_NAME,
    model="llama-3.3-70b-versatile",
    display_name="Llama 3.3 70B Versatile",
    context_window=131_072,
    max_output_tokens=32_768,
    supports_streaming=True,
    supports_json=True,
    supports_tools=True,
    supports_vision=False,
    supports_embeddings=False,
    version="3.3",
)

_GROQ_LLAMA_3_1_8B = ModelInfo(
    provider=_PROVIDER_NAME,
    model="llama-3.1-8b-instant",
    display_name="Llama 3.1 8B Instant",
    context_window=131_072,
    max_output_tokens=8192,
    supports_streaming=True,
    supports_json=True,
    supports_tools=True,
    supports_vision=False,
    supports_embeddings=False,
    version="3.1",
)

_GROQ_LLAMA3_70B = ModelInfo(
    provider=_PROVIDER_NAME,
    model="llama3-70b-8192",
    display_name="Llama 3 70B",
    context_window=8192,
    max_output_tokens=8192,
    supports_streaming=True,
    supports_json=True,
    supports_tools=True,
    supports_vision=False,
    supports_embeddings=False,
    version="3",
)

_GROQ_LLAMA3_8B = ModelInfo(
    provider=_PROVIDER_NAME,
    model="llama3-8b-8192",
    display_name="Llama 3 8B",
    context_window=8192,
    max_output_tokens=8192,
    supports_streaming=True,
    supports_json=True,
    supports_tools=True,
    supports_vision=False,
    supports_embeddings=False,
    version="3",
)

_GROQ_MIXTRAL = ModelInfo(
    provider=_PROVIDER_NAME,
    model="mixtral-8x7b-32768",
    display_name="Mixtral 8x7B",
    context_window=32_768,
    max_output_tokens=32_768,
    supports_streaming=True,
    supports_json=True,
    supports_tools=True,
    supports_vision=False,
    supports_embeddings=False,
    version=None,
)

_GROQ_GEMMA2 = ModelInfo(
    provider=_PROVIDER_NAME,
    model="gemma2-9b-it",
    display_name="Gemma 2 9B IT",
    context_window=8192,
    max_output_tokens=8192,
    supports_streaming=True,
    supports_json=True,
    supports_tools=True,
    supports_vision=False,
    supports_embeddings=False,
    version="2",
)

_GENERIC_GROQ_INFO_TEMPLATE = dict(
    provider=_PROVIDER_NAME,
    display_name="Groq Chat Model",
    context_window=8192,
    max_output_tokens=8192,
    supports_streaming=True,
    supports_json=True,
    supports_tools=True,
    supports_vision=False,
    supports_embeddings=False,
)

_KNOWN_MODELS: dict[str, ModelInfo] = {
    "llama-3.3-70b-versatile": _GROQ_LLAMA_3_3_70B,
    "llama-3.1-8b-instant": _GROQ_LLAMA_3_1_8B,
    "llama3-70b-8192": _GROQ_LLAMA3_70B,
    "llama3-8b-8192": _GROQ_LLAMA3_8B,
    "mixtral-8x7b-32768": _GROQ_MIXTRAL,
    "gemma2-9b-it": _GROQ_GEMMA2,
}


# ---------------------------------------------------------------------------
# Small SDK-shape helpers
# ---------------------------------------------------------------------------


def _get_value(obj: object, name: str, default: Any = None) -> Any:
    """Return ``obj.name`` or ``obj[name]`` without leaking SDK assumptions."""
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _first_choice(sdk_resp: object) -> object | None:
    choices = _get_value(sdk_resp, "choices")
    if choices:
        return choices[0]
    return None


# ---------------------------------------------------------------------------
# GroqProvider
# ---------------------------------------------------------------------------


class GroqProvider(BaseLLMProvider):
    """Groq Chat Completions provider adapter.

    Converts :class:`~llm.models.LLMRequest` objects into Groq
    Chat Completions calls and converts SDK responses into immutable,
    provider-independent :class:`~llm.models.LLMResponse` objects.

    Parameters
    ----------
    model:
        Groq model identifier. Defaults to ``"llama-3.3-70b-versatile"``.
    generation_config:
        Default :class:`~llm.models.GenerationConfig`.
    prompt_manager:
        Optional shared :class:`~llm.prompt_manager.PromptManager`.
    api_key:
        Explicit API key for tests or dependency injection. When omitted,
        ``GROQ_API_KEYS`` or ``GROQ_API_KEY`` is used.
    """

    def __init__(
        self,
        model: str = _DEFAULT_MODEL,
        generation_config: GenerationConfig | None = None,
        prompt_manager: PromptManager | None = None,
        api_key: str | None = None,
    ) -> None:
        super().__init__(
            provider_name=_PROVIDER_NAME,
            default_model=model,
            default_config=generation_config,
            prompt_manager=prompt_manager,
        )

        client_class = _GroqClient
        if client_class is None:
            raise LLMConfigurationError(
                "Groq SDK is not installed. Install the 'groq' package.",
                provider=_PROVIDER_NAME,
                model=model,
            )

        resolved_key = self._resolve_api_key(api_key)
        self._api_keys: tuple[str, ...] = self._load_all_keys(api_key)
        self._active_key_index: int = 0
        self._client = client_class(api_key=resolved_key)
        self._initialised: bool = True

        logger.debug(
            "GroqProvider initialised: model=%s keys_available=%d",
            model,
            len(self._api_keys),
        )

    # ------------------------------------------------------------------
    # Abstract method implementations
    # ------------------------------------------------------------------

    def generate(self, request: LLMRequest) -> LLMResponse:
        """Generate a text response for the given request."""
        logger.debug(
            "GroqProvider.generate: model=%s request_id=%s",
            self._default_model,
            request.request_id,
        )
        t_start = time.perf_counter()
        try:
            kwargs = self._build_chat_kwargs(request, stream=False)
            sdk_resp = self._client.chat.completions.create(**kwargs)
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            result = self._build_response(sdk_resp, request, elapsed_ms)
            self.track_usage(result.usage, elapsed_ms)
            logger.info(
                "GroqProvider.generate: model=%s request_id=%s finish=%s "
                "tokens=%d latency_ms=%.1f",
                self._default_model,
                request.request_id,
                result.finish_reason.value,
                result.usage.total_tokens,
                elapsed_ms,
            )
            return result
        except LLMError:
            raise
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            logger.error(
                "GroqProvider.generate error: model=%s request_id=%s "
                "error=%s latency_ms=%.1f",
                self._default_model,
                request.request_id,
                type(exc).__name__,
                elapsed_ms,
            )
            raise self._map_exception(exc, request.request_id) from exc

    def generate_json(self, request: LLMRequest) -> LLMResponse:
        """Generate a JSON-mode response using Groq's response_format."""
        logger.debug(
            "GroqProvider.generate_json: model=%s request_id=%s",
            self._default_model,
            request.request_id,
        )
        if not self.supports_json():
            raise LLMUnsupportedFeatureError(
                f"Groq model '{self._default_model}' does not support JSON mode.",
                provider=_PROVIDER_NAME,
                model=self._default_model,
                request_id=request.request_id,
            )

        t_start = time.perf_counter()
        try:
            kwargs = self._build_chat_kwargs(
                request,
                force_json=True,
                stream=False,
            )
            sdk_resp = self._client.chat.completions.create(**kwargs)
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            result = self._build_response(sdk_resp, request, elapsed_ms)
            self.track_usage(result.usage, elapsed_ms)
            logger.info(
                "GroqProvider.generate_json: model=%s request_id=%s finish=%s "
                "tokens=%d latency_ms=%.1f",
                self._default_model,
                request.request_id,
                result.finish_reason.value,
                result.usage.total_tokens,
                elapsed_ms,
            )
            return result
        except LLMError:
            raise
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            logger.error(
                "GroqProvider.generate_json error: model=%s request_id=%s "
                "error=%s latency_ms=%.1f",
                self._default_model,
                request.request_id,
                type(exc).__name__,
                elapsed_ms,
            )
            raise self._map_exception(exc, request.request_id) from exc

    def stream(self, request: LLMRequest) -> Iterator[LLMResponse]:
        """Stream response chunks as immutable ``LLMResponse`` objects."""
        logger.debug(
            "GroqProvider.stream: model=%s request_id=%s",
            self._default_model,
            request.request_id,
        )
        if not self.supports_streaming():
            raise LLMUnsupportedFeatureError(
                f"Groq model '{self._default_model}' does not support streaming.",
                provider=_PROVIDER_NAME,
                model=self._default_model,
                request_id=request.request_id,
            )

        t_start = time.perf_counter()
        try:
            kwargs = self._build_chat_kwargs(request, stream=True)
            sdk_stream = self._client.chat.completions.create(**kwargs)
            for chunk in sdk_stream:
                elapsed_ms = (time.perf_counter() - t_start) * 1000
                yield self._build_stream_response(chunk, request, elapsed_ms)
        except LLMError:
            raise
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            logger.error(
                "GroqProvider.stream error: model=%s request_id=%s "
                "error=%s latency_ms=%.1f",
                self._default_model,
                request.request_id,
                type(exc).__name__,
                elapsed_ms,
            )
            raise self._map_exception(exc, request.request_id) from exc

    def health(self) -> bool:
        """Return ``True`` when the provider was successfully initialised."""
        return self._initialised

    def model_info(self) -> ModelInfo:
        """Return static metadata for the configured Groq model."""
        if self._default_model in _KNOWN_MODELS:
            return _KNOWN_MODELS[self._default_model]
        return ModelInfo(
            model=self._default_model,
            version=None,
            **_GENERIC_GROQ_INFO_TEMPLATE,  # type: ignore[arg-type]
        )

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve_api_key(explicit_key: str | None) -> str:
        """Return the selected Groq API key, raising on failure."""
        if explicit_key:
            return explicit_key.strip()

        multi = os.environ.get("GROQ_API_KEYS", "").strip()
        if multi:
            first = multi.split(",")[0].strip()
            if first:
                return first

        single = os.environ.get("GROQ_API_KEY", "").strip()
        if single:
            return single

        raise LLMConfigurationError(
            "No Groq API key found. Set GROQ_API_KEY or GROQ_API_KEYS "
            "environment variable.",
            provider=_PROVIDER_NAME,
        )

    @staticmethod
    def _load_all_keys(explicit_key: str | None) -> tuple[str, ...]:
        """Return all available Groq API keys as an immutable tuple."""
        if explicit_key:
            return (explicit_key.strip(),)

        multi = os.environ.get("GROQ_API_KEYS", "").strip()
        if multi:
            keys = tuple(k.strip() for k in multi.split(",") if k.strip())
            if keys:
                return keys

        single = os.environ.get("GROQ_API_KEY", "").strip()
        if single:
            return (single,)

        return ()

    def _build_chat_kwargs(
        self,
        request: LLMRequest,
        *,
        force_json: bool = False,
        stream: bool = False,
    ) -> dict[str, Any]:
        """Convert ``LLMRequest`` into Groq Chat Completions kwargs."""
        config = request.generation_config
        messages = self._build_messages(request)

        kwargs: dict[str, Any] = {
            "model": self._default_model,
            "messages": messages,
            "temperature": config.temperature,
            "n": config.candidate_count,
            "stream": stream,
        }

        if config.top_p is not None:
            kwargs["top_p"] = config.top_p
        if config.max_output_tokens is not None:
            kwargs["max_tokens"] = config.max_output_tokens
        if config.stop_sequences:
            kwargs["stop"] = list(config.stop_sequences)
        if config.seed is not None:
            kwargs["seed"] = config.seed

        if force_json or config.response_format in (
            ResponseFormat.JSON,
            ResponseFormat.STRUCTURED,
        ):
            kwargs["response_format"] = {"type": "json_object"}

        if stream:
            kwargs["stream_options"] = {"include_usage": True}

        return kwargs

    @staticmethod
    def _build_messages(request: LLMRequest) -> list[dict[str, str]]:
        """Build OpenAI-compatible chat messages for Groq."""
        messages: list[dict[str, str]] = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        messages.append({"role": "user", "content": request.user_prompt})
        return messages

    def _build_response(
        self,
        sdk_resp: object,
        request: LLMRequest,
        elapsed_ms: float,
    ) -> LLMResponse:
        """Normalise a non-streaming Groq response."""
        choice = _first_choice(sdk_resp)
        text: str | None = None
        if choice is not None:
            message = _get_value(choice, "message")
            if message is not None:
                text = _get_value(message, "content")

        finish_reason = self._extract_finish_reason(sdk_resp)
        usage = self._extract_usage(sdk_resp)
        self.track_usage(usage, elapsed_ms)

        return LLMResponse(
            text=text,
            provider=_PROVIDER_NAME,
            model=self._default_model,
            finish_reason=finish_reason,
            usage=usage,
            latency_ms=elapsed_ms,
            request_id=request.request_id,
            raw=sdk_resp,
        )

    def _build_stream_response(
        self,
        sdk_chunk: object,
        request: LLMRequest,
        elapsed_ms: float,
    ) -> LLMResponse:
        """Normalise one streaming Groq chunk."""
        choice = _first_choice(sdk_chunk)
        text: str | None = None
        if choice is not None:
            delta = _get_value(choice, "delta")
            if delta is not None:
                text = _get_value(delta, "content")

        finish_reason = self._extract_finish_reason(sdk_chunk)
        usage = self._extract_usage(sdk_chunk)

        return LLMResponse(
            text=text,
            provider=_PROVIDER_NAME,
            model=self._default_model,
            finish_reason=finish_reason,
            usage=usage,
            latency_ms=elapsed_ms,
            request_id=request.request_id,
            raw=sdk_chunk,
        )

    @staticmethod
    def _extract_finish_reason(sdk_resp: object) -> FinishReason:
        """Map Groq finish_reason strings to ``FinishReason``."""
        choice = _first_choice(sdk_resp)
        if choice is None:
            return FinishReason.UNKNOWN
        raw = _get_value(choice, "finish_reason")
        return _FINISH_REASON_MAP.get(raw, FinishReason.UNKNOWN)

    @staticmethod
    def _extract_usage(sdk_resp: object) -> TokenUsage:
        """Extract token usage from a Groq response or stream chunk."""
        usage = _get_value(sdk_resp, "usage")
        if usage is None:
            return TokenUsage()
        return TokenUsage(
            prompt_tokens=_get_value(usage, "prompt_tokens", 0) or 0,
            completion_tokens=_get_value(usage, "completion_tokens", 0) or 0,
            total_tokens=_get_value(usage, "total_tokens", 0) or 0,
        )

    @staticmethod
    def _is_sdk_exception(exc: Exception, *names: str) -> bool:
        """Return true when *exc* is an instance of a named Groq SDK class."""
        if _groq_sdk is None:
            return False
        for name in names:
            cls = getattr(_groq_sdk, name, None)
            if isinstance(cls, type) and isinstance(exc, cls):
                return True
        return False

    def _map_exception(
        self,
        exc: Exception,
        request_id: str | None = None,
    ) -> LLMError:
        """Convert Groq SDK exceptions into LLM layer exceptions."""
        common = dict(
            provider=_PROVIDER_NAME,
            model=self._default_model,
            request_id=request_id,
            cause=exc,
        )

        status_code = getattr(exc, "status_code", None)
        if isinstance(status_code, int):
            return exception_from_status(
                status_code,
                f"Groq request failed: {exc}",
                provider=_PROVIDER_NAME,
                model=self._default_model,
                request_id=request_id,
                provider_error_type=type(exc).__name__,
                cause=exc,
            )

        if self._is_sdk_exception(exc, "AuthenticationError"):
            return LLMAuthenticationError(f"Groq authentication failed: {exc}", **common)

        if self._is_sdk_exception(exc, "PermissionDeniedError"):
            return LLMAuthorizationError(f"Groq access denied: {exc}", **common)

        if self._is_sdk_exception(exc, "RateLimitError"):
            return LLMRateLimitError(f"Groq rate limit / quota exceeded: {exc}", **common)

        if self._is_sdk_exception(exc, "APITimeoutError"):
            return LLMTimeoutError(f"Groq request timed out: {exc}", **common)

        if self._is_sdk_exception(exc, "APIConnectionError"):
            return LLMConnectionError(f"Network error reaching Groq: {exc}", **common)

        if self._is_sdk_exception(exc, "NotFoundError"):
            return LLMModelNotFoundError(f"Groq model not found: {exc}", **common)

        if self._is_sdk_exception(exc, "BadRequestError", "UnprocessableEntityError"):
            return LLMValidationError(f"Groq rejected the request: {exc}", **common)

        if self._is_sdk_exception(exc, "APIResponseValidationError"):
            return LLMResponseFormatError(
                f"Groq returned an invalid response shape: {exc}",
                **common,
            )

        if self._is_sdk_exception(exc, "InternalServerError"):
            return LLMProviderError(f"Groq server error: {exc}", **common)

        if isinstance(exc, (ConnectionError, TimeoutError, OSError)):
            return LLMConnectionError(f"Network error reaching Groq: {exc}", **common)

        return exception_from_provider(
            _PROVIDER_NAME,
            self._default_model,
            message=f"Unexpected Groq error: {type(exc).__name__}: {exc}",
            provider_error_type=type(exc).__name__,
            request_id=request_id,
            cause=exc,
        )

    # ------------------------------------------------------------------
    # Dunder
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        return (
            f"GroqProvider("
            f"model={self._default_model!r}, "
            f"keys={len(self._api_keys)})"
        )


# ---------------------------------------------------------------------------
# Optional self-registration with the existing factory.
# ---------------------------------------------------------------------------

try:  # pragma: no cover - verified by the smoke test
    from llm.factory import LLMFactory

    if not LLMFactory.is_registered(_PROVIDER_NAME):
        LLMFactory.register_provider(_PROVIDER_NAME, GroqProvider)
except Exception:
    # Importing the adapter must not fail solely because the factory is not
    # available during unusual import ordering. Direct construction still works.
    pass


__all__: list[str] = ["GroqProvider"]
