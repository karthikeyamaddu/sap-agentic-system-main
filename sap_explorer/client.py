"""SAP OData HTTP communication layer."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
import time
from typing import Any, Mapping
from urllib.parse import urljoin

import requests
from requests import Response, Session
from requests.auth import HTTPBasicAuth
import urllib3

logger = logging.getLogger(__name__)


class SAPClientError(RuntimeError):
    """Raised when SAP communication fails."""


@dataclass(slots=True)
class SAPClient:
    """HTTP client for SAP OData services.

    This class is intentionally limited to transport concerns. It authenticates,
    manages a session, builds service URLs, and returns raw HTTP/JSON responses.
    XML parsing belongs to ``metadata.py``.
    """

    host: str
    username: str
    password: str
    sap_client: str | None = None
    timeout_seconds: int = 60
    verify_ssl: bool = True
    retry_attempts: int = 3
    retry_backoff_seconds: float = 1.0
    default_headers: Mapping[str, str] = field(
        default_factory=lambda: {
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
    )
    session: Session = field(default_factory=requests.Session, init=False)

    def __post_init__(self) -> None:
        """Initialize the authenticated HTTP session."""

        self.host = self.host.rstrip("/") + "/"
        self.session.auth = HTTPBasicAuth(self.username, self.password)
        self.session.headers.update(self.default_headers)
        self.session.verify = self.verify_ssl
        if not self.verify_ssl:
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    def get(
        self,
        service_path: str,
        relative_path: str = "",
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Response:
        """Send a GET request to an SAP OData endpoint."""

        return self._request("GET", service_path, relative_path, params=params, headers=headers)

    def post(
        self,
        service_path: str,
        relative_path: str = "",
        json_body: Mapping[str, Any] | None = None,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Response:
        """Send a POST request to an SAP OData endpoint."""

        return self._request(
            "POST",
            service_path,
            relative_path,
            json_body=json_body,
            params=params,
            headers=headers,
        )

    def patch(
        self,
        service_path: str,
        relative_path: str = "",
        json_body: Mapping[str, Any] | None = None,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Response:
        """Send a PATCH request to an SAP OData endpoint."""

        return self._request(
            "PATCH",
            service_path,
            relative_path,
            json_body=json_body,
            params=params,
            headers=headers,
        )

    def delete(
        self,
        service_path: str,
        relative_path: str = "",
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Response:
        """Send a DELETE request to an SAP OData endpoint."""

        return self._request("DELETE", service_path, relative_path, params=params, headers=headers)

    def download_metadata(self, service_path: str) -> str:
        """Download raw OData metadata XML for a service."""

        response = self.get(
            service_path,
            "$metadata",
            headers={"Accept": "application/xml"},
        )
        return response.text

    def download_service_document(self, service_path: str) -> dict[str, Any]:
        """Download the OData service document as JSON."""

        response = self.get(service_path)
        data = response.json()
        if not isinstance(data, dict):
            raise SAPClientError("Service document response was not a JSON object.")
        return data

    def fetch_csrf_token(self, service_path: str) -> str | None:
        """Fetch a CSRF token for write operations when required by SAP."""

        response = self.get(service_path, headers={"X-CSRF-Token": "Fetch"})
        return response.headers.get("X-CSRF-Token")

    def _request(
        self,
        method: str,
        service_path: str,
        relative_path: str = "",
        json_body: Mapping[str, Any] | None = None,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Response:
        """Execute an HTTP request and raise a domain-specific exception on failure."""

        request_params = dict(params or {})
        if self.sap_client:
            request_params.setdefault("sap-client", self.sap_client)

        url = self._build_url(service_path, relative_path)
        attempts = max(1, self.retry_attempts)
        last_exc: requests.RequestException | None = None

        for attempt in range(1, attempts + 1):
            try:
                logger.debug("SAP %s %s", method, url)
                response = self.session.request(
                    method=method,
                    url=url,
                    params=request_params or None,
                    json=json_body,
                    headers=dict(headers or {}),
                    timeout=self.timeout_seconds,
                )
                response.raise_for_status()
                return response
            except (requests.ConnectionError, requests.Timeout) as exc:
                last_exc = exc
                if attempt >= attempts:
                    break
                delay = self.retry_backoff_seconds * attempt
                logger.warning(
                    "Transient SAP request failure; retrying: method=%s url=%s "
                    "attempt=%d/%d delay=%.1fs error=%s",
                    method,
                    url,
                    attempt,
                    attempts,
                    delay,
                    exc,
                )
                time.sleep(delay)
            except requests.RequestException as exc:
                status = exc.response.status_code if exc.response is not None else "unknown"
                logger.exception("SAP request failed: method=%s url=%s status=%s", method, url, status)
                raise SAPClientError(f"SAP request failed: {method} {url} status={status}") from exc

        status = last_exc.response.status_code if last_exc and last_exc.response is not None else "unknown"
        logger.error(
            "SAP request failed after %d attempt(s): method=%s url=%s status=%s error=%s",
            attempts,
            method,
            url,
            status,
            last_exc,
        )
        raise SAPClientError(f"SAP request failed: {method} {url} status={status}") from last_exc

    def _build_url(self, service_path: str, relative_path: str = "") -> str:
        """Build an absolute SAP OData URL from configured host and service path."""

        if service_path.startswith(("http://", "https://")):
            base_url = service_path.rstrip("/") + "/"
            return urljoin(base_url, relative_path.lstrip("/"))

        normalized_service = service_path.strip("/")
        base_url = urljoin(self.host, f"{normalized_service}/")
        return urljoin(base_url, relative_path.lstrip("/"))
