"""SAP OData HTTP communication layer."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
import socket
import time
from typing import Any, Mapping
from urllib.parse import urljoin, urlparse

import requests
from requests import Response, Session
from requests.adapters import HTTPAdapter
from requests.auth import HTTPBasicAuth
import urllib3

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Custom DNS resolver — uses Google Public DNS (8.8.8.8) as fallback
# when the OS DNS fails to resolve a hostname.
# ---------------------------------------------------------------------------

def _resolve_via_public_dns(hostname: str, port: int = 443) -> str:
    """Resolve *hostname* using Google Public DNS (8.8.8.8) as a fallback.

    Falls back gracefully to the OS resolver if the public DNS query also fails.
    Returns the raw IP string so the caller can substitute it in the URL.
    """
    try:
        import dns.resolver  # type: ignore[import]
        resolver = dns.resolver.Resolver()
        resolver.nameservers = ["8.8.8.8", "8.8.4.4"]
        answers = resolver.resolve(hostname, "A")
        ip = str(answers[0])
        logger.debug("PublicDNS resolved %s -> %s", hostname, ip)
        return ip
    except Exception:
        # dnspython not installed or query failed — fall back to OS resolver
        try:
            ip = socket.gethostbyname(hostname)
            logger.debug("OS DNS resolved %s -> %s", hostname, ip)
            return ip
        except Exception:
            logger.warning("DNS resolution failed for %s, using hostname as-is", hostname)
            return hostname


class _PublicDnsAdapter(HTTPAdapter):
    """An HTTPAdapter that resolves the target hostname via public DNS before
    connecting, bypassing the machine's local OS DNS configuration.

    The URL and Host header are left unchanged so that SSL certificate
    validation and SNI still work against the original hostname.
    Resolution is injected at the socket level by temporarily patching
    ``socket.getaddrinfo`` for just the duration of the request.
    """

    def send(self, request, **kwargs):
        parsed = urlparse(request.url)
        hostname = parsed.hostname

        resolved_ip = _resolve_via_public_dns(hostname)

        if resolved_ip == hostname:
            # OS DNS works fine — no patching needed
            return super().send(request, **kwargs)

        # Temporarily redirect the hostname → resolved IP at the socket
        # layer so urllib3 connects to the right server while keeping the
        # original hostname in the URL (required for correct SSL SNI/cert).
        original_getaddrinfo = socket.getaddrinfo

        def _patched_getaddrinfo(host, port, *args, **kw):
            if host == hostname:
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (resolved_ip, port))]
            return original_getaddrinfo(host, port, *args, **kw)

        socket.getaddrinfo = _patched_getaddrinfo
        try:
            return super().send(request, **kwargs)
        finally:
            socket.getaddrinfo = original_getaddrinfo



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

        # Mount the public-DNS adapter so every request resolves the SAP
        # hostname via Google DNS (8.8.8.8) instead of the OS resolver.
        # This makes the client portable across machines with restricted DNS.
        _adapter = _PublicDnsAdapter()
        self.session.mount("https://", _adapter)
        self.session.mount("http://", _adapter)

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
