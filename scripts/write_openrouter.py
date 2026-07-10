"""
Write openrouter.py -- temporary generator script.
Run: venv/Scripts/python.exe scripts/write_openrouter.py
"""
import pathlib

OUT = pathlib.Path(__file__).parent.parent / "llm" / "providers" / "openrouter.py"

CODE = """\
\"\"\"
llm/providers/openrouter.py
============================
Production-quality OpenRouter provider adapter for the LLM Runtime Layer.

This is the ONLY file in the project that may communicate with the
OpenRouter API.  No agent, tool, runtime component, or test should
reference OpenRouter endpoints or response shapes directly.

Design
------
``OpenRouterProvider`` subclasses :class:`~llm.base.BaseLLMProvider` and
implements all required provider methods.  All HTTP requests, responses,
and error handling are normalised at this boundary.  The rest of the
system sees only :class:`~llm.models.LLMResponse` and
:class:`~llm.exceptions.LLMError` subclasses.

OpenRouter exposes an OpenAI-compatible Chat Completions REST endpoint::

    POST https://openrouter.ai/api/v1/chat/completions

Because OpenRouter is a *routing* service (not a single-model provider)
it forwards requests to the underlying provider (e.g. Anthropic, Meta,
Mistral) and returns a normalised response.  The adapter treats every
response as an OpenAI-compatible JSON object.

API key resolution (priority order)
-------------------------------------
1. Explicit ``api_key`` constructor argument (tests / injection).
2. ``OPENROUTER_API_KEYS`` environment variable - comma-separated list.
   First non-empty key is used.
3. ``OPENROUTER_API_KEY`` environment variable - single key.

If no key is found a :class:`~llm.exceptions.LLMConfigurationError` is
raised during construction.  Keys are never logged.

Streaming
---------
Server-Sent Events (SSE) are consumed line-by-line from the response
body.  Each ``data: {...}`` line is deserialised and yielded as an
:class:`~llm.models.LLMResponse` chunk.

Dependency position::

    llm/exceptions.py
    llm/models.py
    llm/base.py
    llm/providers/openrouter.py  <- YOU ARE HERE
         ^
    llm/runtime.py
         ^
    agents/supervisor.py
\"\"\"

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, Iterator

# -- HTTP client (requests library) -----------------------------------------
try:  # pragma: no cover - exercised via mocks in the smoke test
    import requests as _requests
    from requests.exceptions import (
        ConnectionError as _ReqConnectionError,
        ReadTimeout as _ReqReadTimeout,
        Timeout as _ReqTimeout,
    )
    _REQUESTS_AVAILABLE = True
except Exception:  # pragma: no cover - allows import without optional dep
    _requests = None  # type: ignore[assignment]
    _ReqConnectionError = None  # type: ignore[assignment]
    _ReqReadTimeout = None  # type: ignore[assignment]
    _ReqTimeout = None  # type: ignore[assignment]
    _REQUESTS_AVAILABLE = False

# -- Internal imports --------------------------------------------------------
from llm.base import BaseLLMProvider
from llm.exceptions import (
    LLMAuthenticationError,
    LLMAuthorizationError,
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

_PROVIDER_NAME = "openrouter"
_DEFAULT_MODEL = "meta-llama/llama-3.3-70b-instruct"

_BASE_URL = "https://openrouter.ai/api/v1"
_CHAT_ENDPOINT = f"{_BASE_URL}/chat/completions"

# Default request timeout: (connect_timeout, read_timeout) in seconds
_DEFAULT_TIMEOUT: tuple[float, float] = (10.0, 60.0)

# OpenAI-compatible finish_reason string -> our FinishReason
_FINISH_REASON_MAP: dict[str | None, FinishReason] = {
    None: FinishReason.UNKNOWN,
    "stop": FinishReason.STOP,
    "length": FinishReason.MAX_TOKENS,
    "tool_calls": FinishReason.TOOL_CALL,
    "function_call": FinishReason.TOOL_CALL,
    "content_filter": FinishReason.SAFETY,
    "error": FinishReason.ERROR,
}

# ---------------------------------------------------------------------------
# Static ModelInfo catalogue
# ---------------------------------------------------------------------------

_OR_LLAMA_3_3_70B = ModelInfo(
    provider=_PROVIDER_NAME,
    model="meta-llama/llama-3.3-70b-instruct",
    display_name="Llama 3.3 70B Instruct",
    context_window=131_072,
    max_output_tokens=32_768,
    supports_streaming=True,
    supports_json=True,
    supports_tools=True,
    supports_vision=False,
    supports_embeddings=False,
    version="3.3",
)

_OR_LLAMA_3_1_8B = ModelInfo(
    provider=_PROVIDER_NAME,
    model="meta-llama/llama-3.1-8b-instruct",
    display_name="Llama 3.1 8B Instruct",
    context_window=131_072,
    max_output_tokens=8_192,
    supports_streaming=True,
    supports_json=True,
    supports_tools=True,
    supports_vision=False,
    supports_embeddings=False,
    version="3.1",
)

_OR_MISTRAL_7B = ModelInfo(
    provider=_PROVIDER_NAME,
    model="mistralai/mistral-7b-instruct",
    display_name="Mistral 7B Instruct",
    context_window=32_768,
    max_output_tokens=8_192,
    supports_streaming=True,
    supports_json=True,
    supports_tools=False,
    supports_vision=False,
    supports_embeddings=False,
    version=None,
)

_OR_MIXTRAL_8X7B = ModelInfo(
    provider=_PROVIDER_NAME,
    model="mistralai/mixtral-8x7b-instruct",
    display_name="Mixtral 8x7B Instruct",
    context_window=32_768,
    max_output_tokens=8_192,
    supports_streaming=True,
    supports_json=True,
    supports_tools=True,
    supports_vision=False,
    supports_embeddings=False,
    version=None,
)

_OR_CLAUDE_3_HAIKU = ModelInfo(
    provider=_PROVIDER_NAME,
    model="anthropic/claude-3-haiku",
    display_name="Claude 3 Haiku",
    context_window=200_000,
    max_output_tokens=4_096,
    supports_streaming=True,
    supports_json=True,
    supports_tools=True,
    supports_vision=True,
    supports_embeddings=False,
    version="3",
)

_OR_CLAUDE_3_OPUS = ModelInfo(
    provider=_PROVIDER_NAME,
    model="anthropic/claude-3-opus",
    display_name="Claude 3 Opus",
    context_window=200_000,
    max_output_tokens=4_096,
    supports_streaming=True,
    supports_json=True,
    supports_tools=True,
    supports_vision=True,
    supports_embeddings=False,
    version="3",
)

_OR_GPT4O_MINI = ModelInfo(
    provider=_PROVIDER_NAME,
    model="openai/gpt-4o-mini",
    display_name="GPT-4o Mini",
    context_window=128_000,
    max_output_tokens=16_384,
    supports_streaming=True,
    supports_json=True,
    supports_tools=True,
    supports_vision=True,
    supports_embeddings=False,
    version="4o",
)

_OR_GEMMA2_9B = ModelInfo(
    provider=_PROVIDER_NAME,
    model="google/gemma-2-9b-it",
    display_name="Gemma 2 9B IT",
    context_window=8_192,
    max_output_tokens=8_192,
    supports_streaming=True,
    supports_json=True,
    supports_tools=False,
    supports_vision=False,
    supports_embeddings=False,
    version="2",
)

# Fallback for unknown / unrecognised model names
_GENERIC_OR_INFO_TEMPLATE = dict(
    provider=_PROVIDER_NAME,
    display_name="OpenRouter Model",
    context_window=8_192,
    max_output_tokens=4_096,
    supports_streaming=True,
    supports_json=True,
    supports_tools=False,
    supports_vision=False,
    supports_embeddings=False,
)

_KNOWN_MODELS: dict[str, ModelInfo] = {
    "meta-llama/llama-3.3-70b-instruct":   _OR_LLAMA_3_3_70B,
    "meta-llama/llama-3.1-8b-instruct":    _OR_LLAMA_3_1_8B,
    "mistralai/mistral-7b-instruct":        _OR_MISTRAL_7B,
    "mistralai/mixtral-8x7b-instruct":      _OR_MIXTRAL_8X7B,
    "anthropic/claude-3-haiku":             _OR_CLAUDE_3_HAIKU,
    "anthropic/claude-3-opus":              _OR_CLAUDE_3_OPUS,
    "openai/gpt-4o-mini":                   _OR_GPT4O_MINI,
    "google/gemma-2-9b-it":                 _OR_GEMMA2_9B,
}


# ---------------------------------------------------------------------------
# Small response-shape helpers
# ---------------------------------------------------------------------------


def _get_value(obj: object, name: str, default: Any = None) -> Any:
    \"\"\"Return obj[name] (dict) or obj.name (object) safely.\"\"\"
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _first_choice(resp: object) -> object | None:
    \"\"\"Return the first element of resp['choices'], or None.\"\"\"
    choices = _get_value(resp, "choices")
    if choices:
        return choices[0]
    return None


# ---------------------------------------------------------------------------
# OpenRouterProvider
# ---------------------------------------------------------------------------


class OpenRouterProvider(BaseLLMProvider):
    \"\"\"Production OpenRouter Chat Completions provider adapter.

    Converts :class:`~llm.models.LLMRequest` objects into OpenRouter
    (OpenAI-compatible) Chat Completions HTTP calls and normalises the
    responses into immutable :class:`~llm.models.LLMResponse` objects.
    No HTTP response objects or OpenRouter-specific data structures
    ever escape this class.

    Parameters
    ----------
    model:
        OpenRouter model identifier.  Defaults to
        ``"meta-llama/llama-3.3-70b-instruct"``.
    generation_config:
        Default :class:`~llm.models.GenerationConfig`.
    prompt_manager:
        Optional shared :class:`~llm.prompt_manager.PromptManager`.
    api_key:
        Explicit API key for tests / injection.  When ``None``, the key
        is resolved from ``OPENROUTER_API_KEYS`` or ``OPENROUTER_API_KEY``
        environment variables.
    timeout:
        (connect_timeout, read_timeout) in seconds.  Defaults to
        (10.0, 60.0).

    Raises
    ------
    LLMConfigurationError
        When the ``requests`` library is not installed, or when no API
        key can be found.
    \"\"\"

    def __init__(
        self,
        model: str = _DEFAULT_MODEL,
        generation_config: GenerationConfig | None = None,
        prompt_manager: PromptManager | None = None,
        api_key: str | None = None,
        timeout: tuple[float, float] = _DEFAULT_TIMEOUT,
    ) -> None:
        super().__init__(
            provider_name=_PROVIDER_NAME,
            default_model=model,
            default_config=generation_config,
            prompt_manager=prompt_manager,
        )

        if not _REQUESTS_AVAILABLE:
            raise LLMConfigurationError(
                "The 'requests' library is required for OpenRouterProvider. "
                "Install it with: pip install requests",
                provider=_PROVIDER_NAME,
                model=model,
            )

        resolved_key = self._resolve_api_key(api_key)
        self._api_keys: tuple[str, ...] = self._load_all_keys(api_key)
        self._active_key_index: int = 0
        self._api_key: str = resolved_key
        self._timeout: tuple[float, float] = timeout
        self._initialised: bool = True

        logger.debug(
            "OpenRouterProvider initialised: model=%s keys_available=%d",
            model,
            len(self._api_keys),
        )

    # ------------------------------------------------------------------
    # Abstract method implementations
    # ------------------------------------------------------------------

    def generate(self, request: LLMRequest) -> LLMResponse:
        \"\"\"Generate a text response for the given request.

        Parameters
        ----------
        request:
            Provider-independent request.

        Returns
        -------
        LLMResponse
            Normalised response - never contains HTTP response objects.

        Raises
        ------
        LLMError
            Any LLM layer exception.  Never raises ``requests`` exceptions.
        \"\"\"
        logger.debug(
            "OpenRouterProvider.generate: model=%s request_id=%s",
            self._default_model, request.request_id,
        )
        t_start = time.perf_counter()
        try:
            payload = self._build_payload(request, stream=False)
            http_resp = self._post(payload, stream=False)
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            data = self._parse_json_response(http_resp, request.request_id)
            result = self._build_response(data, request, elapsed_ms)
            logger.info(
                "OpenRouterProvider.generate: model=%s request_id=%s "
                "finish=%s tokens=%d latency_ms=%.1f",
                self._default_model, request.request_id,
                result.finish_reason.value, result.usage.total_tokens, elapsed_ms,
            )
            return result
        except LLMError:
            raise
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            logger.error(
                "OpenRouterProvider.generate error: model=%s request_id=%s "
                "error=%s latency_ms=%.1f",
                self._default_model, request.request_id,
                type(exc).__name__, elapsed_ms,
            )
            raise self._map_exception(exc, request.request_id) from exc

    def generate_json(self, request: LLMRequest) -> LLMResponse:
        \"\"\"Generate a JSON-mode response via OpenRouter's response_format.

        Does NOT parse the JSON.  LLMResponse.text is the raw JSON string.
        Callers are responsible for deserialisation.

        Parameters
        ----------
        request:
            Provider-independent request.

        Returns
        -------
        LLMResponse
            Response whose text field contains raw JSON.

        Raises
        ------
        LLMUnsupportedFeatureError
            When the model does not support JSON mode.
        LLMError
        \"\"\"
        logger.debug(
            "OpenRouterProvider.generate_json: model=%s request_id=%s",
            self._default_model, request.request_id,
        )
        if not self.supports_json():
            raise LLMUnsupportedFeatureError(
                f"OpenRouter model '{self._default_model}' does not support "
                "JSON mode.",
                provider=_PROVIDER_NAME,
                model=self._default_model,
                request_id=request.request_id,
            )

        t_start = time.perf_counter()
        try:
            payload = self._build_payload(request, stream=False, force_json=True)
            http_resp = self._post(payload, stream=False)
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            data = self._parse_json_response(http_resp, request.request_id)
            result = self._build_response(data, request, elapsed_ms)
            logger.info(
                "OpenRouterProvider.generate_json: model=%s request_id=%s "
                "finish=%s tokens=%d latency_ms=%.1f",
                self._default_model, request.request_id,
                result.finish_reason.value, result.usage.total_tokens, elapsed_ms,
            )
            return result
        except LLMError:
            raise
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            logger.error(
                "OpenRouterProvider.generate_json error: model=%s request_id=%s "
                "error=%s latency_ms=%.1f",
                self._default_model, request.request_id,
                type(exc).__name__, elapsed_ms,
            )
            raise self._map_exception(exc, request.request_id) from exc

    def stream(self, request: LLMRequest) -> Iterator[LLMResponse]:
        \"\"\"Stream response chunks as they are generated (SSE).

        Each yielded LLMResponse represents a partial token chunk.

        Parameters
        ----------
        request:
            Provider-independent request.

        Yields
        ------
        LLMResponse
            Partial response chunks.

        Raises
        ------
        LLMUnsupportedFeatureError
            When the model does not support streaming.
        LLMError
        \"\"\"
        logger.debug(
            "OpenRouterProvider.stream: model=%s request_id=%s",
            self._default_model, request.request_id,
        )
        if not self.supports_streaming():
            raise LLMUnsupportedFeatureError(
                f"OpenRouter model '{self._default_model}' does not support "
                "streaming.",
                provider=_PROVIDER_NAME,
                model=self._default_model,
                request_id=request.request_id,
            )

        t_start = time.perf_counter()
        try:
            payload = self._build_payload(request, stream=True)
            http_resp = self._post(payload, stream=True)
            self._raise_for_http_error(http_resp, request.request_id)
            for chunk in self._iter_sse_chunks(http_resp):
                elapsed_ms = (time.perf_counter() - t_start) * 1000
                yield self._build_stream_response(chunk, request, elapsed_ms)
        except LLMError:
            raise
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            logger.error(
                "OpenRouterProvider.stream error: model=%s request_id=%s "
                "error=%s latency_ms=%.1f",
                self._default_model, request.request_id,
                type(exc).__name__, elapsed_ms,
            )
            raise self._map_exception(exc, request.request_id) from exc

    def health(self) -> bool:
        \"\"\"Return True when the provider was successfully initialised.

        Uses the cached initialisation flag - no network call.

        Returns
        -------
        bool
        \"\"\"
        return self._initialised

    def model_info(self) -> ModelInfo:
        \"\"\"Return static metadata for the configured model.

        No network call.  Uses the class-level _KNOWN_MODELS lookup
        with a fallback generic ModelInfo for unknown model names.

        Returns
        -------
        ModelInfo
        \"\"\"
        if self._default_model in _KNOWN_MODELS:
            return _KNOWN_MODELS[self._default_model]
        return ModelInfo(
            model=self._default_model,
            version=None,
            **_GENERIC_OR_INFO_TEMPLATE,  # type: ignore[arg-type]
        )

    # ------------------------------------------------------------------
    # Private helpers -- API key management
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve_api_key(explicit_key: str | None) -> str:
        \"\"\"Return the API key to use, raising on failure.

        Priority: explicit_key -> OPENROUTER_API_KEYS (first) ->
        OPENROUTER_API_KEY.

        Raises
        ------
        LLMConfigurationError
            When no key is available.
        \"\"\"
        if explicit_key:
            return explicit_key.strip()

        multi = os.environ.get("OPENROUTER_API_KEYS", "").strip()
        if multi:
            first = multi.split(",")[0].strip()
            if first:
                return first

        single = os.environ.get("OPENROUTER_API_KEY", "").strip()
        if single:
            return single

        raise LLMConfigurationError(
            "No OpenRouter API key found. Set OPENROUTER_API_KEY or "
            "OPENROUTER_API_KEYS environment variable.",
            provider=_PROVIDER_NAME,
        )

    @staticmethod
    def _load_all_keys(explicit_key: str | None) -> tuple[str, ...]:
        \"\"\"Return an immutable tuple of all available API keys.

        Used for future multi-key / pool support.
        \"\"\"
        if explicit_key:
            return (explicit_key.strip(),)

        multi = os.environ.get("OPENROUTER_API_KEYS", "").strip()
        if multi:
            keys = tuple(k.strip() for k in multi.split(",") if k.strip())
            if keys:
                return keys

        single = os.environ.get("OPENROUTER_API_KEY", "").strip()
        if single:
            return (single,)

        return ()

    # ------------------------------------------------------------------
    # Private helpers -- request building
    # ------------------------------------------------------------------

    def _build_headers(self) -> dict[str, str]:
        \"\"\"Build the HTTP headers for an OpenRouter API request.\"\"\"
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/project-1-agentic-yash",
            "X-Title": "Enterprise SAP AI Copilot",
        }

    def _build_payload(
        self,
        request: LLMRequest,
        *,
        stream: bool = False,
        force_json: bool = False,
    ) -> dict[str, Any]:
        \"\"\"Convert an LLMRequest into an OpenRouter JSON payload.

        Parameters
        ----------
        request:
            Provider-independent request object.
        stream:
            Whether to activate SSE streaming.
        force_json:
            When True, add response_format={"type": "json_object"}
            regardless of request.generation_config.response_format.
        \"\"\"
        config = request.generation_config
        messages = self._build_messages(request)

        payload: dict[str, Any] = {
            "model": self._default_model,
            "messages": messages,
            "temperature": config.temperature,
            "n": config.candidate_count,
            "stream": stream,
        }

        if config.top_p is not None:
            payload["top_p"] = config.top_p
        if config.max_output_tokens is not None:
            payload["max_tokens"] = config.max_output_tokens
        if config.stop_sequences:
            payload["stop"] = list(config.stop_sequences)
        if config.seed is not None:
            payload["seed"] = config.seed

        if force_json or config.response_format in (
            ResponseFormat.JSON,
            ResponseFormat.STRUCTURED,
        ):
            payload["response_format"] = {"type": "json_object"}

        if stream:
            # Request token usage in the final streaming chunk
            payload["stream_options"] = {"include_usage": True}

        return payload

    @staticmethod
    def _build_messages(request: LLMRequest) -> list[dict[str, str]]:
        \"\"\"Build OpenAI-compatible chat messages from an LLMRequest.\"\"\"
        messages: list[dict[str, str]] = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        messages.append({"role": "user", "content": request.user_prompt})
        return messages

    # ------------------------------------------------------------------
    # Private helpers -- HTTP execution
    # ------------------------------------------------------------------

    def _post(self, payload: dict[str, Any], *, stream: bool) -> Any:
        \"\"\"Execute the POST request and return the requests.Response.\"\"\"
        response = _requests.post(
            _CHAT_ENDPOINT,
            headers=self._build_headers(),
            json=payload,
            timeout=self._timeout,
            stream=stream,
        )
        return response

    def _raise_for_http_error(
        self,
        http_resp: Any,
        request_id: str | None = None,
    ) -> None:
        \"\"\"Raise the appropriate LLMError for a non-2xx HTTP response.

        Parameters
        ----------
        http_resp:
            A requests.Response object.
        request_id:
            The originating request identifier for error context.

        Raises
        ------
        LLMError subclass matching the HTTP status code.
        \"\"\"
        status = getattr(http_resp, "status_code", None)
        if status is None or status < 400:
            return

        # Attempt to extract error detail from the JSON body
        error_body: dict[str, Any] = {}
        try:
            error_body = http_resp.json()
        except Exception:
            pass

        error_info = error_body.get("error", {}) if isinstance(error_body, dict) else {}
        error_message = (
            error_info.get("message", "")
            if isinstance(error_info, dict)
            else str(error_info)
        )
        error_code = (
            str(error_info.get("code", ""))
            if isinstance(error_info, dict)
            else None
        )
        raw_text = getattr(http_resp, "text", "")
        message = (
            f"OpenRouter request failed (HTTP {status}): "
            f"{error_message or raw_text[:200]}"
        )

        raise exception_from_status(
            status,
            message,
            provider=_PROVIDER_NAME,
            model=self._default_model,
            request_id=request_id,
            error_code=error_code or None,
            details=error_body if error_body else None,
        )

    def _parse_json_response(
        self,
        http_resp: Any,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        \"\"\"Parse a non-streaming HTTP response body as JSON.

        Raises
        ------
        LLMError
        \"\"\"
        self._raise_for_http_error(http_resp, request_id)
        try:
            return http_resp.json()
        except Exception as exc:
            raise LLMResponseFormatError(
                f"OpenRouter returned non-JSON response: {exc}",
                provider=_PROVIDER_NAME,
                model=self._default_model,
                request_id=request_id,
                cause=exc,
            ) from exc

    # ------------------------------------------------------------------
    # Private helpers -- response building
    # ------------------------------------------------------------------

    def _build_response(
        self,
        data: dict[str, Any],
        request: LLMRequest,
        elapsed_ms: float,
    ) -> LLMResponse:
        \"\"\"Normalise a parsed OpenRouter JSON body into an LLMResponse.

        Parameters
        ----------
        data:
            Parsed JSON response body (OpenAI Chat Completions shape).
        request:
            The originating LLMRequest.
        elapsed_ms:
            Wall-clock time since the request was dispatched.
        \"\"\"
        choice = _first_choice(data)
        text: str | None = None
        if choice is not None:
            message = _get_value(choice, "message")
            if message is not None:
                text = _get_value(message, "content")

        finish_reason = self._extract_finish_reason(data)
        usage = self._extract_usage(data)

        return LLMResponse(
            text=text,
            provider=_PROVIDER_NAME,
            model=self._default_model,
            finish_reason=finish_reason,
            usage=usage,
            latency_ms=elapsed_ms,
            request_id=request.request_id,
            raw=data,
        )

    def _build_stream_response(
        self,
        chunk: dict[str, Any],
        request: LLMRequest,
        elapsed_ms: float,
    ) -> LLMResponse:
        \"\"\"Normalise one SSE chunk into an LLMResponse.

        Parameters
        ----------
        chunk:
            Parsed JSON object from one SSE ``data:`` line.
        request:
            The originating LLMRequest.
        elapsed_ms:
            Wall-clock time since the stream was opened.
        \"\"\"
        choice = _first_choice(chunk)
        text: str | None = None
        if choice is not None:
            delta = _get_value(choice, "delta")
            if delta is not None:
                text = _get_value(delta, "content")

        finish_reason = self._extract_finish_reason(chunk)
        usage = self._extract_usage(chunk)

        return LLMResponse(
            text=text,
            provider=_PROVIDER_NAME,
            model=self._default_model,
            finish_reason=finish_reason,
            usage=usage,
            latency_ms=elapsed_ms,
            request_id=request.request_id,
            raw=chunk,
        )

    @staticmethod
    def _extract_finish_reason(data: object) -> FinishReason:
        \"\"\"Map an OpenRouter finish_reason string to FinishReason.\"\"\"
        choice = _first_choice(data)
        if choice is None:
            return FinishReason.UNKNOWN
        raw = _get_value(choice, "finish_reason")
        return _FINISH_REASON_MAP.get(raw, FinishReason.UNKNOWN)

    @staticmethod
    def _extract_usage(data: object) -> TokenUsage:
        \"\"\"Extract token usage from an OpenRouter response or stream chunk.\"\"\"
        usage = _get_value(data, "usage")
        if usage is None:
            return TokenUsage()
        return TokenUsage(
            prompt_tokens=_get_value(usage, "prompt_tokens", 0) or 0,
            completion_tokens=_get_value(usage, "completion_tokens", 0) or 0,
            total_tokens=_get_value(usage, "total_tokens", 0) or 0,
        )

    # ------------------------------------------------------------------
    # Private helpers -- SSE streaming
    # ------------------------------------------------------------------

    def _iter_sse_chunks(self, http_resp: Any) -> Iterator[dict[str, Any]]:
        \"\"\"Iterate over Server-Sent Event chunks in the HTTP response.

        Yields parsed JSON objects for each ``data: {...}`` SSE line.
        Skips the ``data: [DONE]`` sentinel and malformed lines.

        Parameters
        ----------
        http_resp:
            A streaming requests.Response object.

        Yields
        ------
        dict
            Parsed chunk JSON.
        \"\"\"
        for raw_line in http_resp.iter_lines():
            if not raw_line:
                continue
            # raw_line may be bytes or str depending on the requests version
            if isinstance(raw_line, bytes):
                line = raw_line.decode("utf-8", errors="replace")
            else:
                line = raw_line

            if not line.startswith("data:"):
                continue

            payload_str = line[len("data:"):].strip()
            if payload_str == "[DONE]":
                break

            try:
                chunk = json.loads(payload_str)
            except json.JSONDecodeError:
                continue  # skip malformed SSE lines

            yield chunk

    # ------------------------------------------------------------------
    # Private helpers -- exception mapping
    # ------------------------------------------------------------------

    def _map_exception(
        self,
        exc: Exception,
        request_id: str | None = None,
    ) -> LLMError:
        \"\"\"Convert any exception into an LLM layer exception.

        Parameters
        ----------
        exc:
            The raw exception from the HTTP layer or JSON parser.
        request_id:
            The request identifier for correlation.

        Returns
        -------
        LLMError subclass
        \"\"\"
        common = dict(
            provider=_PROVIDER_NAME,
            model=self._default_model,
            request_id=request_id,
            cause=exc,
        )

        # Already an LLMError -- return it directly (prevents double-wrapping)
        if isinstance(exc, LLMError):
            return exc

        # -- requests timeout exceptions -----------------------------------
        if _REQUESTS_AVAILABLE and _ReqTimeout is not None:
            if isinstance(exc, _ReqTimeout):
                return LLMTimeoutError(
                    f"OpenRouter request timed out: {exc}", **common
                )

        # -- requests connection errors -------------------------------------
        if _REQUESTS_AVAILABLE and _ReqConnectionError is not None:
            if isinstance(exc, _ReqConnectionError):
                return LLMConnectionError(
                    f"Network error reaching OpenRouter: {exc}", **common
                )

        # -- stdlib network errors -----------------------------------------
        if isinstance(exc, TimeoutError):
            return LLMTimeoutError(
                f"OpenRouter request timed out: {exc}", **common
            )

        if isinstance(exc, (ConnectionError, OSError)):
            return LLMConnectionError(
                f"Network error reaching OpenRouter: {exc}", **common
            )

        # -- JSON / response format problems --------------------------------
        if isinstance(exc, (json.JSONDecodeError, ValueError, KeyError)):
            return LLMResponseFormatError(
                f"OpenRouter returned an unparseable response: {exc}", **common
            )

        # -- Fallback -------------------------------------------------------
        return exception_from_provider(
            _PROVIDER_NAME,
            self._default_model,
            message=f"Unexpected OpenRouter error: {type(exc).__name__}: {exc}",
            provider_error_type=type(exc).__name__,
            request_id=request_id,
            cause=exc,
        )

    # ------------------------------------------------------------------
    # Dunder
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        return (
            f"OpenRouterProvider("
            f"model={self._default_model!r}, "
            f"keys={len(self._api_keys)})"
        )


# ---------------------------------------------------------------------------
# Optional self-registration with the existing factory.
# ---------------------------------------------------------------------------

try:  # pragma: no cover - verified by the smoke test
    from llm.factory import LLMFactory

    if not LLMFactory.is_registered(_PROVIDER_NAME):
        LLMFactory.register_provider(_PROVIDER_NAME, OpenRouterProvider)
except Exception:
    # Importing the adapter must not fail solely because the factory is not
    # available during unusual import ordering. Direct construction still works.
    pass


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------

__all__: list[str] = ["OpenRouterProvider"]
"""

OUT.write_text(CODE, encoding="utf-8")
print(f"Written {len(CODE)} bytes to {OUT}")
