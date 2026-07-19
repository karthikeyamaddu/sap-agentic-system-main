"""
sap_tools/exceptions.py
=======================
Domain exception hierarchy for the SAP Tool Layer.

All exceptions raised inside the SAP Tool Layer are subclasses of
``SAPToolError``.  Agents and LangGraph nodes catch these types — never
``requests.HTTPError`` or raw SAP JSON errors.

Design Principles
-----------------
- Pure Python, zero external dependencies.
- No imports from other ``sap_tools`` modules (leaf node in the dependency
  graph — no circular imports possible).
- Immutable, dataclass-style attributes on the base class.
- ``SAPValidationError`` carries structured field-level error detail so
  agents can surface actionable messages without parsing SAP JSON.
- ``exception_from_status()`` is the single factory used by ``base.py``
  to convert HTTP status codes into the correct exception subtype.
"""

from __future__ import annotations

import datetime
from typing import Any


# ---------------------------------------------------------------------------
# Base exception
# ---------------------------------------------------------------------------


class SAPToolError(Exception):
    """Base class for every exception raised by the SAP Tool Layer.

    All attributes are keyword-only so callers are explicit and
    future arguments can be added without breaking existing sites.

    Attributes
    ----------
    message:
        Human-readable description of what went wrong.
    status_code:
        The HTTP status code returned by SAP, or ``None`` when the error
        did not originate from an HTTP response (e.g. configuration
        errors, serialisation errors).
    error_code:
        The SAP application error code extracted from the response body
        (e.g. ``"AUTH_FAILED"``), or ``None`` when unavailable.
    details:
        Arbitrary additional context — typically the parsed SAP error
        body or a supplementary description from the tool layer.
    request_id:
        The value of the ``x-request-id`` / ``sap-request-id`` response
        header, when available.  Useful for correlating SAP system logs.
    timestamp:
        UTC datetime at which the exception was created.  Defaults to
        ``datetime.datetime.utcnow()``.
    cause:
        The original exception that triggered this one, when the SAP Tool
        Layer is wrapping a lower-level error.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        error_code: str | None = None,
        details: Any | None = None,
        request_id: str | None = None,
        timestamp: datetime.datetime | None = None,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(message)
        self.message: str = message
        self.status_code: int | None = status_code
        self.error_code: str | None = error_code
        self.details: Any | None = details
        self.request_id: str | None = request_id
        self.timestamp: datetime.datetime = timestamp or datetime.datetime.utcnow()
        self.cause: BaseException | None = cause

    # ------------------------------------------------------------------
    # Serialisation helpers
    # ------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation of this exception.

        The ``cause`` key contains the string representation of the
        chained exception, not the exception object itself, so the dict
        is always safe to serialise.

        Returns
        -------
        dict[str, Any]
            Keys: ``type``, ``message``, ``status_code``, ``error_code``,
            ``details``, ``request_id``, ``timestamp``, ``cause``.
        """
        return {
            "type": type(self).__name__,
            "message": self.message,
            "status_code": self.status_code,
            "error_code": self.error_code,
            "details": self.details,
            "request_id": self.request_id,
            "timestamp": self.timestamp.isoformat(),
            "cause": str(self.cause) if self.cause is not None else None,
        }

    def __str__(self) -> str:
        parts: list[str] = [self.message]
        if self.status_code is not None:
            parts.append(f"(HTTP {self.status_code})")
        if self.error_code is not None:
            parts.append(f"[code={self.error_code}]")
        return " ".join(parts)

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}("
            f"message={self.message!r}, "
            f"status_code={self.status_code!r}, "
            f"error_code={self.error_code!r}"
            f")"
        )


# ---------------------------------------------------------------------------
# Concrete exception subclasses
# ---------------------------------------------------------------------------


class SAPConnectionError(SAPToolError):
    """Raised when a network-level connection to SAP cannot be established.

    Typical causes: DNS resolution failure, TCP timeout before a response
    is received, TLS handshake error.

    This is distinct from :class:`SAPTimeoutError`, which is raised when a
    connection is established but SAP does not respond within the configured
    deadline.
    """


class SAPAuthenticationError(SAPToolError):
    """Raised when SAP rejects the supplied credentials (HTTP 401).

    Agents should not retry with the same credentials.  The platform
    operator must resolve the credential mismatch.
    """


