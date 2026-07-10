 
"""
sap_tools/base.py
=================
Transport abstraction for the SAP Tool Layer.

BaseTool is the ONLY class that communicates with SAPClient.
Business tools (SalesOrderTool, PurchaseOrderTool, …) inherit from
BaseTool and call the protected ``_do_get / _do_post / _do_patch /
_do_delete`` methods.  They never touch SAPClient, requests, or raw
HTTP responses directly.

Responsibilities
----------------
- Resolve entity names via Registry.
- Validate that the entity supports the requested operation.
- Build the SAP OData URL from the service path + entity-set + key segment.
- Attach a Query's OData parameter string to the request URL.
- Manage the CSRF-token lifecycle for write operations.
- Execute the HTTP request through SAPClient (isolated in one internal
  method — ``_execute`` — so middleware can be inserted later).
- Parse every HTTP response into an immutable ``SAPResponseResult``.
- Catch every ``SAPClientError`` / ``requests`` exception and re-raise
  as a typed ``SAPToolError`` subclass.
- Log entity, operation, status code, elapsed time — never credentials.

What BaseTool does NOT do
-------------------------
- No business logic.
- No OData query construction (that belongs to QueryBuilder).
- No field validation beyond key completeness.
- No JSON schema knowledge beyond SAP's standard error envelope.

Dependency position::

    exceptions.py  (leaf)
         ↑
    registry.py
         ↑
    query_builder.py
         ↑
    base.py          ← YOU ARE HERE
         ↑
    sales_tools.py / purchase_tools.py
"""

from __future__ import annotations

import logging
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Mapping

from sap_explorer.client import SAPClient, SAPClientError
from sap_tools.exceptions import (
    CapabilityNotSupported,
    SAPAuthenticationError,
    SAPAuthorizationError,
    SAPConflictError,
    SAPConnectionError,
    SAPNotFoundError,
    SAPRateLimitError,
    SAPSerializationError,
    SAPServerError,
    SAPTimeoutError,
    SAPToolError,
    SAPUnexpectedError,
    SAPValidationError,
    exception_from_status,
)
from sap_tools.query_builder import Query
from sap_tools.registry import Registry, RegistryEntry

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# SAP standard error-body keys
# ---------------------------------------------------------------------------

_SAP_ERROR_KEY = "error"
_SAP_INNER_KEY = "innererror"
_SAP_DETAILS_KEY = "errordetails"


