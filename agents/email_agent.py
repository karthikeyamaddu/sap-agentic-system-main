"""
agents/email_agent.py
=====================
The EmailAgent is the enterprise delivery engine for the AI Copilot.

It has exactly ONE responsibility: generate and send professional emails.
It performs NO SAP queries, NO planning, NO orchestration, and NO routing.

It receives already-generated content (typically from the FormatterAgent or
a LangGraph pipeline node), generates a professional subject and body via the
LLM, and delivers the message over SMTP using only the Python standard library.

Design Decisions
----------------
- Subclasses BaseAgent so it participates in the standard agent lifecycle.
- EmailRequest and EmailResult are frozen immutable dataclasses.
- SMTP configuration is read exclusively from environment variables —
  no credentials are ever hardcoded.
- The SMTP transport is abstracted behind a thin helper so Outlook, SES,
  SendGrid, and Mailgun can be supported later without public API changes.
- Markdown → plain-text conversion uses a minimal regex approach; no third-
  party libraries are required.
- All locking uses threading.Lock so the agent is safe under concurrent use
  by LangGraph nodes or a SchedulerAgent.
- plan() / execute() / run() honour the BaseAgent contract.

SMTP environment variables
--------------------------
SMTP_HOST         SMTP server hostname  (default: smtp.gmail.com)
SMTP_PORT         SMTP port             (default: 587)
SMTP_USERNAME     Authentication username
SMTP_PASSWORD     Authentication password / app password
SMTP_USE_TLS      "true" | "false"     (default: true)

Example
-------
>>> agent = EmailAgent(provider=p, prompt_manager=pm)
>>> result = agent.run(
...     EmailRequest(
...         recipient="manager@example.com",
...         content="Here are the latest 5 Purchase Orders ...",
...         subject_hint="Latest Purchase Orders Report",
...     )
... )
>>> result.success
True
"""
from __future__ import annotations

import json
import logging
import os
import re
import smtplib
import threading
import time
import uuid
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Any, Mapping, Sequence

from agents.base_agent import BaseAgent
from llm.base import BaseLLMProvider
from llm.models import (
    FinishReason,
    GenerationConfig,
    LLMRequest,
    LLMResponse,
    ResponseFormat,
    TokenUsage,
)
from llm.prompt_manager import PromptManager


# ---------------------------------------------------------------------------
# SMTP defaults — overridable via environment variables
# ---------------------------------------------------------------------------

_DEFAULT_SMTP_HOST: str = "smtp.gmail.com"
_DEFAULT_SMTP_PORT: int = 587
_DEFAULT_USE_TLS: bool = True


# ---------------------------------------------------------------------------
# Immutable Value Objects
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EmailRequest:
    """Immutable request object describing a single email to be sent.

    Attributes
    ----------
    recipient:
        Primary recipient address, e.g. ``"user@example.com"``.
    content:
        The pre-generated content to include in the email body.
        This is the *only* source of facts; the LLM must not invent extras.
    subject_hint:
        Optional hint for the LLM when generating the subject line.
        The LLM may refine but should respect the intent of this hint.
    cc:
        Carbon-copy recipients.  Empty tuple by default.
    bcc:
        Blind-carbon-copy recipients.  Empty tuple by default.
    subject:
        If a fully formed subject is supplied, ``generate_email()`` will
        skip LLM subject generation and use this directly.  ``None`` means
        the LLM generates the subject.
    sender_context:
        Optional context about the sender (role, department, etc.) that the
        LLM may use to shape the greeting and closing.
    instructions:
        Additional formatting or tone instructions for the LLM.
    attachments:
        Tuple of attachment metadata dicts (paths are not resolved here;
        this is metadata only for future use).  Each dict should have at
        least ``{"filename": "...", "content_type": "..."}``.
    metadata:
        Arbitrary caller-defined metadata, not sent in the email.
    request_id:
        Unique identifier for this request.  Auto-generated when not provided.
    timestamp:
        UTC wall-clock seconds at which this request was created.
    """

    recipient: str
    content: str
    subject_hint: str = ""
    cc: tuple[str, ...] = ()
    bcc: tuple[str, ...] = ()
    subject: str | None = None
    sender_context: str = ""
    instructions: str = ""
    attachments: tuple[Mapping[str, Any], ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)
    request_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "recipient": self.recipient,
            "content": self.content,
            "subject_hint": self.subject_hint,
            "cc": list(self.cc),
            "bcc": list(self.bcc),
            "subject": self.subject,
            "sender_context": self.sender_context,
            "instructions": self.instructions,
            "attachments": [dict(a) for a in self.attachments],
            "metadata": dict(self.metadata),
            "request_id": self.request_id,
            "timestamp": self.timestamp,
        }

    def __repr__(self) -> str:
        return (
            f"EmailRequest("
            f"recipient={self.recipient!r}, "
            f"request_id={self.request_id!r}, "
            f"subject_hint={self.subject_hint!r})"
        )


