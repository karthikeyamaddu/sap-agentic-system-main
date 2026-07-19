"""
llm/providers/gemini.py
=======================
Production-quality Gemini provider adapter for the LLM Runtime Layer.

This is the ONLY file in the entire project that may import
``google.generativeai``.  No other module — agents, tools, runtime,
or tests — should ever import the Gemini SDK directly.

Design
------
``GeminiProvider`` subclasses :class:`~llm.base.BaseLLMProvider` and
implements all five abstract methods.  All SDK types, SDK exceptions,
and SDK response objects are fully normalised before leaving this file.
The rest of the system exclusively consumes
:class:`~llm.models.LLMResponse` and :class:`~llm.exceptions.LLMError`
subclasses.

API key resolution (priority order)
-------------------------------------
1. ``GEMINI_API_KEYS`` environment variable — comma-separated list of
   keys.  The first valid key is selected.
2. ``GEMINI_API_KEY`` environment variable — single key.
3. Explicit ``api_key`` constructor argument (for testing / injection).

If no key is found a :class:`~llm.exceptions.LLMConfigurationError` is
raised during construction.  Keys are never logged.

Future-compatibility notes
---------------------------
- The selected API key and model are encapsulated in private attributes.
  A future ``GeminiKeyManager`` or ``GeminiClientPool`` can replace
  ``self._client`` without changing any public method signatures.
- ``model_info()`` returns a cached class-level ``ModelInfo`` constant —
  no network call.  A future ``_discover_model_info()`` can override
  this without touching ``generate()``.

Dependency position::

    llm/exceptions.py
    llm/models.py
    llm/base.py
    llm/providers/gemini.py  ← YOU ARE HERE
         ↑
    llm/runtime.py
         ↑
    agents/supervisor.py
"""

from __future__ import annotations

import logging
import os
import time
from types import SimpleNamespace
from typing import Iterator

# ── Gemini SDK (only import site) ──────────────────────────────────────────
try:  # pragma: no cover - exercised through mocks in verification scripts
    import google.generativeai as genai
    from google.api_core import exceptions as _gapi_exc
    from google.generativeai import protos as _protos
    from google.generativeai.types import (
        BlockedPromptException as _BlockedPromptException,
        BrokenResponseError as _BrokenResponseError,
        StopCandidateException as _StopCandidateException,
    )
    _GEMINI_SDK_AVAILABLE = True
except Exception:  # pragma: no cover - allows import without optional SDK
    genai = None  # type: ignore[assignment]
    _protos = None  # type: ignore[assignment]

    class _BlockedPromptException(Exception):
        pass

    class _BrokenResponseError(Exception):
        pass

    class _StopCandidateException(Exception):
        pass

    _gapi_exc = SimpleNamespace(
        Unauthenticated=type("Unauthenticated", (Exception,), {}),
        Unauthorized=type("Unauthorized", (Exception,), {}),
        PermissionDenied=type("PermissionDenied", (Exception,), {}),
        Forbidden=type("Forbidden", (Exception,), {}),
        ResourceExhausted=type("ResourceExhausted", (Exception,), {}),
        TooManyRequests=type("TooManyRequests", (Exception,), {}),
        DeadlineExceeded=type("DeadlineExceeded", (Exception,), {}),
        NotFound=type("NotFound", (Exception,), {}),
        InvalidArgument=type("InvalidArgument", (Exception,), {}),
        BadRequest=type("BadRequest", (Exception,), {}),
        ServiceUnavailable=type("ServiceUnavailable", (Exception,), {}),
        InternalServerError=type("InternalServerError", (Exception,), {}),
        BadGateway=type("BadGateway", (Exception,), {}),
        GatewayTimeout=type("GatewayTimeout", (Exception,), {}),
        ServerError=type("ServerError", (Exception,), {}),
        RetryError=type("RetryError", (Exception,), {}),
    )
    _GEMINI_SDK_AVAILABLE = False