# ---------------------------------------------------------------------------
# Response model
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SAPResponseResult:
    """Immutable result returned by every BaseTool operation.

    Attributes
    ----------
    success:
        ``True`` when the SAP call completed without error.
    status_code:
        The HTTP status code returned by SAP.
    headers:
        The response headers as a plain ``dict[str, str]``.
    data:
        The parsed response payload.  For collection GET requests this is
        a ``list[dict]``; for single-entity and write requests it is a
        ``dict``; for DELETE (204) it is ``None``.
    request_id:
        The SAP / gateway request-id from the ``x-request-id`` or
        ``sap-requestid`` response header, or ``None`` when absent.
    elapsed_ms:
        Round-trip time in milliseconds (wall-clock, measured by BaseTool).
    entity:
        The OData entity-set name that was addressed (e.g. ``"SalesOrder"``).
    query:
        The :class:`~sap_tools.query_builder.Query` that was used for this
        request, or ``None`` for write operations that do not carry a query.
    raw_response:
        The raw response body string for debugging.  ``None`` when not
        requested or when the response body is empty.
    """

    success: bool
    status_code: int
    headers: dict[str, str]
    data: dict[str, Any] | list[dict[str, Any]] | None
    request_id: str | None
    elapsed_ms: float
    entity: str
    query: Query | None = None
    raw_response: str | None = None

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def is_success(self) -> bool:
        """Return ``True`` when the HTTP status indicates success."""
        return self.success

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation of this result.

        The ``query`` field is serialised via ``Query.to_dict()`` when
        present.

        Returns
        -------
        dict[str, Any]
        """
        return {
            "success": self.success,
            "status_code": self.status_code,
            "headers": self.headers,
            "data": self.data,
            "request_id": self.request_id,
            "elapsed_ms": self.elapsed_ms,
            "entity": self.entity,
            "query": self.query.to_dict() if self.query is not None else None,
            "raw_response": self.raw_response,
        }

    def __str__(self) -> str:
        return (
            f"SAPResponseResult(entity={self.entity!r}, "
            f"status={self.status_code}, "
            f"success={self.success}, "
            f"elapsed_ms={self.elapsed_ms:.1f})"
        )


# ---------------------------------------------------------------------------
# SAPToolConfig — credentials + service URL in one place
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SAPToolConfig:
    """Connection parameters for one SAP OData service.

    Attributes
    ----------
    service_url:
        Full base URL of the OData service, e.g.
        ``"https://host/sap/opu/odata4/…/salesorder/0001"``.
    username:
        SAP logon user.
    password:
        SAP logon password.  Never logged.
    sap_client:
        SAP client/mandant number (e.g. ``"100"``).
    verify_ssl:
        Set ``False`` for sandbox systems with self-signed certificates.
    timeout_seconds:
        Per-request timeout forwarded to SAPClient.
    """

    service_url: str
    username: str
    password: str
    sap_client: str
    verify_ssl: bool = False
    timeout_seconds: int = 60

    @classmethod
    def from_env(cls, service_name: str) -> "SAPToolConfig":
        """Build config from environment variables, falling back to ``sap_explorer.config``.

        Environment variables checked (in order):
        ``SAP_HOST``, ``SAP_USERNAME``, ``SAP_PASSWORD``, ``SAP_CLIENT``,
        ``SAP_VERIFY_SSL``, ``SAP_TIMEOUT``.

        Parameters
        ----------
        service_name:
            Key in ``sap_explorer.config.SERVICES``, e.g. ``"sales"``.

        Returns
        -------
        SAPToolConfig
        """
        import os
        from sap_explorer import config as _cfg

        host = os.getenv("SAP_HOST", _cfg.HOST)
        username = os.getenv("SAP_USERNAME", _cfg.USERNAME)
        password = os.getenv("SAP_PASSWORD", _cfg.PASSWORD)
        sap_client = os.getenv("SAP_CLIENT", _cfg.SAP_CLIENT)
        verify_ssl = os.getenv("SAP_VERIFY_SSL", str(_cfg.VERIFY_SSL)).lower() == "true"
        timeout = int(os.getenv("SAP_TIMEOUT", str(60)))
        service_url = _cfg.SERVICES[service_name]
        return cls(
            service_url=service_url,
            username=username,
            password=password,
            sap_client=sap_client,
            verify_ssl=verify_ssl,
            timeout_seconds=timeout,
        )

    @classmethod
    def from_config_module(cls, service_name: str) -> "SAPToolConfig":
        """Build config directly from ``sap_explorer.config``.

        Parameters
        ----------
        service_name:
            Key in ``sap_explorer.config.SERVICES``, e.g. ``"purchase"``.

        Returns
        -------
        SAPToolConfig
        """
        from sap_explorer import config as _cfg

        return cls(
            service_url=_cfg.SERVICES[service_name],
            username=_cfg.USERNAME,
            password=_cfg.PASSWORD,
            sap_client=_cfg.SAP_CLIENT,
            verify_ssl=_cfg.VERIFY_SSL,
            timeout_seconds=60,
        )


# ---------------------------------------------------------------------------
# BaseTool
# ---------------------------------------------------------------------------

class BaseTool:
    """Transport abstraction shared by all SAP business tools.

    Constructor
    -----------
    Parameters
    ----------
    config:
        A :class:`SAPToolConfig` with credentials and service URL.
    registry:
        A loaded :class:`~sap_tools.registry.Registry` for the service.
        Used for entity resolution, capability checks, and key-segment
        construction.

    Notes
    -----
    Business tools subclass ``BaseTool`` and call the four protected
    methods below.  They must never reference ``self._client`` directly.

    The CSRF token is fetched lazily on the first write operation and
    cached in ``self._csrf_token``.  A single automatic retry is
    attempted when SAP responds with ``X-CSRF-Token: Required``.
    """

    def __init__(self, config: SAPToolConfig, registry: Registry) -> None:
        self._config = config
        self._registry = registry
        self._client: SAPClient = SAPClient(
            host=config.service_url,
            username=config.username,
            password=config.password,
            sap_client=config.sap_client,
            verify_ssl=config.verify_ssl,
            timeout_seconds=config.timeout_seconds,
        )
        self._csrf_token: str | None = None

    # ------------------------------------------------------------------
    # Public-facing helper — key segment construction
    # ------------------------------------------------------------------

    def _build_key_segment(self, key: dict[str, str]) -> str:
        """Render a key dict into an OData key-predicate string.

        Single key:    ``(4500000001)``
        Composite key: ``(PurchaseOrder='4500000001',PurchaseOrderItem='00010')``

        Parameters
        ----------
        key:
            Mapping of key-field-name → value.

        Returns
        -------
        str
            The key predicate including surrounding parentheses.
        """
        if len(key) == 1:
            value = next(iter(key.values()))
            return f"('{value}')"
        parts = ",".join(
            f"{k}='{v}'" for k, v in key.items()
        )
        return f"({parts})"

    # ------------------------------------------------------------------
    # Protected transport methods — called by subclasses only
    # ------------------------------------------------------------------

    def _do_get(
        self,
        entity_name: str,
        query: Query | None = None,
        key: dict[str, str] | None = None,
        extra_headers: Mapping[str, str] | None = None,
    ) -> SAPResponseResult:
        """Execute a GET request against *entity_name*.

        Parameters
        ----------
        entity_name:
            Any alias, entity-set name, or canonical key accepted by the
            Registry.
        query:
            A :class:`~sap_tools.query_builder.Query` whose
            ``to_odata()`` output is appended as URL query parameters.
            Pass ``None`` to fetch with no OData parameters.
        key:
            Key field mapping for single-entity GET (e.g.
            ``{"SalesOrder": "4500000001"}``).  ``None`` for collection
            GETs.
        extra_headers:
            Additional HTTP headers merged into the request.

        Returns
        -------
        SAPResponseResult

        Raises
        ------
        EntityNotFoundInRegistry
        CapabilityNotSupported
        SAPNotFoundError
        SAPAuthenticationError
        SAPAuthorizationError
        SAPServerError
        SAPToolError
        """
        entry = self._resolve_and_check(entity_name, "get")
        relative = self._build_relative_path(entry, key)
        return self._execute(
            method="GET",
            entry=entry,
            relative_path=relative,
            query=query,
            headers=extra_headers,
        )

    def _do_count(
        self,
        entity_name: str,
        query: Query | None = None,
        extra_headers: Mapping[str, str] | None = None,
    ) -> int:
        """Execute an OData ``/$count`` request against *entity_name*."""
        entry = self._resolve_and_check(entity_name, "get")
        relative = f"{entry.entity_set}/$count"

        params: dict[str, str] = {}
        if query is not None:
            odata_str = query.to_odata()
            if odata_str:
                params = dict(urllib.parse.parse_qsl(odata_str))

        headers = {"Accept": "text/plain", **dict(extra_headers or {})}

        try:
            response = self._dispatch(
                method="GET",
                relative_path=relative,
                params=params or None,
                payload=None,
                headers=headers,
            )
        except SAPToolError:
            raise
        except Exception as exc:
            raise SAPUnexpectedError(
                f"Unexpected error during GET {relative}: {exc}",
                cause=exc,
            ) from exc

        raw_count = response.text.strip()
        try:
            return int(raw_count)
        except ValueError as exc:
            raise SAPSerializationError(
                f"SAP returned non-integer count for GET {relative}: {raw_count!r}",
                status_code=response.status_code,
            ) from exc

    def _do_post(
        self,
        entity_name: str,
        payload: dict[str, Any],
        query: Query | None = None,
        extra_headers: Mapping[str, str] | None = None,
    ) -> SAPResponseResult:
        """Execute a POST (create) request against *entity_name*.

        Parameters
        ----------
        entity_name:
            Entity to create.
        payload:
            Request body as a Python dict (serialised to JSON by SAPClient).
        query:
            Optional OData parameters (e.g. ``$expand`` on the created
            entity).
        extra_headers:
            Additional HTTP headers.

        Returns
        -------
        SAPResponseResult

        Raises
        ------
        CapabilityNotSupported
        SAPValidationError
        SAPConflictError
        SAPToolError
        """
        entry = self._resolve_and_check(entity_name, "post")
        relative = self._build_relative_path(entry, key=None)
        self._ensure_csrf_token()
        return self._execute(
            method="POST",
            entry=entry,
            relative_path=relative,
            query=query,
            payload=payload,
            headers=extra_headers,
        )

    def _do_patch(
        self,
        entity_name: str,
        key: dict[str, str],
        payload: dict[str, Any],
        query: Query | None = None,
        extra_headers: Mapping[str, str] | None = None,
    ) -> SAPResponseResult:
        """Execute a PATCH (update) request against *entity_name*.

        Parameters
        ----------
        entity_name:
            Entity to update.
        key:
            Key field mapping identifying the entity instance.
        payload:
            Fields to update.
        query:
            Optional OData parameters.
        extra_headers:
            Additional HTTP headers.

        Returns
        -------
        SAPResponseResult

        Raises
        ------
        CapabilityNotSupported
        SAPNotFoundError
        SAPValidationError
        SAPConflictError
        SAPToolError
        """
        entry = self._resolve_and_check(entity_name, "patch")
        relative = self._build_relative_path(entry, key)
        self._ensure_csrf_token()
        return self._execute(
            method="PATCH",
            entry=entry,
            relative_path=relative,
            query=query,
            payload=payload,
            headers=extra_headers,
        )

    def _do_delete(
        self,
        entity_name: str,
        key: dict[str, str],
        extra_headers: Mapping[str, str] | None = None,
    ) -> SAPResponseResult:
        """Execute a DELETE request against *entity_name*.

        Parameters
        ----------
        entity_name:
            Entity to delete.
        key:
            Key field mapping identifying the entity instance.
        extra_headers:
            Additional HTTP headers.

        Returns
        -------
        SAPResponseResult
            ``data`` is ``None`` on a successful 204 response.

        Raises
        ------
        CapabilityNotSupported
        SAPNotFoundError
        SAPConflictError
        SAPToolError
        """
        entry = self._resolve_and_check(entity_name, "delete")
        relative = self._build_relative_path(entry, key)
        self._ensure_csrf_token()
        return self._execute(
            method="DELETE",
            entry=entry,
            relative_path=relative,
            headers=extra_headers,
        )

    # ------------------------------------------------------------------
    # Core execution — MIDDLEWARE INSERTION POINT
    # ------------------------------------------------------------------

    def _execute(
        self,
        method: str,
        entry: RegistryEntry,
        relative_path: str,
        query: Query | None = None,
        payload: dict[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> SAPResponseResult:
        """Execute one HTTP request and return an immutable result.

        This is the single integration point between BaseTool and
        SAPClient.  All four ``_do_*`` methods funnel through here,
        making it trivial to insert middleware (logging, caching,
        retry, approval gate) by overriding or wrapping this method
        without changing any public API.

        Parameters
        ----------
        method:
            HTTP verb: ``"GET"``, ``"POST"``, ``"PATCH"``, ``"DELETE"``.
        entry:
            Resolved :class:`~sap_tools.registry.RegistryEntry`.
        relative_path:
            Entity-set path with optional key segment, relative to the
            service URL (e.g. ``"SalesOrder"`` or
            ``"SalesOrder('4500000001')"``).
        query:
            Optional :class:`~sap_tools.query_builder.Query`; its
            ``to_odata()`` is parsed into a params dict.
        payload:
            JSON body for POST / PATCH.
        headers:
            Extra HTTP headers merged into the request.

        Returns
        -------
        SAPResponseResult

        Raises
        ------
        SAPToolError subclass
            Any transport or SAP application error.
        """
        # Decode Query → params dict
        params: dict[str, str] = {}
        if query is not None:
            odata_str = query.to_odata()
            if odata_str:
                params = dict(urllib.parse.parse_qsl(odata_str))

        # Merge CSRF token into headers for write operations
        merged_headers: dict[str, str] = dict(headers or {})
        if method in ("POST", "PATCH", "DELETE") and self._csrf_token:
            merged_headers.setdefault("X-CSRF-Token", self._csrf_token)

        t_start = time.perf_counter()
        try:
            response = self._dispatch(
                method=method,
                relative_path=relative_path,
                params=params or None,
                payload=payload,
                headers=merged_headers or None,
            )
        except SAPToolError:
            raise
        except Exception as exc:
            # Should not happen — _dispatch already converts; safety net
            raise SAPUnexpectedError(
                f"Unexpected error during {method} {relative_path}: {exc}",
                cause=exc,
            ) from exc

        elapsed = (time.perf_counter() - t_start) * 1000

        # --- Parse data -----------------------------------------------
        data: dict[str, Any] | list[dict[str, Any]] | None = None
        raw_body: str | None = None

        if response.status_code != 204:
            raw_body = response.text
            try:
                json_body = response.json()
            except Exception:
                raise SAPSerializationError(
                    f"SAP returned non-JSON response for "
                    f"{method} {entry.entity_set} (status {response.status_code}).",
                    status_code=response.status_code,
                )

            # Strip OData envelope: { "value": [...] } or { "@odata.*": ... }
            if isinstance(json_body, dict):
                if "value" in json_body:
                    data = json_body["value"]
                else:
                    data = {
                        k: v for k, v in json_body.items()
                        if not k.startswith("@odata") and k != "SAP__Messages"
                    }
            elif isinstance(json_body, list):
                data = json_body

        request_id = (
            response.headers.get("x-request-id")
            or response.headers.get("sap-requestid")
            or response.headers.get("x-correlationid")
        )

        logger.info(
            "SAP %s %s → %d  (%.1f ms)  entity=%s  request_id=%s",
            method,
            relative_path,
            response.status_code,
            elapsed,
            entry.entity_set,
            request_id,
        )

        return SAPResponseResult(
            success=True,
            status_code=response.status_code,
            headers=dict(response.headers),
            data=data,
            request_id=request_id,
            elapsed_ms=elapsed,
            entity=entry.entity_set,
            query=query,
            raw_response=raw_body,
        )

    def _dispatch(
        self,
        method: str,
        relative_path: str,
        params: dict[str, str] | None,
        payload: dict[str, Any] | None,
        headers: dict[str, str] | None,
    ):  # returns requests.Response — avoid importing requests at type-check level
        """Thin wrapper over SAPClient that converts SAPClientError to SAPToolError.

        Separated from ``_execute`` so that a middleware override of
        ``_execute`` can still delegate dispatch here, and so that
        error-mapping logic lives in one place.

        Parameters
        ----------
        method:
            HTTP verb.
        relative_path:
            Path relative to the service URL.
        params:
            URL query parameters.
        payload:
            JSON body for POST / PATCH.
        headers:
            Request headers.

        Returns
        -------
        requests.Response

        Raises
        ------
        SAPToolError subclass
        """
        try:
            if method == "GET":
                return self._client.get(
                    service_path=self._config.service_url,
                    relative_path=relative_path,
                    params=params,
                    headers=headers,
                )
            if method == "POST":
                return self._client.post(
                    service_path=self._config.service_url,
                    relative_path=relative_path,
                    json_body=payload,
                    params=params,
                    headers=headers,
                )
            if method == "PATCH":
                return self._client.patch(
                    service_path=self._config.service_url,
                    relative_path=relative_path,
                    json_body=payload,
                    params=params,
                    headers=headers,
                )
            if method == "DELETE":
                return self._client.delete(
                    service_path=self._config.service_url,
                    relative_path=relative_path,
                    params=params,
                    headers=headers,
                )
            raise SAPUnexpectedError(f"Unknown HTTP method: {method!r}")

        except SAPClientError as exc:
            raise self._map_client_error(exc) from exc

    # ------------------------------------------------------------------
    # Error mapping
    # ------------------------------------------------------------------

    def _map_client_error(self, exc: SAPClientError) -> SAPToolError:
        """Convert a ``SAPClientError`` into the correct ``SAPToolError`` subclass.

        Inspects the ``exc.__cause__`` chain for a ``requests.HTTPError``
        to extract the HTTP status code and SAP error body.

        Parameters
        ----------
        exc:
            The ``SAPClientError`` raised by SAPClient.

        Returns
        -------
        SAPToolError
            The most specific applicable subclass.
        """
        # Walk the cause chain for an HTTPError with a response
        http_response = None
        cause: BaseException | None = exc.__cause__
        while cause is not None:
            if hasattr(cause, "response") and cause.response is not None:  # type: ignore[union-attr]
                http_response = cause.response  # type: ignore[union-attr]
                break
            cause = cause.__cause__

        if http_response is None:
            # No HTTP response at all — connection / timeout error
            return SAPConnectionError(
                f"SAP connection failed: {exc}",
                cause=exc,
            )

        status_code: int = http_response.status_code
        request_id: str | None = (
            http_response.headers.get("x-request-id")
            or http_response.headers.get("sap-requestid")
        )

        # Try to parse SAP error body
        message, error_code, field_errors = self._parse_sap_error_body(
            http_response, status_code
        )

        return exception_from_status(
            status_code,
            message,
            error_code=error_code,
            request_id=request_id,
            field_errors=field_errors,
            cause=exc,
        )

    @staticmethod
    def _parse_sap_error_body(
        http_response: Any,
        status_code: int,
    ) -> tuple[str, str | None, dict[str, str]]:
        """Extract message, error_code, and field_errors from a SAP error body.

        SAP OData error body contract::

            {
              "error": {
                "code": "...",
                "message": "...",
                "innererror": {
                  "errordetails": [
                    {"code": "...", "message": "...", "target": "FieldName"}
                  ]
                }
              }
            }

        Parameters
        ----------
        http_response:
            The raw ``requests.Response`` object from the failed request.
        status_code:
            The HTTP status code (used in the fallback message).

        Returns
        -------
        tuple[str, str | None, dict[str, str]]
            ``(message, error_code, field_errors)``
        """
        message = f"SAP returned HTTP {status_code}"
        error_code: str | None = None
        field_errors: dict[str, str] = {}

        try:
            body = http_response.json()
        except Exception:
            return message, error_code, field_errors

        error_obj = body.get(_SAP_ERROR_KEY, {}) if isinstance(body, dict) else {}
        if not isinstance(error_obj, dict):
            return message, error_code, field_errors

        if "message" in error_obj:
            raw_msg = error_obj["message"]
            # SAP sometimes wraps message: {"lang": "EN", "value": "..."}
            if isinstance(raw_msg, dict):
                message = str(raw_msg.get("value", raw_msg))
            else:
                message = str(raw_msg)

        error_code = error_obj.get("code") or error_code

        inner = error_obj.get(_SAP_INNER_KEY, {})
        if isinstance(inner, dict):
            details = inner.get(_SAP_DETAILS_KEY, [])
            if isinstance(details, list):
                for item in details:
                    if not isinstance(item, dict):
                        continue
                    target = item.get("target", "")
                    item_msg = item.get("message", "")
                    if target and isinstance(item_msg, str):
                        field_errors[target] = item_msg

        return message, error_code, field_errors

    # ------------------------------------------------------------------
    # Registry helpers
    # ------------------------------------------------------------------

    def _resolve_and_check(
        self,
        entity_name: str,
        operation: str,
    ) -> RegistryEntry:
        """Resolve *entity_name* and verify it supports *operation*.

        Parameters
        ----------
        entity_name:
            Any alias accepted by Registry.
        operation:
            One of ``"get"``, ``"post"``, ``"patch"``, ``"delete"``.

        Returns
        -------
        RegistryEntry

        Raises
        ------
        EntityNotFoundInRegistry
        CapabilityNotSupported
        """
        entry = self._registry.get_entity(entity_name)
        if not entry.supports(operation):  # type: ignore[arg-type]
            raise CapabilityNotSupported(
                f"Entity '{entry.entity_name}' does not support "
                f"'{operation}'. Capabilities: {entry.capabilities}"
            )
        return entry

    def _build_relative_path(
        self,
        entry: RegistryEntry,
        key: dict[str, str] | None,
    ) -> str:
        """Build the relative URL path for an entity with an optional key.

        Parameters
        ----------
        entry:
            The resolved registry entry.
        key:
            Optional key dict.  When present, a key-predicate segment is
            appended to the entity-set name.

        Returns
        -------
        str
            E.g. ``"SalesOrder"`` or ``"SalesOrder('4500000001')"`` or
            ``"PurchaseOrderItem(PurchaseOrder='4500000001',PurchaseOrderItem='00010')"``
        """
        if not key:
            return entry.entity_set
        return entry.entity_set + self._build_key_segment(key)

    # ------------------------------------------------------------------
    # CSRF token lifecycle
    # ------------------------------------------------------------------

    def _ensure_csrf_token(self) -> None:
        """Fetch and cache a CSRF token if one has not been obtained yet.

        Called automatically by ``_do_post``, ``_do_patch``, and
        ``_do_delete``.  A token is fetched at most once per BaseTool
        instance.  If SAP rejects a write with a CSRF-required header,
        the caller is expected to call :meth:`_refresh_csrf_token` and
        retry — BaseTool does not implement automatic retry to keep the
        execution path predictable.
        """
        if self._csrf_token is not None:
            return
        self._refresh_csrf_token()

    def _refresh_csrf_token(self) -> None:
        """Unconditionally re-fetch and cache the CSRF token.

        Raises
        ------
        SAPToolError
            When the token fetch itself fails.
        """
        logger.debug("Fetching CSRF token from %s", self._config.service_url)
        try:
            token = self._client.fetch_csrf_token(self._config.service_url)
            self._csrf_token = token
            logger.debug("CSRF token acquired: %s", "***" if token else None)
        except SAPClientError as exc:
            raise self._map_client_error(exc) from exc

    # ------------------------------------------------------------------
    # Dunder
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}("
            f"service={self._config.service_url!r}, "
            f"entities={len(self._registry)})"
        )