@dataclass(frozen=True)
class EmailResult:
    """Immutable result returned after an email send attempt.

    Attributes
    ----------
    success:
        ``True`` when the email was accepted by the SMTP server.
    message_id:
        The ``Message-ID`` header value assigned to the sent email, or
        an empty string on failure.
    recipient:
        The primary recipient address.
    subject:
        The final subject line used (generated or pre-supplied).
    body:
        The final body text sent.
    sent_timestamp:
        UTC wall-clock seconds at which the send was attempted.
    error:
        Error description when ``success is False``.  Empty string on success.
    request_id:
        The ``request_id`` from the originating :class:`EmailRequest`.
    metadata:
        Additional metadata (latency_ms, smtp_host, etc.).
    """

    success: bool
    message_id: str
    recipient: str
    subject: str
    body: str
    sent_timestamp: float
    error: str
    request_id: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "success": self.success,
            "message_id": self.message_id,
            "recipient": self.recipient,
            "subject": self.subject,
            "body": self.body,
            "sent_timestamp": self.sent_timestamp,
            "error": self.error,
            "request_id": self.request_id,
            "metadata": dict(self.metadata),
        }

    def __repr__(self) -> str:
        return (
            f"EmailResult("
            f"success={self.success}, "
            f"recipient={self.recipient!r}, "
            f"subject={self.subject!r}, "
            f"request_id={self.request_id!r})"
        )


# ---------------------------------------------------------------------------
# SMTP Configuration
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SMTPConfig:
    """Immutable SMTP transport configuration loaded from the environment.

    All fields have sensible defaults so the agent can start without any
    environment variables set (useful for testing with mocked SMTP).

    Attributes
    ----------
    host:
        SMTP server hostname.  Default: ``smtp.gmail.com``.
    port:
        SMTP server port.  Default: ``587``.
    username:
        Authentication username.  Empty string means no auth.
    password:
        Authentication password / app password.  Empty string means no auth.
    use_tls:
        When ``True``, ``STARTTLS`` is negotiated after connecting.
        Default: ``True``.
    """

    host: str = _DEFAULT_SMTP_HOST
    port: int = _DEFAULT_SMTP_PORT
    username: str = ""
    password: str = ""
    use_tls: bool = _DEFAULT_USE_TLS

    @classmethod
    def from_env(cls) -> "SMTPConfig":
        """Load SMTP configuration from environment variables.

        Environment variables
        ---------------------
        SMTP_HOST       : str   (default: smtp.gmail.com)
        SMTP_PORT       : int   (default: 587)
        SMTP_USERNAME   : str   (default: "")
        SMTP_PASSWORD   : str   (default: "")
        SMTP_USE_TLS    : bool  "true" | "false"  (default: "true")

        Returns
        -------
        SMTPConfig
            Populated configuration object.
        """
        host = os.environ.get("SMTP_HOST", _DEFAULT_SMTP_HOST)
        port_str = os.environ.get("SMTP_PORT", str(_DEFAULT_SMTP_PORT))
        username = os.environ.get("SMTP_USERNAME", "")
        password = os.environ.get("SMTP_PASSWORD", "")
        use_tls_str = os.environ.get("SMTP_USE_TLS", "true").lower()

        try:
            port = int(port_str)
        except ValueError:
            port = _DEFAULT_SMTP_PORT

        use_tls = use_tls_str not in ("false", "0", "no", "off")

        return cls(
            host=host,
            port=port,
            username=username,
            password=password,
            use_tls=use_tls,
        )

    def to_dict(self) -> dict[str, Any]:
        """Return a safe dict — password is masked."""
        return {
            "host": self.host,
            "port": self.port,
            "username": self.username,
            "password": "***" if self.password else "",
            "use_tls": self.use_tls,
        }


