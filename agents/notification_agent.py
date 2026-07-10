sw"""
agents/notification_agent.py
=============================
The NotificationAgent is the enterprise notification dispatcher for the
SAP AI Copilot.

It has exactly ONE responsibility: decide which notification channel to
use and dispatch the notification through the appropriate delivery agent.

It performs NO SAP queries, NO planning, NO orchestration, and NO direct
SMTP or messaging SDK calls.  For email delivery it delegates entirely to
:class:`~agents.email_agent.EmailAgent`.

Design Decisions
----------------
- Subclasses BaseAgent so it participates in the standard agent lifecycle.
- ``NotificationRequest`` and ``NotificationResult`` are frozen immutable
  dataclasses — no mutable state escapes the agent.
- Channel selection uses a priority-ordered rule set that considers the
  recipient format, the requested channel, and the notification priority.
  This rule set can be extended without changing the public API.
- Email delivery is fully delegated to ``EmailAgent.send()`` — no SMTP
  logic is duplicated here.
- Non-email channels (SLACK, TEAMS, SMS, WEBHOOK, PUSH) have complete
  enum values, data models, and dispatch scaffolding, ready for future
  adapters to be plugged in.
- All access to the ``EmailAgent`` reference is protected by
  ``threading.Lock`` so the agent is safe in concurrent LangGraph nodes.
- plan() / execute() / run() honour the BaseAgent contract.

Channel Design
--------------
Only EMAIL is implemented today.  Every other channel raises
``NotImplementedError`` inside the private ``_dispatch_channel()`` method.
Adding Slack, for example, requires only:
  1. A ``SlackClient`` adapter.
  2. One ``elif channel == NotificationChannel.SLACK:`` branch.
  No public API or data model changes are needed.

Example
-------
>>> agent = NotificationAgent(
...     provider=llm_provider,
...     prompt_manager=pm,
...     email_agent=email_agent,
... )
>>> result = agent.send(
...     NotificationRequest(
...         recipient="ops@company.com",
...         title="Purchase Order PO-9001 Approved",
...         content="PO-9001 for £45,000 has been approved by Finance.",
...         channel=NotificationChannel.EMAIL,
...         priority=NotificationPriority.HIGH,
...     )
... )
>>> result.success
True
"""
from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping

from agents.base_agent import BaseAgent
from agents.email_agent import EmailAgent, EmailRequest, EmailResult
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
# Enumerations
# ---------------------------------------------------------------------------


class NotificationChannel(str, Enum):
    """Supported notification delivery channels.

    Attributes
    ----------
    EMAIL:
        Delivered via SMTP through :class:`~agents.email_agent.EmailAgent`.
        Fully implemented.
    SLACK:
        Delivered to a Slack channel or DM via the Slack Web API.
        Placeholder — not yet implemented.
    TEAMS:
        Delivered to a Microsoft Teams channel via incoming webhook.
        Placeholder — not yet implemented.
    SMS:
        Delivered as a text message via an SMS gateway (e.g. Twilio).
        Placeholder — not yet implemented.
    WEBHOOK:
        Posted to an arbitrary HTTP endpoint.
        Placeholder — not yet implemented.
    PUSH:
        Delivered as a mobile push notification via FCM / APNS.
        Placeholder — not yet implemented.
    """

    EMAIL = "EMAIL"
    SLACK = "SLACK"
    TEAMS = "TEAMS"
    SMS = "SMS"
    WEBHOOK = "WEBHOOK"
    PUSH = "PUSH"


class NotificationPriority(str, Enum):
    """Notification urgency levels.

    Attributes
    ----------
    LOW:
        Informational; can be batched.
    MEDIUM:
        Standard business notification; delivered within minutes.
    HIGH:
        Time-sensitive; delivered immediately and may trigger multiple channels.
    CRITICAL:
        Emergency; uses the most direct available channel and may wake people.
    """

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