class SAPAuthorizationError(SAPToolError):
    """Raised when the authenticated user lacks permission (HTTP 403).

    The user is known to SAP but is not authorised for the requested
    operation or object.
    """


class SAPValidationError(SAPToolError):
    """Raised when SAP rejects the request due to invalid input (HTTP 400).

    In addition to the standard :class:`SAPToolError` attributes, this
    exception carries field-level error detail extracted from the SAP
    OData error body (``error.innererror.errordetails``).

    Attributes
    ----------
    field_errors:
        Mapping of field name → human-readable error message.

        Example::

            {
                "SoldToParty": "Required field is missing",
                "SalesOrganization": "Value '9999' is not valid",
            }

        When SAP does not return per-field details, this dict is empty.
    """

    def __init__(
        self,
        message: str,
        *,
        field_errors: dict[str, str] | None = None,
        status_code: int | None = 400,
        error_code: str | None = None,
        details: Any | None = None,
        request_id: str | None = None,
        timestamp: datetime.datetime | None = None,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(
            message,
            status_code=status_code,
            error_code=error_code,
            details=details,
            request_id=request_id,
            timestamp=timestamp,
            cause=cause,
        )
        self.field_errors: dict[str, str] = field_errors or {}

    def to_dict(self) -> dict[str, Any]:
        """Extend base ``to_dict()`` with the ``field_errors`` mapping."""
        base = super().to_dict()
        base["field_errors"] = self.field_errors
        return base

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}("
            f"message={self.message!r}, "
            f"status_code={self.status_code!r}, "
            f"field_errors={self.field_errors!r}"
            f")"
        )


class SAPNotFoundError(SAPToolError):
    """Raised when the requested SAP entity does not exist (HTTP 404).

    Agents should treat this as a definitive negative result, not a
    transient failure, and should not retry.
    """


class SAPConflictError(SAPToolError):
    """Raised when the operation conflicts with the current SAP state (HTTP 409).

    Common causes: duplicate key on creation, document locked by another
    user or process, deliveries or invoices already exist for an order
    that was requested for deletion.
    """


class SAPTimeoutError(SAPToolError):
    """Raised when SAP does not return a response within the configured timeout.

    Corresponds to HTTP 408 or to a socket-level read timeout.  The
    operation may or may not have been committed on the SAP side;
    callers should query the resource before retrying a mutation.
    """


class SAPRateLimitError(SAPToolError):
    """Raised when SAP or the API gateway throttles the request (HTTP 429).

    Agents should back off and retry after the period indicated in the
    ``Retry-After`` response header, when present.
    """


class SAPServerError(SAPToolError):
    """Raised when SAP returns a server-side error (HTTP 5xx).

    Indicates a problem in the SAP back-end, not in the request.  These
    errors are generally transient and safe to retry with exponential
    back-off.
    """


class SAPSerializationError(SAPToolError):
    """Raised when a SAP response body cannot be deserialised.

    Typical causes: SAP returned HTML instead of JSON (e.g. a login
    redirect), a truncated OData response, or an unexpected Content-Type.
    """


class SAPConfigurationError(SAPToolError):
    """Raised when the SAP Tool Layer is mis-configured.

    Examples: missing environment variable, invalid service URL, registry
    file not found or malformed.  This exception is raised before any HTTP
    call is made.
    """


class SAPUnexpectedError(SAPToolError):
    """Raised for HTTP status codes that do not map to any known subtype.

    Acts as a catch-all so that agents always receive a :class:`SAPToolError`
    subclass, never a raw ``requests.HTTPError``.
    """


# ---------------------------------------------------------------------------
# Registry and query-builder errors (architecture §1 additions)
# ---------------------------------------------------------------------------


class RegistryError(SAPToolError):
    """Raised when the entity registry cannot be loaded or accessed.

    Parent class for registry-specific errors.
    """


class EntityNotFoundInRegistry(RegistryError):
    """Raised when an entity name is not present in the loaded registry.

    Typical cause: a tool or agent references an entity name that is not
    covered by the ``entity_registry.json`` artefact for the requested
    service.
    """


class CapabilityNotSupported(RegistryError):
    """Raised when an operation is not supported by the entity.

    Example: attempting a DELETE on an entity whose registry entry does
    not carry ``capabilities.delete = true``.
    """


