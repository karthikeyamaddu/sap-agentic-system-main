"""
llm/exceptions.py
=================
Provider-independent exception hierarchy for the LLM Runtime Layer.

Every provider adapter (Gemini, Groq, OpenRouter, HuggingFace, …) must
normalise its own SDK exceptions into these types before they propagate
upward.  No code above the provider adapter layer ever sees a
provider-specific SDK exception.

Design Principles
-----------------
- Pure Python, zero external dependencies.
- No provider SDK imports anywhere in this file.
- No network code, no I/O.
- Mirrors the structure, philosophy, and quality of ``sap_tools/exceptions.py``.
- ``LLMError`` is the single base class — agents catch only this type.
- Rich debugging context on every exception (provider, model, request_id, …).
- ``retryable`` is set intelligently so the Supervisor Agent can decide
  whether to retry without inspecting status codes.
- Two factories:
    ``exception_from_status()``   — maps HTTP status codes to subtypes.
    ``exception_from_provider()`` — converts normalized provider info to
                                    the correct subtype, delegating to
                                    ``exception_from_status()`` when a
                                    status code is available.

Dependency position::

    llm/exceptions.py   ← YOU ARE HERE  (leaf node — no internal deps)
         ↑
    llm/providers/gemini.py
    llm/providers/groq.py
    llm/providers/openrouter.py
    llm/providers/huggingface.py
         ↑
    llm/runtime.py
         ↑
    agents/supervisor.py
"""

from __future__ import annotations

import datetime
from typing import Any


# ---------------------------------------------------------------------------
# Base exception
# ---------------------------------------------------------------------------