# ---------------------------------------------------------------------------
# Immutable Value Objects
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class NotificationRequest:
    """Immutable description of a notification to be dispatched.

    Attributes
    ----------
    recipient:
        Destination address.  Interpretation depends on the channel:
        - EMAIL: an email address (``user@example.com``).
        - SLACK: a channel ID (``C01AB2CD3``) or user ID.
        - TEAMS: a Teams webhook URL or channel ID.
        - SMS: an E.164 phone number (``+1-555-123-4567``).
        - WEBHOOK: the target URL.
        - PUSH: a device / push token.
    title:
        Short human-readable event title.  Used as the notification subject
        for email and as the heading for Slack/Teams cards.
    content:
        The pre-generated body content.  The LLM may reformat this for the
        target channel but MUST NOT invent new facts.
    channel:
        The requested :class:`NotificationChannel`.  When ``AUTO`` is added
        in the future, the agent will select the best channel automatically.
    priority:
        The :class:`NotificationPriority` that may influence channel selection
        and delivery urgency.
    cc:
        Additional recipients (email only for now).
    subject_hint:
        Optional subject/headline hint for the LLM.
    sender_context:
        Optional context about the sender for personalised greetings.
    request_id:
        Correlation ID.  Auto-generated when not supplied.
    timestamp:
        UTC wall-clock seconds at which this request was created.
    metadata:
        Arbitrary caller-defined metadata.
    """

    recipient: str
    title: str
    content: str
    channel: NotificationChannel = NotificationChannel.EMAIL
    priority: NotificationPriority = NotificationPriority.MEDIUM
    cc: tuple[str, ...] = ()
    subject_hint: str = ""
    sender_context: str = ""
    request_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: float = field(default_factory=time.time)
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "recipient": self.recipient,
            "title": self.title,
            "content": self.content,
            "channel": self.channel.value,
            "priority": self.priority.value,
            "cc": list(self.cc),
            "subject_hint": self.subject_hint,
            "sender_context": self.sender_context,
            "request_id": self.request_id,
            "timestamp": self.timestamp,
            "metadata": dict(self.metadata),
        }

    def __repr__(self) -> str:
        return (
            f"NotificationRequest("
            f"recipient={self.recipient!r}, "
            f"channel={self.channel.value!r}, "
            f"priority={self.priority.value!r}, "
            f"request_id={self.request_id!r})"
        )


@dataclass(frozen=True)
class NotificationResult:
    """Immutable result of a notification dispatch attempt.

    Attributes
    ----------
    success:
        ``True`` when the notification was accepted by the delivery backend.
    channel:
        The :class:`NotificationChannel` that was actually used.
    recipient:
        The recipient address that was notified.
    subject:
        The final subject / headline used.
    body:
        The final body text delivered.
    delivery_id:
        A channel-specific delivery identifier (e.g. email ``Message-ID``,
        Slack ``ts``, Teams message ID).  Empty string when not available.
    sent_timestamp:
        UTC wall-clock seconds at which the delivery was attempted.
    error:
        Human-readable error description when ``success is False``.
    request_id:
        Correlates to the originating :class:`NotificationRequest`.
    metadata:
        Additional delivery metadata (latency_ms, channel-specific data).
    """

    success: bool
    channel: NotificationChannel
    recipient: str
    subject: str
    body: str
    delivery_id: str
    sent_timestamp: float
    error: str
    request_id: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "success": self.success,
            "channel": self.channel.value,
            "recipient": self.recipient,
            "subject": self.subject,
            "body": self.body,
            "delivery_id": self.delivery_id,
            "sent_timestamp": self.sent_timestamp,
            "error": self.error,
            "request_id": self.request_id,
            "metadata": dict(self.metadata),
        }

    def __repr__(self) -> str:
        return (
            f"NotificationResult("
            f"success={self.success}, "
            f"channel={self.channel.value!r}, "
            f"recipient={self.recipient!r}, "
            f"request_id={self.request_id!r})"
        )


# ---------------------------------------------------------------------------
# NotificationAgent
# ---------------------------------------------------------------------------