class QueryBuilderError(SAPToolError):
    """Raised when an OData query cannot be constructed.

    Typical causes: referencing a field that does not exist in the
    registry, constructing a logically invalid filter expression, or
    supplying an unsupported value type.
    """


# ---------------------------------------------------------------------------
# Convenience alias (architecture §1 uses SAPAuthError as the 401/403 name)
# ---------------------------------------------------------------------------

#: Alias kept for forward-compatibility with ``__init__.py`` re-exports
#: described in the architecture.  Points at :class:`SAPAuthenticationError`.
SAPAuthError = SAPAuthenticationError


# ---------------------------------------------------------------------------
# HTTP status → exception factory
# ---------------------------------------------------------------------------

#: Internal mapping from HTTP status code to exception class.
#: Used by :func:`exception_from_status`.
_STATUS_MAP: dict[int, type[SAPToolError]] = {
    400: SAPValidationError,
    401: SAPAuthenticationError,
    403: SAPAuthorizationError,
    404: SAPNotFoundError,
    408: SAPTimeoutError,
    409: SAPConflictError,
    429: SAPRateLimitError,
}


def exception_from_status(
    status_code: int,
    message: str,
    *,
    details: Any | None = None,
    error_code: str | None = None,
    request_id: str | None = None,
    field_errors: dict[str, str] | None = None,
    cause: BaseException | None = None,
) -> SAPToolError:
    """Construct the correct :class:`SAPToolError` subclass for an HTTP status.

    This is the single factory used by ``base.py`` to convert HTTP responses
    into structured exceptions.  Callers never need to inspect status codes
    themselves.

    Mapping
    -------
    +---------+----------------------------+
    | Status  | Exception class            |
    +=========+============================+
    | 400     | SAPValidationError         |
    | 401     | SAPAuthenticationError     |
    | 403     | SAPAuthorizationError      |
    | 404     | SAPNotFoundError           |
    | 408     | SAPTimeoutError            |
    | 409     | SAPConflictError           |
    | 429     | SAPRateLimitError          |
    | 5xx     | SAPServerError             |
    | other   | SAPUnexpectedError         |
    +---------+----------------------------+

    Parameters
    ----------
    status_code:
        The HTTP response status code.
    message:
        Human-readable description to embed in the exception.
    details:
        Optional additional context (parsed SAP error body, etc.).
    error_code:
        Optional SAP application error code.
    request_id:
        Optional SAP / API-gateway request identifier.
    field_errors:
        Optional field-level error mapping.  Only used when the status
        code resolves to :class:`SAPValidationError`; silently ignored
        for all other types.
    cause:
        Optional chained exception.

    Returns
    -------
    SAPToolError
        An instance of the most specific applicable subclass.
    """
    common_kwargs: dict[str, Any] = {
        "status_code": status_code,
        "details": details,
        "error_code": error_code,
        "request_id": request_id,
        "cause": cause,
    }

    if status_code in _STATUS_MAP:
        exc_class = _STATUS_MAP[status_code]
        if exc_class is SAPValidationError:
            return SAPValidationError(
                message,
                field_errors=field_errors or {},
                **common_kwargs,
            )
        return exc_class(message, **common_kwargs)

    if 500 <= status_code <= 599:
        return SAPServerError(message, **common_kwargs)

    return SAPUnexpectedError(message, **common_kwargs)


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------

__all__: list[str] = [
    # Base
    "SAPToolError",
    # Connection / network
    "SAPConnectionError",
    # Auth
    "SAPAuthenticationError",
    "SAPAuthorizationError",
    "SAPAuthError",          # alias
    # Request errors
    "SAPValidationError",
    "SAPNotFoundError",
    "SAPConflictError",
    # Throttling / timing
    "SAPTimeoutError",
    "SAPRateLimitError",
    # Server / serialisation
    "SAPServerError",
    "SAPSerializationError",
    # Configuration
    "SAPConfigurationError",
    # Catch-all
    "SAPUnexpectedError",
    # Registry
    "RegistryError",
    "EntityNotFoundInRegistry",
    "CapabilityNotSupported",
    # Query builder
    "QueryBuilderError",
    # Factory
    "exception_from_status",
]