class LLMError(Exception):
    """Base class for every exception raised by the LLM Runtime Layer.

    Provider adapters catch their own SDK exceptions and re-raise as
    ``LLMError`` subclasses.  Agents and LangGraph nodes catch
    ``LLMError`` — never provider SDK exceptions directly.

    All attributes beyond ``message`` are keyword-only so future
    arguments can be added without breaking existing call sites.

    Attributes
    ----------
    message:
        Human-readable description of what went wrong.  Never contains
        provider SDK internals — always normalised to plain English.
    provider:
        Identifier of the LLM provider, e.g. ``"gemini"``,
        ``"groq"``, ``"openrouter"``, ``"huggingface"``.
        ``None`` when the error is not provider-specific (e.g.
        configuration errors raised before a provider is selected).
    model:
        The model name or identifier, e.g. ``"gemini-1.5-pro"``.
        ``None`` when the model is not yet known.
    status_code:
        The HTTP status code returned by the provider API, or ``None``
        for non-HTTP errors (e.g. configuration, serialisation).
    error_code:
        The provider's application-level error code string, e.g.
        ``"RESOURCE_EXHAUSTED"`` or ``"model_not_found"``.
        ``None`` when not available.
    request_id:
        The provider's request / trace identifier, useful for
        correlating logs with the provider's dashboard.  ``None`` when
        not returned.
    details:
        Arbitrary additional context — typically the normalised provider
        error body or a supplementary description.  Must be
        JSON-serialisable.
    provider_error_type:
        The provider's own error type name before normalisation, e.g.
        ``"ResourceExhausted"`` or ``"RateLimitError"``.  Preserved for
        debugging; never shown to end users.  ``None`` when unavailable.
    retryable:
        ``True`` when the Supervisor Agent is safe to retry this
        request.  Set intelligently based on error type; see
        :meth:`is_retryable`.
    cause:
        The original provider SDK exception that triggered this one.
        Stored for debugging but never surfaced through ``__str__()``.
    timestamp:
        UTC datetime at which the exception was created.  Auto-generated
        when not supplied.
    """

    def __init__(
        self,
        message: str,
        *,
        provider: str | None = None,
        model: str | None = None,
        status_code: int | None = None,
        error_code: str | None = None,
        request_id: str | None = None,
        details: Any | None = None,
        provider_error_type: str | None = None,
        retryable: bool = False,
        cause: BaseException | None = None,
        timestamp: datetime.datetime | None = None,
    ) -> None:
        super().__init__(message)
        self.message: str = message
        self.provider: str | None = provider
        self.model: str | None = model
        self.status_code: int | None = status_code
        self.error_code: str | None = error_code
        self.request_id: str | None = request_id
        self.details: Any | None = details
        self.provider_error_type: str | None = provider_error_type
        self.retryable: bool = retryable
        self.cause: BaseException | None = cause
        self.timestamp: datetime.datetime = (
            timestamp or datetime.datetime.utcnow()
        )

    # ------------------------------------------------------------------
    # Serialisation
    # ------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation of this exception.

        ``cause`` is serialised as its string representation so the
        dict is always safe to pass to ``json.dumps()``.

        Returns
        -------
        dict[str, Any]
            Keys: ``type``, ``message``, ``provider``, ``model``,
            ``status_code``, ``error_code``, ``request_id``,
            ``details``, ``provider_error_type``, ``retryable``,
            ``timestamp``, ``cause``.
        """
        return {
            "type": type(self).__name__,
            "message": self.message,
            "provider": self.provider,
            "model": self.model,
            "status_code": self.status_code,
            "error_code": self.error_code,
            "request_id": self.request_id,
            "details": self.details,
            "provider_error_type": self.provider_error_type,
            "retryable": self.retryable,
            "timestamp": self.timestamp.isoformat(),
            "cause": str(self.cause) if self.cause is not None else None,
        }

    # ------------------------------------------------------------------
    # String representations
    # ------------------------------------------------------------------

    def __str__(self) -> str:
        """Return a readable summary.  Never includes ``cause`` internals."""
        parts: list[str] = [self.message]
        if self.provider:
            parts.append(f"[provider={self.provider}]")
        if self.model:
            parts.append(f"[model={self.model}]")
        if self.status_code is not None:
            parts.append(f"(HTTP {self.status_code})")
        if self.error_code:
            parts.append(f"[code={self.error_code}]")
        return " ".join(parts)

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}("
            f"message={self.message!r}, "
            f"provider={self.provider!r}, "
            f"model={self.model!r}, "
            f"status_code={self.status_code!r}, "
            f"retryable={self.retryable!r}"
            f")"
        )

    # ------------------------------------------------------------------
    # Helper predicates
    # ------------------------------------------------------------------

    def is_retryable(self) -> bool:
        """Return ``True`` when the Supervisor Agent may safely retry.

        Delegates to the ``retryable`` attribute set at construction
        time.  Subclasses set this correctly via the factories or
        explicit constructor arguments.
        """
        return self.retryable

    def is_configuration_error(self) -> bool:
        """Return ``True`` when this is a configuration error.

        Configuration errors are never retryable — they require
        operator intervention (missing API key, bad endpoint, etc.).
        """
        return isinstance(self, LLMConfigurationError)


# ---------------------------------------------------------------------------
# Concrete exception subclasses
# ---------------------------------------------------------------------------


class LLMConfigurationError(LLMError):
    """Raised when the LLM runtime is mis-configured.

    Examples: missing API key, invalid endpoint URL, unknown provider
    name, unsupported model specified in agent config.

    Configuration errors are never retryable — they require operator
    intervention before any request can succeed.

    ``retryable`` defaults to ``False`` and should never be overridden
    to ``True`` for this class.
    """

    def __init__(self, message: str, **kwargs: Any) -> None:
        kwargs.setdefault("retryable", False)
        super().__init__(message, **kwargs)


class LLMConnectionError(LLMError):
    """Raised when a network-level connection to the provider cannot be
    established.

    Typical causes: DNS resolution failure, TCP handshake timeout,
    TLS certificate error, provider endpoint unreachable.

    Distinct from :class:`LLMTimeoutError`, which applies when a
    connection is established but the provider does not respond within
    the configured deadline.

    Connection errors are retryable — they are usually transient.
    """

    def __init__(self, message: str, **kwargs: Any) -> None:
        kwargs.setdefault("retryable", True)
        super().__init__(message, **kwargs)


class LLMAuthenticationError(LLMError):
    """Raised when the provider rejects the API key or credentials (HTTP 401).

    Agents must not retry with the same credentials.  The operator must
    supply a valid API key.

    ``retryable`` is ``False``.
    """

    def __init__(self, message: str, **kwargs: Any) -> None:
        kwargs.setdefault("retryable", False)
        super().__init__(message, **kwargs)


class LLMAuthorizationError(LLMError):
    """Raised when credentials are valid but the account lacks permission
    (HTTP 403).

    Typical causes: API key does not have access to the requested model,
    account tier restriction, geographic restriction.

    ``retryable`` is ``False``.
    """

    def __init__(self, message: str, **kwargs: Any) -> None:
        kwargs.setdefault("retryable", False)
        super().__init__(message, **kwargs)


class LLMTimeoutError(LLMError):
    """Raised when the provider does not return a response within the
    configured deadline (HTTP 408 or socket-level read timeout).

    The request may or may not have been processed by the provider.
    Agents should treat this as potentially retryable with idempotency
    in mind.

    ``retryable`` defaults to ``True``.
    """

    def __init__(self, message: str, **kwargs: Any) -> None:
        kwargs.setdefault("retryable", True)
        super().__init__(message, **kwargs)


class LLMRateLimitError(LLMError):
    """Raised when the provider throttles the request (HTTP 429).

    Agents should back off and retry after the period indicated by the
    provider (``Retry-After`` header or exponential backoff).

    ``retryable`` defaults to ``True``.
    """

    def __init__(self, message: str, **kwargs: Any) -> None:
        kwargs.setdefault("retryable", True)
        super().__init__(message, **kwargs)


class LLMProviderError(LLMError):
    """Raised when the provider returns a server-side error (HTTP 5xx).

    Indicates a problem on the provider's infrastructure, not in the
    request.  These errors are generally transient and safe to retry
    with exponential back-off.

    ``retryable`` defaults to ``True``.
    """

    def __init__(self, message: str, **kwargs: Any) -> None:
        kwargs.setdefault("retryable", True)
        super().__init__(message, **kwargs)


class LLMValidationError(LLMError):
    """Raised when the provider rejects the request due to invalid input
    (HTTP 400 / HTTP 422).

    Typical causes: unsupported parameter, value out of allowed range,
    malformed JSON body, prompt exceeds context length.

    ``retryable`` is ``False`` — the same request will be rejected again
    without modification.
    """

    def __init__(self, message: str, **kwargs: Any) -> None:
        kwargs.setdefault("retryable", False)
        super().__init__(message, **kwargs)


class LLMResponseFormatError(LLMError):
    """Raised when the provider returns a response that cannot be parsed.

    Typical causes: unexpected ``Content-Type``, truncated JSON,
    schema mismatch between expected and actual response structure.

    ``retryable`` defaults to ``False`` — the same request is likely to
    produce the same unparseable response.  Callers may choose to retry
    with a simplified prompt or different parameters.
    """

    def __init__(self, message: str, **kwargs: Any) -> None:
        kwargs.setdefault("retryable", False)
        super().__init__(message, **kwargs)


class LLMModelNotFoundError(LLMError):
    """Raised when the requested model does not exist or is unavailable
    for the account (HTTP 404).

    Agents should not retry — the model name must be corrected in
    configuration.

    ``retryable`` is ``False``.
    """

    def __init__(self, message: str, **kwargs: Any) -> None:
        kwargs.setdefault("retryable", False)
        super().__init__(message, **kwargs)


class LLMUnsupportedFeatureError(LLMError):
    """Raised when the request uses a feature not supported by the provider
    or by the selected model.

    Examples: function calling on a model that does not support it,
    streaming on a provider that returns only batch responses,
    vision input on a text-only model.

    ``retryable`` is ``False`` — the feature must be removed from the
    request or a different model/provider selected.
    """

    def __init__(self, message: str, **kwargs: Any) -> None:
        kwargs.setdefault("retryable", False)
        super().__init__(message, **kwargs)


# ---------------------------------------------------------------------------
# Retry policy mapping
# ---------------------------------------------------------------------------

#: Status codes that produce retryable exceptions.
_RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({408, 429, 500, 502, 503, 504})

#: Mapping from HTTP status code to ``(exception_class, retryable)`` pairs.
#: Covers the codes specified in the architecture.  5xx codes are handled
#: separately in the factory functions.
_STATUS_MAP: dict[int, tuple[type[LLMError], bool]] = {
    400: (LLMValidationError,       False),
    401: (LLMAuthenticationError,   False),
    403: (LLMAuthorizationError,    False),
    404: (LLMModelNotFoundError,    False),
    408: (LLMTimeoutError,          True),
    409: (LLMValidationError,       False),  # conflict → treat as validation
    422: (LLMValidationError,       False),
    429: (LLMRateLimitError,        True),
}


# ---------------------------------------------------------------------------
# Factory 1: exception_from_status()
# ---------------------------------------------------------------------------


def exception_from_status(
    status_code: int,
    message: str,
    *,
    provider: str | None = None,
    model: str | None = None,
    error_code: str | None = None,
    request_id: str | None = None,
    details: Any | None = None,
    provider_error_type: str | None = None,
    cause: BaseException | None = None,
) -> LLMError:
    """Construct the correct :class:`LLMError` subclass for an HTTP status.

    This is the primary factory for converting provider HTTP responses
    into the normalised exception hierarchy.

    Status-to-exception mapping
    ---------------------------
    +--------+---------------------------+----------+
    | Status | Exception class           | Retryable|
    +========+===========================+==========+
    | 400    | LLMValidationError        | False    |
    | 401    | LLMAuthenticationError    | False    |
    | 403    | LLMAuthorizationError     | False    |
    | 404    | LLMModelNotFoundError     | False    |
    | 408    | LLMTimeoutError           | True     |
    | 409    | LLMValidationError        | False    |
    | 422    | LLMValidationError        | False    |
    | 429    | LLMRateLimitError         | True     |
    | 5xx    | LLMProviderError          | True     |
    | other  | LLMError (base)           | False    |
    +--------+---------------------------+----------+

    Parameters
    ----------
    status_code:
        HTTP response status code from the provider.
    message:
        Normalised human-readable description.
    provider:
        Provider identifier (e.g. ``"gemini"``).
    model:
        Model identifier (e.g. ``"gemini-1.5-pro"``).
    error_code:
        Provider application-level error code.
    request_id:
        Provider request / trace identifier.
    details:
        Additional JSON-serialisable context.
    provider_error_type:
        Provider's own error type name before normalisation.
    cause:
        Original provider SDK exception.

    Returns
    -------
    LLMError
        Most specific applicable subclass.
    """
    common: dict[str, Any] = {
        "provider": provider,
        "model": model,
        "status_code": status_code,
        "error_code": error_code,
        "request_id": request_id,
        "details": details,
        "provider_error_type": provider_error_type,
        "cause": cause,
    }

    if status_code in _STATUS_MAP:
        exc_class, retryable = _STATUS_MAP[status_code]
        return exc_class(message, retryable=retryable, **common)

    if 500 <= status_code <= 599:
        return LLMProviderError(message, retryable=True, **common)

    # Unknown status code — return base LLMError, not retryable by default
    return LLMError(message, retryable=False, **common)


# ---------------------------------------------------------------------------
# Factory 2: exception_from_provider()
# ---------------------------------------------------------------------------


def exception_from_provider(
    provider: str,
    model: str | None = None,
    *,
    status_code: int | None = None,
    error_code: str | None = None,
    message: str = "An error occurred with the LLM provider.",
    request_id: str | None = None,
    provider_error_type: str | None = None,
    details: Any | None = None,
    cause: BaseException | None = None,
) -> LLMError:
    """Construct the correct :class:`LLMError` subclass from normalised
    provider information.

    Provider adapters call this factory after extracting the relevant
    fields from their SDK exception.  No provider SDK is imported here.

    When *status_code* is available, this function delegates to
    :func:`exception_from_status` so the HTTP-status mapping is applied
    consistently.

    When *status_code* is not available, the *provider_error_type* string
    is pattern-matched against well-known provider error type names to
    select the most appropriate subclass.

    Known ``provider_error_type`` patterns (case-insensitive substring
    match):

    +-----------------------+---------------------------+----------+
    | Pattern               | Exception class           | Retryable|
    +=======================+===========================+==========+
    | ``auth``              | LLMAuthenticationError    | False    |
    | ``permission``        | LLMAuthorizationError     | False    |
    | ``not_found``         | LLMModelNotFoundError     | False    |
    | ``model``             | LLMModelNotFoundError     | False    |
    | ``rate``              | LLMRateLimitError         | True     |
    | ``quota``             | LLMRateLimitError         | True     |
    | ``timeout``           | LLMTimeoutError           | True     |
    | ``deadline``          | LLMTimeoutError           | True     |
    | ``validation``        | LLMValidationError        | False    |
    | ``invalid``           | LLMValidationError        | False    |
    | ``unsupported``       | LLMUnsupportedFeatureError| False    |
    | ``format``            | LLMResponseFormatError    | False    |
    | ``parse``             | LLMResponseFormatError    | False    |
    | ``connection``        | LLMConnectionError        | True     |
    | ``network``           | LLMConnectionError        | True     |
    | ``server``            | LLMProviderError          | True     |
    | ``internal``          | LLMProviderError          | True     |
    | ``overloaded``        | LLMProviderError          | True     |
    | ``unavailable``       | LLMProviderError          | True     |
    +-----------------------+---------------------------+----------+

    When neither status code nor a recognised error type is available,
    :class:`LLMProviderError` is returned as a safe catch-all (retryable).

    Parameters
    ----------
    provider:
        Provider identifier, e.g. ``"gemini"``, ``"groq"``.
    model:
        Model identifier, or ``None``.
    status_code:
        HTTP status code, or ``None`` for non-HTTP errors.
    error_code:
        Provider application-level error code.
    message:
        Normalised human-readable description.
    request_id:
        Provider request / trace identifier.
    provider_error_type:
        Provider's own error type name (raw SDK type string).
    details:
        Additional JSON-serialisable context.
    cause:
        Original provider SDK exception.

    Returns
    -------
    LLMError
        Most specific applicable subclass.
    """
    # Delegate to HTTP-status factory when a status code is present
    if status_code is not None:
        return exception_from_status(
            status_code,
            message,
            provider=provider,
            model=model,
            error_code=error_code,
            request_id=request_id,
            details=details,
            provider_error_type=provider_error_type,
            cause=cause,
        )

    # No status code — pattern-match on provider_error_type
    common: dict[str, Any] = {
        "provider": provider,
        "model": model,
        "status_code": None,
        "error_code": error_code,
        "request_id": request_id,
        "details": details,
        "provider_error_type": provider_error_type,
        "cause": cause,
    }

    if provider_error_type:
        pet = provider_error_type.lower()

        if "auth" in pet:
            return LLMAuthenticationError(message, retryable=False, **common)
        if "permission" in pet:
            return LLMAuthorizationError(message, retryable=False, **common)
        if "not_found" in pet or ("model" in pet and "not" in pet):
            return LLMModelNotFoundError(message, retryable=False, **common)
        if "rate" in pet or "quota" in pet or "exhausted" in pet:
            return LLMRateLimitError(message, retryable=True, **common)
        if "timeout" in pet or "deadline" in pet:
            return LLMTimeoutError(message, retryable=True, **common)
        if "validation" in pet or "invalid" in pet:
            return LLMValidationError(message, retryable=False, **common)
        if "unsupported" in pet:
            return LLMUnsupportedFeatureError(message, retryable=False, **common)
        if "format" in pet or "parse" in pet:
            return LLMResponseFormatError(message, retryable=False, **common)
        if "connection" in pet or "network" in pet:
            return LLMConnectionError(message, retryable=True, **common)
        if (
            "server" in pet
            or "internal" in pet
            or "overloaded" in pet
            or "unavailable" in pet
        ):
            return LLMProviderError(message, retryable=True, **common)

    # Unknown — use LLMProviderError as a safe, retryable catch-all
    return LLMProviderError(message, retryable=True, **common)


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------

__all__: list[str] = [
    # Base
    "LLMError",
    # Subclasses
    "LLMConfigurationError",
    "LLMConnectionError",
    "LLMAuthenticationError",
    "LLMAuthorizationError",
    "LLMTimeoutError",
    "LLMRateLimitError",
    "LLMProviderError",
    "LLMValidationError",
    "LLMResponseFormatError",
    "LLMModelNotFoundError",
    "LLMUnsupportedFeatureError",
    # Factories
    "exception_from_status",
    "exception_from_provider",
]