# ---------------------------------------------------------------------------
# Markdown → Plain-text conversion helper
# ---------------------------------------------------------------------------

_MD_HEADING_RE = re.compile(r"^#{1,6}\s+", re.MULTILINE)
_MD_BOLD_RE = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
_MD_ITALIC_RE = re.compile(r"\*(.+?)\*|_(.+?)_")
_MD_CODE_RE = re.compile(r"`(.+?)`")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_MD_BULLET_RE = re.compile(r"^\s*[-*+]\s+", re.MULTILINE)
_MD_HR_RE = re.compile(r"^[-*_]{3,}\s*$", re.MULTILINE)
_MD_EXTRA_BLANK_RE = re.compile(r"\n{3,}")


def _markdown_to_plain(text: str) -> str:
    """Convert Markdown-formatted text to plain text.

    This is a lightweight, regex-only converter. It handles the most
    common Markdown patterns used in SAP copilot formatted output:
    headings, bold/italic, inline code, links, bullet points, and
    horizontal rules.  It does NOT handle HTML, tables, or nested lists.

    Parameters
    ----------
    text:
        Input Markdown string.

    Returns
    -------
    str
        Plain-text version suitable for email bodies.
    """
    text = _MD_HEADING_RE.sub("", text)
    text = _MD_BOLD_RE.sub(lambda m: m.group(1) or m.group(2), text)
    text = _MD_ITALIC_RE.sub(lambda m: m.group(1) or m.group(2), text)
    text = _MD_CODE_RE.sub(r"\1", text)
    text = _MD_LINK_RE.sub(r"\1", text)
    text = _MD_BULLET_RE.sub("• ", text)
    text = _MD_HR_RE.sub("", text)
    text = _MD_EXTRA_BLANK_RE.sub("\n\n", text)
    return text.strip()


# ---------------------------------------------------------------------------
# EmailAgent
# ---------------------------------------------------------------------------