# ── Internal imports ────────────────────────────────────────────────────────
from llm.base import BaseLLMProvider
from llm.exceptions import (
    LLMAuthenticationError,
    LLMAuthorizationError,
    LLMConfigurationError,
    LLMConnectionError,
    LLMProviderError,
    LLMRateLimitError,
    LLMResponseFormatError,
    LLMTimeoutError,
    LLMUnsupportedFeatureError,
    LLMValidationError,
    exception_from_provider,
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

_PROVIDER_NAME = "gemini"
_DEFAULT_MODEL  = "gemini-2.5-flash"

# MIME type used when JSON output is requested
_JSON_MIME_TYPE  = "application/json"
_TEXT_MIME_TYPE  = "text/plain"
_REQUEST_TIMEOUT_SECONDS = 120

# Mapping: Gemini FinishReason proto value → our FinishReason
_FINISH_REASON_MAP: dict[int, FinishReason] = {
    # 0 = FINISH_REASON_UNSPECIFIED → UNKNOWN
    0: FinishReason.UNKNOWN,
    # 1 = STOP
    1: FinishReason.STOP,
    # 2 = MAX_TOKENS
    2: FinishReason.MAX_TOKENS,
    # 3 = SAFETY
    3: FinishReason.SAFETY,
    # 4 = RECITATION → treat as STOP (content was fine, just cited)
    4: FinishReason.STOP,
    # 5 = LANGUAGE → treat as STOP
    5: FinishReason.STOP,
    # 6 = OTHER
    6: FinishReason.UNKNOWN,
    # 7 = BLOCKLIST → SAFETY
    7: FinishReason.SAFETY,
    # 8 = PROHIBITED_CONTENT → SAFETY
    8: FinishReason.SAFETY,
    # 9 = SPII → SAFETY
    9: FinishReason.SAFETY,
    # 10 = MALFORMED_FUNCTION_CALL → ERROR
    10: FinishReason.ERROR,
    # 11 = IMAGE_SAFETY → SAFETY
    11: FinishReason.SAFETY,
}

# Static ModelInfo — no network call required
_GEMINI_2_5_FLASH_INFO = ModelInfo(
    provider=_PROVIDER_NAME,
    model="gemini-2.5-flash",
    display_name="Gemini 2.5 Flash",
    context_window=1_048_576,
    max_output_tokens=8192,
    supports_streaming=True,
    supports_json=True,
    supports_tools=True,
    supports_vision=True,
    supports_embeddings=False,
    version="2.5",
)

_GEMINI_1_5_PRO_INFO = ModelInfo(
    provider=_PROVIDER_NAME,
    model="gemini-1.5-pro",
    display_name="Gemini 1.5 Pro",
    context_window=2_097_152,
    max_output_tokens=8192,
    supports_streaming=True,
    supports_json=True,
    supports_tools=True,
    supports_vision=True,
    supports_embeddings=False,
    version="1.5",
)

_GEMINI_1_5_FLASH_INFO = ModelInfo(
    provider=_PROVIDER_NAME,
    model="gemini-1.5-flash",
    display_name="Gemini 1.5 Flash",
    context_window=1_048_576,
    max_output_tokens=8192,
    supports_streaming=True,
    supports_json=True,
    supports_tools=True,
    supports_vision=True,
    supports_embeddings=False,
    version="1.5",
)

# Fallback for unknown model names
_GENERIC_GEMINI_INFO_TEMPLATE = dict(
    provider=_PROVIDER_NAME,
    display_name="Gemini Model",
    context_window=1_048_576,
    max_output_tokens=8192,
    supports_streaming=True,
    supports_json=True,
    supports_tools=True,
    supports_vision=True,
    supports_embeddings=False,
)

_KNOWN_MODELS: dict[str, ModelInfo] = {
    "gemini-2.5-flash":             _GEMINI_2_5_FLASH_INFO,
    "models/gemini-2.5-flash":      _GEMINI_2_5_FLASH_INFO,
    "gemini-1.5-pro":               _GEMINI_1_5_PRO_INFO,
    "models/gemini-1.5-pro":        _GEMINI_1_5_PRO_INFO,
    "gemini-1.5-pro-latest":        _GEMINI_1_5_PRO_INFO,
    "gemini-1.5-flash":             _GEMINI_1_5_FLASH_INFO,
    "models/gemini-1.5-flash":      _GEMINI_1_5_FLASH_INFO,
    "gemini-1.5-flash-latest":      _GEMINI_1_5_FLASH_INFO,
}


# ---------------------------------------------------------------------------
# GeminiProvider
# ---------------------------------------------------------------------------


class GeminiProvider(BaseLLMProvider):
    """Production Gemini provider adapter.

    Converts between :class:`~llm.models.LLMRequest` /
    :class:`~llm.models.LLMResponse` and the ``google-generativeai``
    SDK.  No SDK types or exceptions escape this class.

    Parameters
    ----------
    model:
        Gemini model identifier.  Defaults to ``"gemini-2.5-flash"``.
    generation_config:
        Default :class:`~llm.models.GenerationConfig` applied when the
        request does not supply its own.
    prompt_manager:
        Optional shared :class:`~llm.prompt_manager.PromptManager`.
    api_key:
        Explicit API key for testing / injection.  When ``None``, the
        key is resolved from environment variables
        ``GEMINI_API_KEYS`` or ``GEMINI_API_KEY``.

    Raises
    ------
    LLMConfigurationError
        When no API key is available.
    """

    def __init__(
        self,
        model: str = _DEFAULT_MODEL,
        generation_config: GenerationConfig | None = None,
        prompt_manager: PromptManager | None = None,
        api_key: str | None = None,
    ) -> None:
        if not _GEMINI_SDK_AVAILABLE and genai is None:
            raise LLMConfigurationError(
                "Gemini SDK is not installed. Install the 'google-generativeai' package.",
                provider=_PROVIDER_NAME,
                model=model,
            )

        super().__init__(
            provider_name=_PROVIDER_NAME,
            default_model=model,
            default_config=generation_config,
            prompt_manager=prompt_manager,
        )

        # Resolve API key — never log or expose the value
        resolved_key = self._resolve_api_key(api_key)

        # Store all available keys in an immutable tuple for future
        # multi-key support.  Only the first is used today.
        self._api_keys: tuple[str, ...] = self._load_all_keys(api_key)
        self._active_key_index: int = 0

        # Initialise the SDK client once (using REST transport to bypass gRPC firewall issues)
        genai.configure(api_key=resolved_key, transport="rest")
        self._client: genai.GenerativeModel = genai.GenerativeModel(
            model_name=model,
        )

        # Cache health state — avoids network call on every health()
        self._initialised: bool = True

        logger.debug(
            "GeminiProvider initialised: model=%s keys_available=%d",
            model,
            len(self._api_keys),
        )

    # ------------------------------------------------------------------
    # Abstract method implementations
    # ------------------------------------------------------------------

    def generate(self, request: LLMRequest) -> LLMResponse:
        """Generate a text response for the given request.

        Parameters
        ----------
        request:
            Provider-independent request.

        Returns
        -------
        LLMResponse
            Normalised response — never contains SDK objects.

        Raises
        ------
        LLMError
            Any LLM layer exception.  Never raises SDK exceptions.
        """
        logger.debug(
            "GeminiProvider.generate: model=%s request_id=%s",
            self._default_model, request.request_id,
        )
        t_start = time.perf_counter()
        try:
            sdk_config = self._build_sdk_config(request.generation_config)
            contents   = self._build_contents(request)
            sdk_resp   = self._client.generate_content(
                contents=contents,
                generation_config=sdk_config,
                request_options={"timeout": _REQUEST_TIMEOUT_SECONDS},
            )
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            result = self._build_response(sdk_resp, request, elapsed_ms)
            self.track_usage(result.usage, elapsed_ms)
            logger.info(
                "GeminiProvider.generate: model=%s request_id=%s "
                "finish=%s tokens=%d latency_ms=%.1f",
                self._default_model, request.request_id,
                result.finish_reason.value, result.usage.total_tokens, elapsed_ms,
            )
            return result
        except (LLMAuthenticationError, LLMAuthorizationError,
                LLMRateLimitError, LLMTimeoutError, LLMConnectionError,
                LLMProviderError, LLMValidationError,
                LLMResponseFormatError, LLMUnsupportedFeatureError) as exc:
            raise
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            logger.error(
                "GeminiProvider.generate error: model=%s request_id=%s "
                "error=%s latency_ms=%.1f",
                self._default_model, request.request_id,
                type(exc).__name__, elapsed_ms,
            )
            raise self._map_exception(exc, request.request_id) from exc

    def generate_json(self, request: LLMRequest) -> LLMResponse:
        """Generate a JSON-mode response using Gemini's native JSON output.

        Does NOT parse the JSON — ``LLMResponse.text`` contains the raw
        JSON string.  Callers are responsible for deserialisation.

        Parameters
        ----------
        request:
            Provider-independent request.

        Returns
        -------
        LLMResponse
            Response whose ``text`` field is a raw JSON string.

        Raises
        ------
        LLMUnsupportedFeatureError
            When the model does not support JSON mode.
        LLMError
        """
        logger.debug(
            "GeminiProvider.generate_json: model=%s request_id=%s",
            self._default_model, request.request_id,
        )
        t_start = time.perf_counter()
        try:
            # Override response_mime_type to request JSON output
            sdk_config = self._build_sdk_config(
                request.generation_config,
                force_json=True,
            )
            contents = self._build_contents(request)
            sdk_resp = self._client.generate_content(
                contents=contents,
                generation_config=sdk_config,
                request_options={"timeout": _REQUEST_TIMEOUT_SECONDS},
            )
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            result = self._build_response(sdk_resp, request, elapsed_ms)
            self.track_usage(result.usage, elapsed_ms)
            logger.info(
                "GeminiProvider.generate_json: model=%s request_id=%s "
                "finish=%s tokens=%d latency_ms=%.1f",
                self._default_model, request.request_id,
                result.finish_reason.value, result.usage.total_tokens, elapsed_ms,
            )
            return result
        except (LLMAuthenticationError, LLMAuthorizationError,
                LLMRateLimitError, LLMTimeoutError, LLMConnectionError,
                LLMProviderError, LLMValidationError,
                LLMResponseFormatError, LLMUnsupportedFeatureError) as exc:
            raise
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            logger.error(
                "GeminiProvider.generate_json error: model=%s request_id=%s "
                "error=%s latency_ms=%.1f",
                self._default_model, request.request_id,
                type(exc).__name__, elapsed_ms,
            )
            raise self._map_exception(exc, request.request_id) from exc

    def stream(self, request: LLMRequest) -> Iterator[LLMResponse]:
        """Stream response chunks as they are generated.

        Each yielded :class:`~llm.models.LLMResponse` is a partial
        chunk.  The final chunk carries the full
        :class:`~llm.models.TokenUsage`.

        Parameters
        ----------
        request:
            Provider-independent request.

        Yields
        ------
        LLMResponse
            Partial chunks.

        Raises
        ------
        LLMError
        """
        logger.debug(
            "GeminiProvider.stream: model=%s request_id=%s",
            self._default_model, request.request_id,
        )
        t_start = time.perf_counter()
        try:
            sdk_config = self._build_sdk_config(request.generation_config)
            contents   = self._build_contents(request)
            sdk_stream = self._client.generate_content(
                contents=contents,
                generation_config=sdk_config,
                stream=True,
                request_options={"timeout": _REQUEST_TIMEOUT_SECONDS},
            )
            for chunk in sdk_stream:
                elapsed_ms = (time.perf_counter() - t_start) * 1000
                yield self._build_response(chunk, request, elapsed_ms)
        except (LLMAuthenticationError, LLMAuthorizationError,
                LLMRateLimitError, LLMTimeoutError, LLMConnectionError,
                LLMProviderError, LLMValidationError,
                LLMResponseFormatError, LLMUnsupportedFeatureError) as exc:
            raise
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            logger.error(
                "GeminiProvider.stream error: model=%s request_id=%s "
                "error=%s latency_ms=%.1f",
                self._default_model, request.request_id,
                type(exc).__name__, elapsed_ms,
            )
            raise self._map_exception(exc, request.request_id) from exc

    def health(self) -> bool:
        """Return ``True`` when the provider was successfully initialised.

        Uses the cached initialisation state — no network call.

        Returns
        -------
        bool
        """
        return self._initialised

    def model_info(self) -> ModelInfo:
        """Return static metadata for the configured model.

        No network call.  Uses the class-level ``_KNOWN_MODELS`` lookup
        with a fallback generic ``ModelInfo`` for unknown model names.

        Returns
        -------
        ModelInfo
        """
        if self._default_model in _KNOWN_MODELS:
            return _KNOWN_MODELS[self._default_model]
        # Fallback for unrecognised model names
        return ModelInfo(
            model=self._default_model,
            version=None,
            **_GENERIC_GEMINI_INFO_TEMPLATE,  # type: ignore[arg-type]
        )

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve_api_key(explicit_key: str | None) -> str:
        """Return the API key to use, raising on failure.

        Priority: explicit_key → GEMINI_API_KEYS (first) → GEMINI_API_KEY.

        Raises
        ------
        LLMConfigurationError
            When no key is available.
        """
        if explicit_key:
            return explicit_key.strip()

        # Multi-key env var
        multi = os.environ.get("GEMINI_API_KEYS", "").strip()
        if multi:
            first = multi.split(",")[0].strip()
            if first:
                return first

        # Single-key env var
        single = os.environ.get("GEMINI_API_KEY", "").strip()
        if single:
            return single

        raise LLMConfigurationError(
            "No Gemini API key found. Set GEMINI_API_KEY or "
            "GEMINI_API_KEYS environment variable.",
            provider=_PROVIDER_NAME,
        )

    @staticmethod
    def _load_all_keys(explicit_key: str | None) -> tuple[str, ...]:
        """Return an immutable tuple of all available API keys.

        Used for future multi-key / pool support.
        """
        if explicit_key:
            return (explicit_key.strip(),)

        multi = os.environ.get("GEMINI_API_KEYS", "").strip()
        if multi:
            keys = tuple(k.strip() for k in multi.split(",") if k.strip())
            if keys:
                return keys

        single = os.environ.get("GEMINI_API_KEY", "").strip()
        if single:
            return (single,)

        return ()

    def _build_sdk_config(
        self,
        config: GenerationConfig,
        force_json: bool = False,
    ) -> genai.GenerationConfig:
        """Convert a :class:`~llm.models.GenerationConfig` to the SDK type.

        Parameters
        ----------
        config:
            Provider-independent generation parameters.
        force_json:
            When ``True``, sets ``response_mime_type`` to
            ``"application/json"`` regardless of ``config.response_format``.
        """
        # Determine response MIME type
        if force_json or config.response_format in (
            ResponseFormat.JSON, ResponseFormat.STRUCTURED
        ):
            mime_type = _JSON_MIME_TYPE
        else:
            mime_type = _TEXT_MIME_TYPE

        return genai.GenerationConfig(
            temperature=config.temperature,
            top_p=config.top_p,
            top_k=config.top_k,
            max_output_tokens=config.max_output_tokens,
            candidate_count=config.candidate_count,
            stop_sequences=list(config.stop_sequences) or None,
            response_mime_type=mime_type,
        )

    @staticmethod
    def _build_contents(request: LLMRequest) -> list[dict]:
        """Build the Gemini ``contents`` list from an :class:`~llm.models.LLMRequest`.

        Gemini's ``GenerativeModel.generate_content`` accepts a list of
        content dicts or strings.  System prompts are prepended as a
        model/system turn when present.
        """
        contents: list[dict] = []
        if request.system_prompt:
            # Gemini does not have a dedicated system role in the basic API;
            # prepend as a user/model exchange so the instruction is honoured.
            contents.append({"role": "user",  "parts": [request.system_prompt]})
            contents.append({"role": "model", "parts": ["Understood."]})
        contents.append({"role": "user", "parts": [request.user_prompt]})
        return contents

    def _build_response(
        self,
        sdk_resp: object,
        request: LLMRequest,
        elapsed_ms: float,
    ) -> LLMResponse:
        """Normalise a Gemini SDK response into an :class:`~llm.models.LLMResponse`.

        Parameters
        ----------
        sdk_resp:
            Raw ``GenerateContentResponse`` or streaming chunk.
        request:
            The originating request (for ``request_id``).
        elapsed_ms:
            Wall-clock time since the request was dispatched.
        """
        # Extract text safely
        try:
            text: str | None = sdk_resp.text  # type: ignore[union-attr]
        except (AttributeError, ValueError, _StopCandidateException):
            text = None

        # Finish reason
        finish_reason = self._extract_finish_reason(sdk_resp)

        # Token usage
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

    @staticmethod
    def _extract_finish_reason(sdk_resp: object) -> FinishReason:
        """Map a Gemini SDK finish reason to :class:`~llm.models.FinishReason`."""
        try:
            candidates = getattr(sdk_resp, "candidates", None)
            if candidates:
                raw_fr = candidates[0].finish_reason
                # raw_fr is a proto enum; its integer value is the key
                return _FINISH_REASON_MAP.get(int(raw_fr), FinishReason.UNKNOWN)
        except Exception:
            pass
        return FinishReason.UNKNOWN

    @staticmethod
    def _extract_usage(sdk_resp: object) -> TokenUsage:
        """Extract token usage from a Gemini SDK response."""
        try:
            meta = getattr(sdk_resp, "usage_metadata", None)
            if meta is not None:
                return TokenUsage(
                    prompt_tokens=getattr(meta, "prompt_token_count", 0) or 0,
                    completion_tokens=getattr(meta, "candidates_token_count", 0) or 0,
                    total_tokens=getattr(meta, "total_token_count", 0) or 0,
                )
        except Exception:
            pass
        return TokenUsage()

    def _map_exception(
        self,
        exc: Exception,
        request_id: str | None = None,
    ) -> Exception:
        """Convert any Gemini/Google SDK exception to an LLM layer exception.

        Parameters
        ----------
        exc:
            Raw SDK exception.
        request_id:
            The request identifier for correlation.

        Returns
        -------
        LLMError subclass
        """
        common = dict(provider=_PROVIDER_NAME, model=self._default_model,
                      request_id=request_id, cause=exc)

        # ── google-generativeai types ──────────────────────────────────
        if isinstance(exc, _BlockedPromptException):
            return LLMValidationError(
                f"Gemini blocked the prompt: {exc}", **common)

        if isinstance(exc, _BrokenResponseError):
            return LLMResponseFormatError(
                f"Gemini returned a broken/incomplete response: {exc}", **common)

        if isinstance(exc, _StopCandidateException):
            return LLMResponseFormatError(
                f"Gemini stopped unexpectedly: {exc}", **common)

        # ── google.api_core.exceptions ────────────────────────────────
        if isinstance(exc, (_gapi_exc.Unauthenticated, _gapi_exc.Unauthorized)):
            return LLMAuthenticationError(
                f"Gemini authentication failed: {exc}", **common)

        if isinstance(exc, (_gapi_exc.PermissionDenied, _gapi_exc.Forbidden)):
            return LLMAuthorizationError(
                f"Gemini access denied: {exc}", **common)

        if isinstance(exc, (_gapi_exc.ResourceExhausted, _gapi_exc.TooManyRequests)):
            return LLMRateLimitError(
                f"Gemini rate limit / quota exceeded: {exc}", **common)

        if isinstance(exc, _gapi_exc.DeadlineExceeded):
            return LLMTimeoutError(
                f"Gemini request timed out: {exc}", **common)

        if isinstance(exc, _gapi_exc.NotFound):
            from llm.exceptions import LLMModelNotFoundError
            return LLMModelNotFoundError(
                f"Gemini model not found: {exc}", **common)

        if isinstance(exc, (_gapi_exc.InvalidArgument, _gapi_exc.BadRequest)):
            return LLMValidationError(
                f"Gemini rejected the request: {exc}", **common)

        if isinstance(exc, (
            _gapi_exc.ServiceUnavailable,
            _gapi_exc.InternalServerError,
            _gapi_exc.BadGateway,
            _gapi_exc.GatewayTimeout,
            _gapi_exc.ServerError,
        )):
            return LLMProviderError(
                f"Gemini server error: {exc}", **common)

        if isinstance(exc, _gapi_exc.RetryError):
            return LLMTimeoutError(
                f"Gemini retry exhausted: {exc}", **common)

        # ── Connection / network level ─────────────────────────────────
        if isinstance(exc, (ConnectionError, TimeoutError, OSError)):
            return LLMConnectionError(
                f"Network error reaching Gemini: {exc}", **common)

        # ── Fallback ───────────────────────────────────────────────────
        return exception_from_provider(
            _PROVIDER_NAME, self._default_model,
            message=f"Unexpected Gemini error: {type(exc).__name__}: {exc}",
            provider_error_type=type(exc).__name__,
            request_id=request_id,
            cause=exc,
        )

    # ------------------------------------------------------------------
    # Dunder
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        return (
            f"GeminiProvider("
            f"model={self._default_model!r}, "
            f"keys={len(self._api_keys)})"
        )


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------

__all__: list[str] = ["GeminiProvider"]