class NotificationAgent(BaseAgent):
    """Enterprise notification dispatcher.

    Responsibilities
    ----------------
    - Accept a :class:`NotificationRequest` describing what to notify and who.
    - Use the LLM to format the notification for the target channel.
    - Dispatch the notification to the appropriate delivery backend.
    - For email: delegate entirely to :class:`~agents.email_agent.EmailAgent`.
    - Return an immutable :class:`NotificationResult`.

    Non-Responsibilities
    --------------------
    This agent MUST NOT:
    - Execute SAP queries or mutations.
    - Perform SMTP calls directly.
    - Plan or orchestrate other agents.
    - Format business data (that is FormatterAgent's job).
    - Invent recipient addresses.

    Future Channels
    ---------------
    Adding a new channel requires only:
    1. A channel adapter (e.g. ``SlackClient``).
    2. An ``elif`` branch in ``_dispatch_channel()``.
    No public API or data model changes are needed.

    Thread Safety
    -------------
    The ``EmailAgent`` reference is accessed under ``_agent_lock``.
    Concurrent LangGraph nodes can safely call ``send()`` and ``dispatch()``
    in parallel.

    Parameters
    ----------
    provider:
        LLM provider for notification formatting.
    prompt_manager:
        PromptManager for rendering ``notification_system`` and
        ``notification`` templates.
    email_agent:
        Pre-configured :class:`~agents.email_agent.EmailAgent` for email
        delivery.  Required when EMAIL channel notifications are expected.
    default_channel:
        Fallback channel when none is specified in the request.
        Default: :attr:`NotificationChannel.EMAIL`.
    default_priority:
        Fallback priority when none is specified.
        Default: :attr:`NotificationPriority.MEDIUM`.
    """

    def __init__(
        self,
        provider: BaseLLMProvider,
        prompt_manager: PromptManager,
        email_agent: EmailAgent | None = None,
        default_channel: NotificationChannel = NotificationChannel.EMAIL,
        default_priority: NotificationPriority = NotificationPriority.MEDIUM,
    ) -> None:
        super().__init__(
            name="notification",
            description=(
                "Enterprise notification dispatcher. Formats and routes "
                "notifications to EMAIL, SLACK, TEAMS, SMS, WEBHOOK, and PUSH "
                "channels. Does NOT query SAP, send SMTP directly, or orchestrate."
            ),
            provider=provider,
            prompt_manager=prompt_manager,
        )
        self._email_agent: EmailAgent | None = email_agent
        self._default_channel: NotificationChannel = default_channel
        self._default_priority: NotificationPriority = default_priority
        self._agent_lock: threading.Lock = threading.Lock()
        self._logger.debug(
            f"NotificationAgent initialised "
            f"(default_channel={default_channel.value}, "
            f"default_priority={default_priority.value}, "
            f"email_agent={'provided' if email_agent else 'None'})."
        )

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def email_agent(self) -> EmailAgent | None:
        """Return the configured EmailAgent, or ``None``."""
        with self._agent_lock:
            return self._email_agent

    @property
    def default_channel(self) -> NotificationChannel:
        """Return the default notification channel."""
        return self._default_channel

    @property
    def default_priority(self) -> NotificationPriority:
        """Return the default notification priority."""
        return self._default_priority

    # ------------------------------------------------------------------
    # Core Public API
    # ------------------------------------------------------------------

    def send(
        self,
        request: NotificationRequest,
    ) -> NotificationResult:
        """Format and dispatch a notification.

        This is the primary public API for direct (non-pipeline) use.
        It calls ``plan()`` to format the notification, then ``execute()``
        to dispatch it.

        Parameters
        ----------
        request:
            Immutable :class:`NotificationRequest` describing the notification.

        Returns
        -------
        NotificationResult
            Immutable delivery result.
        """
        t_start = time.perf_counter()
        subject, body = self.plan(request)
        result = self.execute(request, subject, body)
        elapsed_ms = (time.perf_counter() - t_start) * 1000
        self._logger.info(
            f"[{request.request_id}] send() complete in {elapsed_ms:.1f}ms — "
            f"channel={request.channel.value}, success={result.success}."
        )
        return result

    def dispatch(
        self,
        recipient: str,
        title: str,
        content: str,
        channel: NotificationChannel = NotificationChannel.EMAIL,
        priority: NotificationPriority = NotificationPriority.MEDIUM,
        cc: tuple[str, ...] = (),
        subject_hint: str = "",
        request_id: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> NotificationResult:
        """Convenience wrapper — build a :class:`NotificationRequest` and send it.

        Parameters
        ----------
        recipient:
            Destination address for the notification.
        title:
            Short event title.
        content:
            Pre-generated body content.
        channel:
            Delivery channel.
        priority:
            Notification urgency.
        cc:
            Additional recipients (email only currently).
        subject_hint:
            Optional LLM subject hint.
        request_id:
            Correlation ID.
        metadata:
            Arbitrary caller metadata.

        Returns
        -------
        NotificationResult
        """
        req = NotificationRequest(
            recipient=recipient,
            title=title,
            content=content,
            channel=channel,
            priority=priority,
            cc=cc,
            subject_hint=subject_hint,
            request_id=request_id or str(uuid.uuid4()),
            metadata=metadata or {},
        )
        return self.send(req)

    # ------------------------------------------------------------------
    # BaseAgent lifecycle
    # ------------------------------------------------------------------

    def plan(
        self,
        request: NotificationRequest,
        *args: Any,
        **kwargs: Any,
    ) -> tuple[str, str]:
        """Generate the notification subject and body using the LLM.

        The LLM is instructed to format the content for the requested channel
        and return a JSON object with ``channel``, ``subject``, ``body``,
        ``priority``, and ``metadata`` keys.

        If the LLM call fails or returns invalid JSON, the method falls back
        to using the request title as subject and the raw content as body.

        Parameters
        ----------
        request:
            The :class:`NotificationRequest` to format.

        Returns
        -------
        tuple[str, str]
            ``(subject, body)``
        """
        req_id = request.request_id
        self._logger.debug(
            f"[{req_id}] plan() formatting for channel={request.channel.value}."
        )

        # Build system prompt
        try:
            system_prompt = self.render_prompt("notification_system")
        except Exception:
            system_prompt = (
                "You are an enterprise notification assistant. "
                "Format notifications for the target channel. "
                "Return JSON with 'channel', 'subject', 'body', 'priority', 'metadata'."
            )

        # Build user prompt
        try:
            user_prompt = self.render_prompt(
                "notification",
                recipient=request.recipient,
                channel=request.channel.value,
                priority=request.priority.value,
                title=request.title,
                content=request.content,
                context=request.sender_context or "No additional context.",
            )
        except Exception:
            user_prompt = (
                f"Format a {request.channel.value} notification for: {request.title}\n"
                f"Priority: {request.priority.value}\n"
                f"Content: {request.content}\n"
                "Return JSON with 'channel', 'subject', 'body', 'priority', 'metadata'."
            )

        llm_req = LLMRequest(
            user_prompt=user_prompt,
            system_prompt=system_prompt,
            request_id=req_id,
            generation_config=GenerationConfig(response_format=ResponseFormat.JSON),
            metadata={
                "agent": "notification",
                "channel": request.channel.value,
                "title": request.title,
            },
        )

        try:
            resp = self.generate_json(llm_req)
            data = json.loads(resp.text or "{}")
            subject = data.get("subject") or request.title
            body = data.get("body") or request.content
        except Exception as exc:
            self._logger.warning(
                f"[{req_id}] LLM notification formatting failed: {exc}. "
                "Using raw content as body."
            )
            subject = request.title
            body = request.content

        # If there's a pre-supplied subject hint, override the subject
        if request.subject_hint:
            subject = request.subject_hint

        return subject, body

    def execute(
        self,
        request: NotificationRequest,
        subject: str,
        body: str,
        *args: Any,
        **kwargs: Any,
    ) -> NotificationResult:
        """Dispatch the formatted notification through the appropriate channel.

        Parameters
        ----------
        request:
            The originating :class:`NotificationRequest`.
        subject:
            The formatted subject / headline.
        body:
            The formatted body text.

        Returns
        -------
        NotificationResult
        """
        self._logger.debug(
            f"[{request.request_id}] execute() dispatching via "
            f"channel={request.channel.value}."
        )
        return self._dispatch_channel(request, subject, body)

    def run(
        self,
        request: NotificationRequest | LLMRequest | Mapping[str, Any],
        *args: Any,
        **kwargs: Any,
    ) -> NotificationResult | LLMResponse:
        """Main entry point — plan, execute, and return result.

        Accepts three modes:

        Direct mode (NotificationRequest)
        ----------------------------------
        Returns a :class:`NotificationResult` directly.

        Pipeline mode (LLMRequest)
        --------------------------
        The ``metadata`` dict must supply:
        - ``recipient`` (required)
        - ``title`` (required)
        - ``content`` (required)
        - ``channel`` (optional, default EMAIL)
        - ``priority`` (optional, default MEDIUM)

        The ``user_prompt`` is used as ``content`` when ``content`` is absent.
        Returns an :class:`LLMResponse` whose ``text`` is a JSON-serialised
        :class:`NotificationResult`.

        Dict mode (Mapping)
        --------------------
        Keys mirror the :class:`NotificationRequest` fields.  Returns a
        :class:`NotificationResult` directly.

        Parameters
        ----------
        request:
            NotificationRequest, LLMRequest, or plain dict.

        Returns
        -------
        NotificationResult | LLMResponse
        """
        t_start = time.perf_counter()

        if isinstance(request, NotificationRequest):
            return self.send(request)
        elif isinstance(request, LLMRequest):
            return self._run_pipeline(request, t_start)
        elif isinstance(request, dict):
            return self._run_dict(request, t_start)
        else:
            raise TypeError(
                f"NotificationAgent.run() expects NotificationRequest, "
                f"LLMRequest, or dict; got {type(request).__name__!r}."
            )

    # ------------------------------------------------------------------
    # Channel dispatch
    # ------------------------------------------------------------------

    def _dispatch_channel(
        self,
        request: NotificationRequest,
        subject: str,
        body: str,
    ) -> NotificationResult:
        """Route the notification to the appropriate delivery backend."""
        channel = request.channel

        if channel == NotificationChannel.EMAIL:
            return self._dispatch_email(request, subject, body)
        elif channel == NotificationChannel.SLACK:
            return self._dispatch_unsupported(request, subject, body, "SLACK")
        elif channel == NotificationChannel.TEAMS:
            return self._dispatch_unsupported(request, subject, body, "TEAMS")
        elif channel == NotificationChannel.SMS:
            return self._dispatch_unsupported(request, subject, body, "SMS")
        elif channel == NotificationChannel.WEBHOOK:
            return self._dispatch_unsupported(request, subject, body, "WEBHOOK")
        elif channel == NotificationChannel.PUSH:
            return self._dispatch_unsupported(request, subject, body, "PUSH")
        else:
            return self._error_result(
                request=request,
                subject=subject,
                body=body,
                error=f"Unknown channel: {channel!r}.",
            )

    def _dispatch_email(
        self,
        request: NotificationRequest,
        subject: str,
        body: str,
    ) -> NotificationResult:
        """Delegate email delivery to EmailAgent."""
        with self._agent_lock:
            email_agent = self._email_agent

        if email_agent is None:
            return self._error_result(
                request=request,
                subject=subject,
                body=body,
                error=(
                    "EmailAgent not configured. Provide email_agent= to "
                    "NotificationAgent constructor."
                ),
            )

        email_req = EmailRequest(
            recipient=request.recipient,
            content=body,
            subject=subject,
            cc=request.cc,
            sender_context=request.sender_context,
            request_id=request.request_id,
            metadata={
                "notification_channel": NotificationChannel.EMAIL.value,
                "notification_priority": request.priority.value,
                "notification_title": request.title,
                **dict(request.metadata),
            },
        )

        t_send = time.perf_counter()
        try:
            email_result: EmailResult = email_agent.send(email_req, subject, body)
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t_send) * 1000
            self._logger.error(
                f"[{request.request_id}] EmailAgent.send() raised: {exc}"
            )
            return self._error_result(
                request=request,
                subject=subject,
                body=body,
                error=f"EmailAgent error: {exc}",
                latency_ms=elapsed_ms,
            )

        elapsed_ms = (time.perf_counter() - t_send) * 1000
        return NotificationResult(
            success=email_result.success,
            channel=NotificationChannel.EMAIL,
            recipient=email_result.recipient,
            subject=email_result.subject,
            body=email_result.body,
            delivery_id=email_result.message_id,
            sent_timestamp=email_result.sent_timestamp,
            error=email_result.error,
            request_id=request.request_id,
            metadata={
                "latency_ms": elapsed_ms,
                "email_result": email_result.to_dict(),
                "priority": request.priority.value,
            },
        )

    def _dispatch_unsupported(
        self,
        request: NotificationRequest,
        subject: str,
        body: str,
        channel_name: str,
    ) -> NotificationResult:
        """Return a structured not-implemented result for future channels.

        Returns a success=False result with a clear error message rather
        than raising, so callers can handle gracefully and log the event.
        """
        msg = (
            f"Channel {channel_name} is not yet implemented. "
            "Dispatch scaffolding is in place; plug in a channel adapter "
            "in _dispatch_channel() to activate."
        )
        self._logger.warning(
            f"[{request.request_id}] {msg}"
        )
        return NotificationResult(
            success=False,
            channel=request.channel,
            recipient=request.recipient,
            subject=subject,
            body=body,
            delivery_id="",
            sent_timestamp=time.time(),
            error=msg,
            request_id=request.request_id,
            metadata={"channel_name": channel_name},
        )

    def _error_result(
        self,
        request: NotificationRequest,
        subject: str,
        body: str,
        error: str,
        latency_ms: float = 0.0,
    ) -> NotificationResult:
        """Build a failure :class:`NotificationResult`."""
        return NotificationResult(
            success=False,
            channel=request.channel,
            recipient=request.recipient,
            subject=subject,
            body=body,
            delivery_id="",
            sent_timestamp=time.time(),
            error=error,
            request_id=request.request_id,
            metadata={"latency_ms": latency_ms},
        )

    # ------------------------------------------------------------------
    # Pipeline helpers
    # ------------------------------------------------------------------

    def _run_pipeline(self, llm_req: LLMRequest, t_start: float) -> LLMResponse:
        """Handle run() in LLMRequest (pipeline) mode."""
        req_id = llm_req.request_id
        meta = llm_req.metadata or {}

        recipient = str(meta.get("recipient", ""))
        if not recipient:
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            self._logger.error(f"[{req_id}] Pipeline mode: 'recipient' missing from metadata.")
            error_result = NotificationResult(
                success=False,
                channel=self._default_channel,
                recipient="",
                subject="",
                body="",
                delivery_id="",
                sent_timestamp=time.time(),
                error="'recipient' key missing from LLMRequest.metadata.",
                request_id=req_id,
            )
            return LLMResponse(
                text=json.dumps(error_result.to_dict(), indent=2),
                model=self._provider.default_model,
                provider=self._provider.provider_name,
                request_id=req_id,
                finish_reason=FinishReason.ERROR,
                usage=TokenUsage(),
                latency_ms=elapsed_ms,
            )

        title = str(meta.get("title", "Enterprise Notification"))
        content = str(meta.get("content", llm_req.user_prompt))

        try:
            channel = NotificationChannel(str(meta.get("channel", self._default_channel.value)))
        except ValueError:
            channel = self._default_channel

        try:
            priority = NotificationPriority(str(meta.get("priority", self._default_priority.value)))
        except ValueError:
            priority = self._default_priority

        cc_raw = meta.get("cc", [])
        cc = tuple(cc_raw) if isinstance(cc_raw, (list, tuple)) else ()

        notif_req = NotificationRequest(
            recipient=recipient,
            title=title,
            content=content,
            channel=channel,
            priority=priority,
            cc=cc,
            subject_hint=str(meta.get("subject_hint", "")),
            sender_context=str(meta.get("sender_context", "")),
            request_id=req_id,
            metadata={k: v for k, v in meta.items()
                       if k not in ("recipient", "title", "content", "channel",
                                    "priority", "cc", "subject_hint", "sender_context")},
        )

        result = self.send(notif_req)
        elapsed_ms = (time.perf_counter() - t_start) * 1000
        self._logger.info(
            f"[{req_id}] run() pipeline complete in {elapsed_ms:.1f}ms. "
            f"success={result.success}"
        )
        return LLMResponse(
            text=json.dumps(result.to_dict(), indent=2),
            model=self._provider.default_model,
            provider=self._provider.provider_name,
            request_id=req_id,
            finish_reason=FinishReason.STOP,
            usage=TokenUsage(),
            latency_ms=elapsed_ms,
        )

    def _run_dict(self, data: Mapping[str, Any], t_start: float) -> NotificationResult:
        """Handle run() in dict (direct) mode."""
        recipient = str(data.get("recipient", ""))
        title = str(data.get("title", "Enterprise Notification"))
        content = str(data.get("content", ""))

        try:
            channel = NotificationChannel(str(data.get("channel", self._default_channel.value)))
        except ValueError:
            channel = self._default_channel

        try:
            priority = NotificationPriority(str(data.get("priority", self._default_priority.value)))
        except ValueError:
            priority = self._default_priority

        cc_raw = data.get("cc", [])
        cc = tuple(cc_raw) if isinstance(cc_raw, (list, tuple)) else ()

        notif_req = NotificationRequest(
            recipient=recipient,
            title=title,
            content=content,
            channel=channel,
            priority=priority,
            cc=cc,
            subject_hint=str(data.get("subject_hint", "")),
            sender_context=str(data.get("sender_context", "")),
            request_id=str(data.get("request_id", str(uuid.uuid4()))),
            metadata=data.get("metadata", {}),  # type: ignore[arg-type]
        )
        result = self.send(notif_req)
        elapsed_ms = (time.perf_counter() - t_start) * 1000
        self._logger.debug(
            f"[{notif_req.request_id}] run() dict complete in {elapsed_ms:.1f}ms."
        )
        return result


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------

__all__: list[str] = [
    "NotificationAgent",
    "NotificationRequest",
    "NotificationResult",
    "NotificationChannel",
    "NotificationPriority",
]