class EmailAgent(BaseAgent):
    """Enterprise email generation and delivery agent.

    Responsibilities
    ----------------
    - Accept pre-generated content as input.
    - Use the LLM (via PromptManager) to generate a professional subject
      and body.
    - Deliver the email over SMTP using only the Python standard library.
    - Return an immutable :class:`EmailResult`.

    Non-Responsibilities
    --------------------
    This agent MUST NOT:
    - Execute SAP queries.
    - Call PlannerAgent or SupervisorAgent.
    - Perform routing or orchestration.
    - Invent facts not present in the provided content.

    Thread Safety
    -------------
    All SMTP sends use a per-call context; no shared mutable SMTP state
    exists.  The ``threading.Lock`` guards only the SMTP config cache.

    Parameters
    ----------
    provider:
        LLM provider for subject/body generation.
    prompt_manager:
        PromptManager for rendering ``email_system`` and ``email`` templates.
    smtp_config:
        Optional pre-built :class:`SMTPConfig`.  When ``None`` (default),
        configuration is loaded from environment variables on first use.
    """

    def __init__(
        self,
        provider: BaseLLMProvider,
        prompt_manager: PromptManager,
        smtp_config: SMTPConfig | None = None,
    ) -> None:
        super().__init__(
            name="email",
            description=(
                "Generates professional emails and delivers them via SMTP. "
                "Does NOT perform SAP queries, planning, or orchestration."
            ),
            provider=provider,
            prompt_manager=prompt_manager,
        )
        self._smtp_config: SMTPConfig | None = smtp_config
        self._config_lock: threading.Lock = threading.Lock()
        self._logger.debug("EmailAgent initialised.")

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def smtp_config(self) -> SMTPConfig:
        """Return the SMTP configuration, loading from env if not yet set."""
        with self._config_lock:
            if self._smtp_config is None:
                self._smtp_config = SMTPConfig.from_env()
                self._logger.debug(
                    f"Loaded SMTP config: host={self._smtp_config.host}, "
                    f"port={self._smtp_config.port}, "
                    f"use_tls={self._smtp_config.use_tls}"
                )
            return self._smtp_config

    # ------------------------------------------------------------------
    # Core Public API
    # ------------------------------------------------------------------

    def generate_email(self, email_request: EmailRequest) -> tuple[str, str]:
        """Generate a professional subject line and email body via the LLM.

        When ``email_request.subject`` is already provided, only the body
        is generated by the LLM and the supplied subject is returned as-is.

        Parameters
        ----------
        email_request:
            The immutable :class:`EmailRequest` containing content, hints,
            and context for the LLM.

        Returns
        -------
        tuple[str, str]
            ``(subject, body)`` — both as plain-text strings.

        Raises
        ------
        Exception
            Any LLM error propagated from :meth:`BaseAgent.generate_json`.
        """
        req_id = email_request.request_id
        self._logger.info(
            f"[{req_id}] Generating email for recipient={email_request.recipient!r}."
        )

        # Render system prompt (fallback if template absent)
        try:
            system_prompt = self.render_prompt("email_system")
        except Exception:
            system_prompt = (
                "You are an enterprise email assistant. Generate professional "
                "emails. Never invent facts. Return JSON with 'subject' and 'body'."
            )

        # Render user prompt from template (fallback if template absent)
        recipients_str = email_request.recipient
        if email_request.cc:
            recipients_str += f" (CC: {', '.join(email_request.cc)})"

        try:
            user_prompt = self.render_prompt(
                "email",
                recipients=recipients_str,
                subject_hint=email_request.subject_hint or "No hint provided",
                sender_context=email_request.sender_context or "Enterprise SAP Copilot",
                content=email_request.content,
                instructions=email_request.instructions or "None",
            )
        except Exception:
            # Minimal fallback if the template is missing
            user_prompt = (
                f"Generate a professional enterprise email for: {recipients_str}\n\n"
                f"Content:\n{email_request.content}\n\n"
                f"Return JSON with 'subject' and 'body'."
            )

        llm_req = LLMRequest(
            user_prompt=user_prompt,
            system_prompt=system_prompt,
            request_id=req_id,
            generation_config=GenerationConfig(response_format=ResponseFormat.JSON),
            metadata={"agent": "email", "recipient": email_request.recipient},
        )

        resp = self.generate_json(llm_req)

        # Parse the JSON response
        try:
            data = json.loads(resp.text or "{}")
            subject = data.get("subject", "").strip()
            body = data.get("body", "").strip()
        except (json.JSONDecodeError, AttributeError):
            # Graceful fallback — use raw text as body
            self._logger.warning(
                f"[{req_id}] LLM response was not valid JSON; using raw text as body."
            )
            subject = email_request.subject_hint or "Notification"
            body = resp.text or email_request.content

        # If caller supplied a subject, honour it
        if email_request.subject:
            subject = email_request.subject

        # Ensure non-empty values
        if not subject:
            subject = email_request.subject_hint or "Notification"
        if not body:
            body = email_request.content

        self._logger.info(
            f"[{req_id}] Email generated: subject={subject!r}, "
            f"body_length={len(body)} chars."
        )
        return subject, body

    def send(
        self,
        email_request: EmailRequest,
        subject: str,
        body: str,
    ) -> EmailResult:
        """Send an email over SMTP and return an immutable :class:`EmailResult`.

        Uses only the Python standard library (``smtplib`` +
        ``email.message.EmailMessage``).  Supports STARTTLS when
        ``smtp_config.use_tls`` is ``True``, and plain (no TLS) otherwise.
        Credentials are used only when ``smtp_config.username`` is non-empty.

        Parameters
        ----------
        email_request:
            The original request (carries recipient, CC, BCC, metadata).
        subject:
            Final subject line (from :meth:`generate_email` or pre-supplied).
        body:
            Final email body text.

        Returns
        -------
        EmailResult
            Immutable result with ``success``, ``message_id``, and
            error details if any.
        """
        req_id = email_request.request_id
        t_start = time.perf_counter()
        sent_ts = time.time()
        cfg = self.smtp_config

        self._logger.info(
            f"[{req_id}] Sending email to {email_request.recipient!r} "
            f"via {cfg.host}:{cfg.port} (tls={cfg.use_tls})."
        )

        # Build the EmailMessage
        msg = EmailMessage()
        msg["Subject"] = subject
        sender_email = cfg.username or "noreply@enterprise-copilot.local"
        msg["From"] = f'"Enterprise SAP Copilot" <{sender_email}>'
        msg["To"] = email_request.recipient

        if email_request.cc:
            msg["Cc"] = ", ".join(email_request.cc)
        if email_request.bcc:
            msg["Bcc"] = ", ".join(email_request.bcc)

        # Generate a valid, compliant Message-ID to prevent spam filtering
        import email.utils
        message_id = email.utils.make_msgid(idstring=str(req_id)[:8])
        msg["Message-ID"] = message_id

        # Convert Markdown → plain text for email body
        plain_body = _markdown_to_plain(body)
        msg.set_content(plain_body)

        # Attempt SMTP delivery
        try:
            if cfg.use_tls:
                smtp_cls = smtplib.SMTP
            else:
                smtp_cls = smtplib.SMTP

            with smtp_cls(cfg.host, cfg.port, timeout=30) as server:
                if cfg.use_tls:
                    server.ehlo()
                    server.starttls()
                    server.ehlo()
                if cfg.username and cfg.password:
                    server.login(cfg.username, cfg.password)
                server.send_message(msg)

            elapsed_ms = (time.perf_counter() - t_start) * 1000
            self._logger.info(
                f"[{req_id}] Email delivered in {elapsed_ms:.1f}ms. "
                f"message_id={message_id!r}"
            )
            return EmailResult(
                success=True,
                message_id=message_id,
                recipient=email_request.recipient,
                subject=subject,
                body=plain_body,
                sent_timestamp=sent_ts,
                error="",
                request_id=req_id,
                metadata={
                    "latency_ms": elapsed_ms,
                    "smtp_host": cfg.host,
                    "smtp_port": cfg.port,
                    "cc": list(email_request.cc),
                    "bcc": list(email_request.bcc),
                },
            )

        except smtplib.SMTPAuthenticationError as exc:
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            err = f"SMTP authentication failed: {exc}"
            self._logger.error(f"[{req_id}] {err}")
            return self._failure_result(
                email_request, subject, plain_body, sent_ts, elapsed_ms, err
            )

        except smtplib.SMTPRecipientsRefused as exc:
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            err = f"SMTP recipients refused: {exc.recipients}"
            self._logger.error(f"[{req_id}] {err}")
            return self._failure_result(
                email_request, subject, plain_body, sent_ts, elapsed_ms, err
            )

        except smtplib.SMTPException as exc:
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            err = f"SMTP error: {exc}"
            self._logger.error(f"[{req_id}] {err}")
            return self._failure_result(
                email_request, subject, plain_body, sent_ts, elapsed_ms, err
            )

        except OSError as exc:
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            err = f"Network error: {exc}"
            self._logger.error(f"[{req_id}] {err}")
            return self._failure_result(
                email_request, subject, plain_body, sent_ts, elapsed_ms, err
            )

        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            err = f"Unexpected error during send: {exc}"
            self._logger.error(f"[{req_id}] {err}")
            return self._failure_result(
                email_request, subject, plain_body, sent_ts, elapsed_ms, err
            )

    # ------------------------------------------------------------------
    # BaseAgent lifecycle — plan / execute / run
    # ------------------------------------------------------------------

    def plan(
        self,
        email_request: EmailRequest,
        *args: Any,
        **kwargs: Any,
    ) -> tuple[str, str]:
        """Generate the email content (subject + body) — the 'plan' phase.

        For the EmailAgent, planning means deciding what will be sent
        by calling :meth:`generate_email` without yet sending anything.

        Parameters
        ----------
        email_request:
            The immutable :class:`EmailRequest`.

        Returns
        -------
        tuple[str, str]
            ``(subject, body)`` ready for delivery.
        """
        self._logger.debug(
            f"[{email_request.request_id}] EmailAgent.plan() called."
        )
        return self.generate_email(email_request)

    def execute(
        self,
        email_request: EmailRequest,
        subject: str,
        body: str,
        *args: Any,
        **kwargs: Any,
    ) -> EmailResult:
        """Deliver the email — the 'execute' phase.

        Parameters
        ----------
        email_request:
            The original :class:`EmailRequest`.
        subject:
            Final subject from :meth:`plan`.
        body:
            Final body from :meth:`plan`.

        Returns
        -------
        EmailResult
            Immutable delivery result.
        """
        self._logger.debug(
            f"[{email_request.request_id}] EmailAgent.execute() called."
        )
        return self.send(email_request, subject, body)

    def run(
        self,
        email_request: EmailRequest | LLMRequest,
        *args: Any,
        **kwargs: Any,
    ) -> EmailResult | LLMResponse:
        """Main entry point — generate and send an email end-to-end.

        Accepts either an :class:`EmailRequest` (preferred) or a plain
        :class:`LLMRequest` (for compatibility with the BaseAgent pipeline
        when called by the SupervisorAgent).

        Parameters
        ----------
        email_request:
            Either an :class:`EmailRequest` (direct mode) or an
            :class:`LLMRequest` whose ``user_prompt`` becomes the email
            content and ``metadata`` may carry ``recipient``, ``subject_hint``,
            ``cc``, and ``bcc``.

        Returns
        -------
        EmailResult
            When called with an :class:`EmailRequest`.
        LLMResponse
            When called with an :class:`LLMRequest` — wraps the
            :class:`EmailResult` as a JSON string for pipeline chaining.
        """
        t_start = time.perf_counter()

        # --- Direct mode: EmailRequest ---
        if isinstance(email_request, EmailRequest):
            req_id = email_request.request_id
            self._logger.info(
                f"[{req_id}] EmailAgent.run() — direct EmailRequest mode."
            )
            subject, body = self.plan(email_request)
            result = self.execute(email_request, subject, body)
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            self._logger.info(
                f"[{req_id}] EmailAgent.run() complete in {elapsed_ms:.1f}ms. "
                f"success={result.success}"
            )
            return result

        # --- Pipeline mode: LLMRequest ---
        elif isinstance(email_request, LLMRequest):
            req_id = email_request.request_id
            self._logger.info(
                f"[{req_id}] EmailAgent.run() — LLMRequest pipeline mode."
            )
            meta = email_request.metadata or {}
            recipient = str(meta.get("recipient", ""))
            if not recipient:
                # Nothing to send; return an error LLMResponse
                return LLMResponse(
                    text=json.dumps({"success": False, "error": "No recipient provided."}),
                    model=self._provider.default_model,
                    provider=self._provider.provider_name,
                    request_id=req_id,
                    finish_reason=FinishReason.ERROR,
                    usage=TokenUsage(),
                    latency_ms=(time.perf_counter() - t_start) * 1000,
                )

            cc_raw = meta.get("cc", [])
            bcc_raw = meta.get("bcc", [])
            er = EmailRequest(
                recipient=recipient,
                content=email_request.user_prompt,
                subject_hint=str(meta.get("subject_hint", "")),
                cc=tuple(cc_raw) if isinstance(cc_raw, (list, tuple)) else (),
                bcc=tuple(bcc_raw) if isinstance(bcc_raw, (list, tuple)) else (),
                subject=meta.get("subject"),  # type: ignore[arg-type]
                sender_context=str(meta.get("sender_context", "")),
                instructions=str(meta.get("instructions", "")),
                metadata={k: v for k, v in meta.items()},
                request_id=req_id,
            )
            subject, body = self.plan(er)
            result = self.execute(er, subject, body)
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            self._logger.info(
                f"[{req_id}] EmailAgent.run() (pipeline) complete in {elapsed_ms:.1f}ms."
            )
            return LLMResponse(
                text=json.dumps(result.to_dict(), indent=2),
                model=self._provider.default_model,
                provider=self._provider.provider_name,
                request_id=req_id,
                finish_reason=FinishReason.STOP if result.success else FinishReason.ERROR,
                usage=TokenUsage(),
                latency_ms=elapsed_ms,
            )

        else:
            raise TypeError(
                f"EmailAgent.run() expects EmailRequest or LLMRequest, "
                f"got {type(email_request).__name__!r}."
            )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _failure_result(
        self,
        email_request: EmailRequest,
        subject: str,
        body: str,
        sent_ts: float,
        elapsed_ms: float,
        error: str,
    ) -> EmailResult:
        """Build a failed :class:`EmailResult`."""
        return EmailResult(
            success=False,
            message_id="",
            recipient=email_request.recipient,
            subject=subject,
            body=body,
            sent_timestamp=sent_ts,
            error=error,
            request_id=email_request.request_id,
            metadata={
                "latency_ms": elapsed_ms,
                "smtp_host": self.smtp_config.host,
                "smtp_port": self.smtp_config.port,
            },
        )


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------

__all__: list[str] = [
    "EmailAgent",
    "EmailRequest",
    "EmailResult",
    "SMTPConfig",
]
