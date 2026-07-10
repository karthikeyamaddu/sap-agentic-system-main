"""
agents/human_in_loop_agent.py
=============================
The HumanInLoopAgent is the approval gateway for the Enterprise SAP AI Copilot.

It has exactly ONE responsibility: determine whether human approval is required
for an operation, manage the lifecycle of approval requests (pending → approved
/ rejected / expired), and return immutable approval results.

It performs NO SAP queries, NO email sending, NO scheduling, NO planning, and
NO orchestration.  It is a pure approval-state machine with thread-safe access.

Design Decisions
----------------
- Subclasses BaseAgent so it participates in the standard agent lifecycle.
- All data models (ApprovalRequest, ApprovalDecision, ApprovalResult) are
  frozen immutable dataclasses — state transitions create new objects.
- The approval store (_store) is an in-memory dict protected by threading.Lock
  so concurrent LangGraph nodes can safely submit and read approvals.
- Risk classification uses a configurable rule-set that can be extended without
  public API changes (OPERATION_RISK_RULES).
- Expiry is checked lazily on access, not by a background timer — keeping the
  agent free of daemon threads and compatible with serverless runtimes.
- plan() / execute() / run() honour the BaseAgent contract while remaining
  semantically minimal — this agent manages state, not workflows.
- The design is approval-backend-agnostic: the same store and models are
  reusable by a Web UI, Slack, Teams, or email approval backend without
  changing the public API.

Future extensibility
--------------------
- Multi-level approval: chain ApprovalRequest objects via a ``parent_id`` field.
- RBAC: inject a role-checker callable into ``requires_approval()``.
- Audit history: replace the in-memory store with a persistent database adapter
  behind the same ``_store`` interface.
- External notification: call ``EmailAgent.run()`` from a separate node —
  HumanInLoopAgent itself never sends notifications.

Example
-------
>>> agent = HumanInLoopAgent(provider=p, prompt_manager=pm)
>>> needs, reason = agent.requires_approval("delete_sales_order", payload={})
>>> needs
True
>>> req = agent.create_request(
...     title="Delete Sales Order 500001",
...     description="User requested deletion of SO 500001.",
...     requester="user@corp.com",
...     approver="manager@corp.com",
...     payload={"order": "500001"},
... )
>>> result = agent.approve(req.approval_id, reviewer="manager@corp.com")
>>> result.approved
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


class ApprovalStatus(str, Enum):
    """Lifecycle states of an approval request.

    Attributes
    ----------
    PENDING:
        Awaiting human decision.
    APPROVED:
        The operation was approved by a human reviewer.
    REJECTED:
        The operation was rejected by a human reviewer.
    EXPIRED:
        No decision was made before the deadline; treated as rejection.
    CANCELLED:
        The requester cancelled the approval request before a decision.
    """

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"


class RiskLevel(str, Enum):
    """Operational risk classification.

    Attributes
    ----------
    LOW:
        Read-only or informational operations.
    MEDIUM:
        Standard write operations with normal business values.
    HIGH:
        Mass updates, deletions, or large financial transactions.
    CRITICAL:
        Irreversible operations or bulk actions exceeding thresholds.
    """

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


# ---------------------------------------------------------------------------
# Operation risk rules
# ---------------------------------------------------------------------------

# Map operation-name keywords to a minimum risk level.  Resolved left-to-right
# — the first matching entry wins.  Subclasses may override this constant.
_ALWAYS_APPROVE: tuple[str, ...] = (
    "delete",
    "mass_update",
    "bulk",
    "vendor_create",
    "vendor_creation",
    "financial_approval",
    "approve_payment",
)

_HIGH_RISK_KEYWORDS: tuple[str, ...] = (
    "create_order",
    "update_order",
    "block_order",
    "reject_order",
    "add_item",
    "update_item",
    "create_vendor",
    "create_purchase_order",
    "create_sales_order",
    "high_value",
    "override",
)

_DEFAULT_APPROVAL_TIMEOUT_SECONDS: float = 3600.0   # 1 hour
_DEFAULT_FINANCIAL_THRESHOLD: float = 10_000.0       # USD equivalent


# ---------------------------------------------------------------------------
# Immutable Value Objects
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ApprovalRequest:
    """Immutable snapshot of a pending approval request.

    Attributes
    ----------
    approval_id:
        Unique identifier for this approval request.
    request_id:
        Correlates to the originating pipeline/LLM request.
    requester:
        Identity (email / username) of the person or agent requesting approval.
    approver:
        Identity of the person expected to approve.  May be a role name when
        the specific approver is not yet known, e.g. ``"finance_manager"``.
    title:
        Short human-readable title for the operation, e.g.
        ``"Delete Sales Order 500001"``.
    description:
        Full description of the operation, including its business justification.
    reason:
        LLM-generated explanation of why this specific operation requires human
        review (risk level, business impact, regulatory concern).
    risk_level:
        Classified risk level as a :class:`RiskLevel` value.
    payload:
        The operation parameters that the approver is reviewing.  Must be
        JSON-serialisable.
    status:
        Current :class:`ApprovalStatus` of this request.
    created_at:
        UTC wall-clock seconds at which this request was created.
    expires_at:
        UTC wall-clock seconds after which this request is auto-expired.
    metadata:
        Arbitrary caller-defined metadata (workflow ID, correlation ID, etc.).
    """

    approval_id: str
    request_id: str
    requester: str
    approver: str
    title: str
    description: str
    reason: str
    risk_level: RiskLevel
    payload: Mapping[str, Any]
    status: ApprovalStatus
    created_at: float
    expires_at: float
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "approval_id": self.approval_id,
            "request_id": self.request_id,
            "requester": self.requester,
            "approver": self.approver,
            "title": self.title,
            "description": self.description,
            "reason": self.reason,
            "risk_level": self.risk_level.value,
            "payload": dict(self.payload),
            "status": self.status.value,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "metadata": dict(self.metadata),
        }

    def is_expired(self, now: float | None = None) -> bool:
        """Return ``True`` if this request has passed its expiry timestamp."""
        return (now if now is not None else time.time()) >= self.expires_at

    def __repr__(self) -> str:
        return (
            f"ApprovalRequest("
            f"approval_id={self.approval_id!r}, "
            f"title={self.title!r}, "
            f"status={self.status.value!r}, "
            f"risk_level={self.risk_level.value!r})"
        )


@dataclass(frozen=True)
class ApprovalDecision:
    """Immutable record of a human reviewer's decision on an approval request.

    Attributes
    ----------
    approval_id:
        The approval request this decision applies to.
    approved:
        ``True`` when the reviewer approved; ``False`` when rejected.
    reviewer:
        Identity of the human reviewer who made the decision.
    comments:
        Optional free-text comments from the reviewer.
    decision_time:
        UTC wall-clock seconds at which the decision was recorded.
    metadata:
        Arbitrary caller-defined metadata.
    """

    approval_id: str
    approved: bool
    reviewer: str
    comments: str
    decision_time: float
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "approval_id": self.approval_id,
            "approved": self.approved,
            "reviewer": self.reviewer,
            "comments": self.comments,
            "decision_time": self.decision_time,
            "metadata": dict(self.metadata),
        }

    def __repr__(self) -> str:
        return (
            f"ApprovalDecision("
            f"approval_id={self.approval_id!r}, "
            f"approved={self.approved}, "
            f"reviewer={self.reviewer!r})"
        )


@dataclass(frozen=True)
class ApprovalResult:
    """Immutable result returned after any approval-related operation.

    Attributes
    ----------
    success:
        ``True`` when the operation completed without an error.
    approval_required:
        ``True`` when the evaluated operation requires human approval.
    approved:
        ``True`` when the approval was granted.  ``None`` when still pending.
    approval_id:
        The approval request ID, or empty string when no request exists.
    status:
        Current :class:`ApprovalStatus` as a string.
    message:
        Human-readable summary of the result.
    request_id:
        Correlates to the originating pipeline request.
    risk_level:
        Risk level string from the evaluation, or empty string if not evaluated.
    metadata:
        Arbitrary metadata (latency_ms, reviewer, etc.).
    """

    success: bool
    approval_required: bool
    approved: bool | None
    approval_id: str
    status: str
    message: str
    request_id: str
    risk_level: str = ""
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "success": self.success,
            "approval_required": self.approval_required,
            "approved": self.approved,
            "approval_id": self.approval_id,
            "status": self.status,
            "message": self.message,
            "request_id": self.request_id,
            "risk_level": self.risk_level,
            "metadata": dict(self.metadata),
        }

    def __repr__(self) -> str:
        return (
            f"ApprovalResult("
            f"success={self.success}, "
            f"approval_required={self.approval_required}, "
            f"approved={self.approved}, "
            f"status={self.status!r}, "
            f"request_id={self.request_id!r})"
        )


# ---------------------------------------------------------------------------
# HumanInLoopAgent
# ---------------------------------------------------------------------------


class HumanInLoopAgent(BaseAgent):
    """Enterprise approval gateway agent.

    Responsibilities
    ----------------
    - Evaluate whether an operation requires human approval.
    - Create, store, and manage approval requests.
    - Accept, reject, expire, and cancel approval requests.
    - Return immutable :class:`ApprovalResult` objects.

    Non-Responsibilities
    --------------------
    This agent MUST NOT:
    - Execute SAP queries or mutations.
    - Send emails or Slack/Teams notifications.
    - Plan or orchestrate other agents.
    - Approve operations automatically.
    - Route requests to other agents.

    Thread Safety
    -------------
    All store mutations and reads are protected by ``_store_lock``.
    Concurrent LangGraph nodes and SchedulerAgent tasks can safely call
    ``create_request()``, ``approve()``, and ``reject()`` in parallel.

    Parameters
    ----------
    provider:
        LLM provider for generating approval summaries and risk evaluations.
    prompt_manager:
        PromptManager for rendering ``human_system`` and ``human_review``
        templates.
    default_timeout:
        Number of seconds before an unanswered approval request expires.
        Default: 3600 (1 hour).
    financial_threshold:
        Transactions with a ``value`` key in their payload above this amount
        are automatically classified as HIGH risk and require approval.
        Default: 10,000.
    """

    def __init__(
        self,
        provider: BaseLLMProvider,
        prompt_manager: PromptManager,
        default_timeout: float = _DEFAULT_APPROVAL_TIMEOUT_SECONDS,
        financial_threshold: float = _DEFAULT_FINANCIAL_THRESHOLD,
    ) -> None:
        if default_timeout <= 0:
            raise ValueError(f"default_timeout must be > 0, got {default_timeout!r}.")
        if financial_threshold < 0:
            raise ValueError(
                f"financial_threshold must be >= 0, got {financial_threshold!r}."
            )

        super().__init__(
            name="human_in_loop",
            description=(
                "Approval gateway that evaluates whether human review is required "
                "and manages the approval lifecycle. Does NOT execute SAP, send "
                "emails, or perform orchestration."
            ),
            provider=provider,
            prompt_manager=prompt_manager,
        )
        self._default_timeout: float = default_timeout
        self._financial_threshold: float = financial_threshold
        self._store: dict[str, ApprovalRequest] = {}
        self._decisions: dict[str, ApprovalDecision] = {}
        self._store_lock: threading.Lock = threading.Lock()
        self._logger.debug(
            f"HumanInLoopAgent initialised "
            f"(timeout={default_timeout}s, threshold={financial_threshold})."
        )

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def default_timeout(self) -> float:
        """Seconds before a pending approval request auto-expires."""
        return self._default_timeout

    @property
    def financial_threshold(self) -> float:
        """Transaction value above which approval is always required."""
        return self._financial_threshold

    @property
    def pending_count(self) -> int:
        """Number of currently PENDING (non-expired) approval requests."""
        now = time.time()
        with self._store_lock:
            return sum(
                1
                for req in self._store.values()
                if req.status == ApprovalStatus.PENDING and not req.is_expired(now)
            )

    # ------------------------------------------------------------------
    # Core Public API — evaluation
    # ------------------------------------------------------------------

    def requires_approval(
        self,
        operation: str,
        payload: Mapping[str, Any] | None = None,
        *,
        force: bool = False,
    ) -> tuple[bool, RiskLevel, str]:
        """Determine whether the given operation requires human approval.

        Decision logic (in priority order):
        1. ``force=True``              → always require approval (CRITICAL).
        2. Operation name contains a keyword from ``_ALWAYS_APPROVE``
           → require approval, classify as HIGH or CRITICAL.
        3. Transaction value in ``payload["value"]`` exceeds
           ``financial_threshold`` → require approval, HIGH risk.
        4. Operation name contains a keyword from ``_HIGH_RISK_KEYWORDS``
           → require approval, MEDIUM risk.
        5. Otherwise                  → no approval required, LOW risk.

        Parameters
        ----------
        operation:
            Canonical operation name, e.g. ``"delete_sales_order"``,
            ``"mass_update_purchase_orders"``.  Case-insensitive.
        payload:
            Optional dict with operation parameters.  If it contains a
            ``"value"`` key, it is compared against ``financial_threshold``.
        force:
            When ``True``, always require approval regardless of the
            operation name.

        Returns
        -------
        tuple[bool, RiskLevel, str]
            ``(requires_approval, risk_level, reason)``
        """
        op = operation.lower().strip()
        payload = payload or {}

        if force:
            reason = "Approval forced by caller."
            return True, RiskLevel.CRITICAL, reason

        # Check always-approve keywords
        for kw in _ALWAYS_APPROVE:
            if kw in op:
                risk = (
                    RiskLevel.CRITICAL
                    if "bulk" in op or "mass" in op or "delete" in op
                    else RiskLevel.HIGH
                )
                reason = (
                    f"Operation '{operation}' matches always-require-approval "
                    f"keyword '{kw}'."
                )
                return True, risk, reason

        # Check financial threshold
        try:
            value = float(payload.get("value", 0))
        except (TypeError, ValueError):
            value = 0.0

        if value > self._financial_threshold:
            reason = (
                f"Transaction value {value:,.2f} exceeds the financial "
                f"threshold {self._financial_threshold:,.2f}."
            )
            return True, RiskLevel.HIGH, reason

        # Check high-risk operation keywords
        for kw in _HIGH_RISK_KEYWORDS:
            if kw in op:
                reason = (
                    f"Operation '{operation}' is a write operation that may "
                    f"modify SAP business data."
                )
                return True, RiskLevel.MEDIUM, reason

        # No approval needed
        reason = f"Operation '{operation}' is classified as read-only or low-risk."
        return False, RiskLevel.LOW, reason

    # ------------------------------------------------------------------
    # Core Public API — request lifecycle
    # ------------------------------------------------------------------

    def create_request(
        self,
        title: str,
        description: str,
        requester: str,
        approver: str,
        operation: str = "",
        payload: Mapping[str, Any] | None = None,
        *,
        request_id: str | None = None,
        timeout: float | None = None,
        metadata: Mapping[str, Any] | None = None,
        generate_reason: bool = True,
    ) -> ApprovalRequest:
        """Create and store a new approval request.

        Parameters
        ----------
        title:
            Short human-readable title for the operation.
        description:
            Full description of the operation, including business justification.
        requester:
            Identity of the person or agent requesting approval.
        approver:
            Identity of the expected human approver.
        operation:
            Canonical operation name used for risk classification.
        payload:
            Operation parameters being submitted for approval.
        request_id:
            Correlation ID from the originating pipeline request.
        timeout:
            Override the default expiry timeout in seconds.
        metadata:
            Arbitrary caller-defined metadata.
        generate_reason:
            When ``True`` (default), use the LLM to generate a professional
            approval summary.  Set to ``False`` to skip LLM generation
            (useful for testing or when the reason is supplied externally).

        Returns
        -------
        ApprovalRequest
            The newly created immutable approval request.
        """
        approval_id = str(uuid.uuid4())
        req_id = request_id or str(uuid.uuid4())
        payload = payload or {}
        metadata = metadata or {}
        now = time.time()
        ttl = timeout if timeout is not None else self._default_timeout
        expires_at = now + ttl

        _needs, risk_level, auto_reason = self.requires_approval(operation, payload)

        # Optionally generate a professional summary via LLM
        if generate_reason:
            reason = self._generate_approval_summary(
                title=title,
                description=description,
                requester=requester,
                approver=approver,
                operation=operation,
                payload=payload,
                risk_level=risk_level,
                request_id=req_id,
            )
        else:
            reason = auto_reason

        req = ApprovalRequest(
            approval_id=approval_id,
            request_id=req_id,
            requester=requester,
            approver=approver,
            title=title,
            description=description,
            reason=reason,
            risk_level=risk_level,
            payload=payload,
            status=ApprovalStatus.PENDING,
            created_at=now,
            expires_at=expires_at,
            metadata=metadata,
        )

        with self._store_lock:
            self._store[approval_id] = req

        self._logger.info(
            f"[{req_id}] Approval request created: approval_id={approval_id!r}, "
            f"title={title!r}, risk={risk_level.value}, "
            f"approver={approver!r}."
        )
        return req

    def approve(
        self,
        approval_id: str,
        reviewer: str,
        comments: str = "",
        metadata: Mapping[str, Any] | None = None,
    ) -> ApprovalResult:
        """Record a human approval decision for a pending request.

        Parameters
        ----------
        approval_id:
            The ID of the :class:`ApprovalRequest` to approve.
        reviewer:
            Identity of the human who approved.
        comments:
            Optional free-text comments from the reviewer.
        metadata:
            Arbitrary decision metadata.

        Returns
        -------
        ApprovalResult
            Immutable result with ``approved=True`` on success.
        """
        return self._record_decision(
            approval_id=approval_id,
            approved=True,
            reviewer=reviewer,
            comments=comments,
            metadata=metadata or {},
        )

    def reject(
        self,
        approval_id: str,
        reviewer: str,
        comments: str = "",
        metadata: Mapping[str, Any] | None = None,
    ) -> ApprovalResult:
        """Record a human rejection decision for a pending request.

        Parameters
        ----------
        approval_id:
            The ID of the :class:`ApprovalRequest` to reject.
        reviewer:
            Identity of the human who rejected.
        comments:
            Optional rejection reason / comments.
        metadata:
            Arbitrary decision metadata.

        Returns
        -------
        ApprovalResult
            Immutable result with ``approved=False`` on success.
        """
        return self._record_decision(
            approval_id=approval_id,
            approved=False,
            reviewer=reviewer,
            comments=comments,
            metadata=metadata or {},
        )

    def expire(self, approval_id: str) -> ApprovalResult:
        """Force-expire an approval request regardless of its deadline.

        This is useful when a pipeline detects a timeout before the lazy
        expiry check triggers.

        Parameters
        ----------
        approval_id:
            The approval request to expire.

        Returns
        -------
        ApprovalResult
            Immutable result reflecting the expired state.
        """
        with self._store_lock:
            req = self._store.get(approval_id)
            if req is None:
                return self._not_found_result(approval_id)

            if req.status != ApprovalStatus.PENDING:
                # Already decided — return current state
                return self._result_from_request(req, success=False,
                    message=f"Request is already {req.status.value}.")

            # Rebuild as expired (frozen — must create new instance)
            expired_req = ApprovalRequest(
                approval_id=req.approval_id,
                request_id=req.request_id,
                requester=req.requester,
                approver=req.approver,
                title=req.title,
                description=req.description,
                reason=req.reason,
                risk_level=req.risk_level,
                payload=req.payload,
                status=ApprovalStatus.EXPIRED,
                created_at=req.created_at,
                expires_at=req.expires_at,
                metadata=req.metadata,
            )
            self._store[approval_id] = expired_req

        self._logger.info(
            f"Approval request {approval_id!r} force-expired."
        )
        return self._result_from_request(
            expired_req,
            success=True,
            message="Approval request has been expired.",
        )

    def cancel(self, approval_id: str) -> ApprovalResult:
        """Cancel a pending approval request.

        Only PENDING requests can be cancelled.  Decided or expired requests
        cannot be cancelled.

        Parameters
        ----------
        approval_id:
            The approval request to cancel.

        Returns
        -------
        ApprovalResult
            Immutable result reflecting the cancelled state.
        """
        with self._store_lock:
            req = self._store.get(approval_id)
            if req is None:
                return self._not_found_result(approval_id)

            if req.status != ApprovalStatus.PENDING:
                return self._result_from_request(req, success=False,
                    message=f"Cannot cancel a request in state {req.status.value}.")

            cancelled_req = ApprovalRequest(
                approval_id=req.approval_id,
                request_id=req.request_id,
                requester=req.requester,
                approver=req.approver,
                title=req.title,
                description=req.description,
                reason=req.reason,
                risk_level=req.risk_level,
                payload=req.payload,
                status=ApprovalStatus.CANCELLED,
                created_at=req.created_at,
                expires_at=req.expires_at,
                metadata=req.metadata,
            )
            self._store[approval_id] = cancelled_req

        self._logger.info(f"Approval request {approval_id!r} cancelled.")
        return self._result_from_request(
            cancelled_req,
            success=True,
            message="Approval request has been cancelled.",
        )

    def get_request(self, approval_id: str) -> ApprovalRequest | None:
        """Return the current state of an approval request, or ``None``.

        Lazy expiry is applied: if the request is PENDING and past its
        deadline, it is transitioned to EXPIRED before returning.

        Parameters
        ----------
        approval_id:
            The approval request to look up.

        Returns
        -------
        ApprovalRequest | None
            The current state of the request, or ``None`` if not found.
        """
        with self._store_lock:
            req = self._store.get(approval_id)
            if req is None:
                return None
            if req.status == ApprovalStatus.PENDING and req.is_expired():
                expired = ApprovalRequest(
                    approval_id=req.approval_id,
                    request_id=req.request_id,
                    requester=req.requester,
                    approver=req.approver,
                    title=req.title,
                    description=req.description,
                    reason=req.reason,
                    risk_level=req.risk_level,
                    payload=req.payload,
                    status=ApprovalStatus.EXPIRED,
                    created_at=req.created_at,
                    expires_at=req.expires_at,
                    metadata=req.metadata,
                )
                self._store[approval_id] = expired
                self._logger.info(
                    f"Approval request {approval_id!r} lazily expired on read."
                )
                return expired
            return req

    def get_decision(self, approval_id: str) -> ApprovalDecision | None:
        """Return the decision for an approval request, or ``None``.

        Parameters
        ----------
        approval_id:
            The approval request whose decision to retrieve.

        Returns
        -------
        ApprovalDecision | None
            The recorded decision, or ``None`` if none exists.
        """
        with self._store_lock:
            return self._decisions.get(approval_id)

    def list_pending(self) -> tuple[ApprovalRequest, ...]:
        """Return all currently PENDING (non-expired) approval requests.

        Lazy expiry is applied to all stored requests during this scan.

        Returns
        -------
        tuple[ApprovalRequest, ...]
            Immutable snapshot of all pending requests.
        """
        now = time.time()
        pending: list[ApprovalRequest] = []
        with self._store_lock:
            for aid, req in list(self._store.items()):
                if req.status == ApprovalStatus.PENDING:
                    if req.is_expired(now):
                        # Lazily expire
                        expired = ApprovalRequest(
                            approval_id=req.approval_id,
                            request_id=req.request_id,
                            requester=req.requester,
                            approver=req.approver,
                            title=req.title,
                            description=req.description,
                            reason=req.reason,
                            risk_level=req.risk_level,
                            payload=req.payload,
                            status=ApprovalStatus.EXPIRED,
                            created_at=req.created_at,
                            expires_at=req.expires_at,
                            metadata=req.metadata,
                        )
                        self._store[aid] = expired
                    else:
                        pending.append(req)
        return tuple(pending)

    # ------------------------------------------------------------------
    # BaseAgent lifecycle — plan / execute / run
    # ------------------------------------------------------------------

    def plan(
        self,
        operation: str,
        payload: Mapping[str, Any] | None = None,
        *args: Any,
        **kwargs: Any,
    ) -> tuple[bool, RiskLevel, str]:
        """Evaluate whether the operation requires approval — the 'plan' phase.

        Parameters
        ----------
        operation:
            Canonical operation name.
        payload:
            Optional operation parameters for risk evaluation.

        Returns
        -------
        tuple[bool, RiskLevel, str]
            ``(requires_approval, risk_level, reason)``
        """
        self._logger.debug(f"HumanInLoopAgent.plan() for operation={operation!r}.")
        return self.requires_approval(operation, payload, **{
            k: v for k, v in kwargs.items() if k == "force"
        })

    def execute(
        self,
        title: str,
        description: str,
        requester: str,
        approver: str,
        operation: str = "",
        payload: Mapping[str, Any] | None = None,
        *args: Any,
        **kwargs: Any,
    ) -> ApprovalRequest:
        """Create and store an approval request — the 'execute' phase.

        Parameters
        ----------
        title:
            Short human-readable title for the operation.
        description:
            Full description of the operation.
        requester:
            Identity of the person or agent requesting approval.
        approver:
            Identity of the expected human approver.
        operation:
            Canonical operation name.
        payload:
            Operation parameters.

        Returns
        -------
        ApprovalRequest
            The newly created approval request.
        """
        self._logger.debug(
            f"HumanInLoopAgent.execute() creating request for title={title!r}."
        )
        return self.create_request(
            title=title,
            description=description,
            requester=requester,
            approver=approver,
            operation=operation,
            payload=payload,
            **{k: v for k, v in kwargs.items()
               if k in ("request_id", "timeout", "metadata", "generate_reason")},
        )

    def run(
        self,
        request: LLMRequest | Mapping[str, Any],
        *args: Any,
        **kwargs: Any,
    ) -> ApprovalResult | LLMResponse:
        """Main entry point — evaluate and optionally create an approval request.

        Accepts either an :class:`LLMRequest` (pipeline mode) or a plain
        dict/Mapping describing the operation (direct mode).

        Pipeline mode (LLMRequest)
        --------------------------
        The ``user_prompt`` is treated as the operation description.
        ``metadata`` keys used:

        - ``operation``   : operation name (required)
        - ``title``       : short title (defaults to operation)
        - ``requester``   : requester identity
        - ``approver``    : approver identity
        - ``payload``     : dict of operation parameters
        - ``create``      : ``True`` to also create a request (default: ``True``)

        The return value is an :class:`LLMResponse` whose ``text`` is a
        JSON-serialised :class:`ApprovalResult`.

        Direct mode (Mapping)
        ---------------------
        Keys mirror the ``metadata`` keys above.  Returns an
        :class:`ApprovalResult` directly.

        Parameters
        ----------
        request:
            LLMRequest for pipeline integration or a plain dict for direct use.

        Returns
        -------
        ApprovalResult | LLMResponse
        """
        t_start = time.perf_counter()

        if isinstance(request, LLMRequest):
            return self._run_pipeline(request, t_start)
        elif isinstance(request, dict):
            return self._run_direct(request, t_start)
        else:
            raise TypeError(
                f"HumanInLoopAgent.run() expects LLMRequest or dict, "
                f"got {type(request).__name__!r}."
            )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _generate_approval_summary(
        self,
        title: str,
        description: str,
        requester: str,
        approver: str,
        operation: str,
        payload: Mapping[str, Any],
        risk_level: RiskLevel,
        request_id: str,
    ) -> str:
        """Use the LLM to generate a professional approval summary.

        Falls back to a rule-based description if the LLM call fails or
        the prompt templates are unavailable.
        """
        try:
            system_prompt = self.render_prompt("human_system")
        except Exception:
            system_prompt = (
                "You are an enterprise approval assistant. Be conservative. "
                "Evaluate whether human approval is needed. Return JSON with "
                "'requires_approval', 'risk_level', 'reason', "
                "'recommended_action', 'summary'."
            )

        payload_str = json.dumps(dict(payload), indent=2) if payload else "{}"
        try:
            user_prompt = self.render_prompt(
                "human_review",
                title=title,
                description=description,
                requester=requester,
                approver=approver,
                risk_context=risk_level.value,
                payload=payload_str,
                context=operation or "No additional context.",
            )
        except Exception:
            user_prompt = (
                f"Generate an approval summary for: {title}\n"
                f"Description: {description}\n"
                f"Risk level: {risk_level.value}\n"
                f"Payload: {payload_str}\n"
                "Return JSON with 'requires_approval', 'risk_level', "
                "'reason', 'recommended_action', 'summary'."
            )

        llm_req = LLMRequest(
            user_prompt=user_prompt,
            system_prompt=system_prompt,
            request_id=request_id,
            generation_config=GenerationConfig(response_format=ResponseFormat.JSON),
            metadata={"agent": "human_in_loop", "title": title},
        )

        try:
            resp = self.generate_json(llm_req)
            data = json.loads(resp.text or "{}")
            return data.get("reason") or data.get("summary") or (
                f"Operation '{title}' requires human approval "
                f"(risk: {risk_level.value})."
            )
        except Exception as exc:
            self._logger.warning(
                f"[{request_id}] LLM approval summary failed: {exc}. "
                "Using rule-based fallback."
            )
            return (
                f"Operation '{title}' requires human approval "
                f"(risk: {risk_level.value}). "
                f"Description: {description}"
            )

    def _record_decision(
        self,
        approval_id: str,
        approved: bool,
        reviewer: str,
        comments: str,
        metadata: Mapping[str, Any],
    ) -> ApprovalResult:
        """Internal: record an approve or reject decision."""
        now = time.time()
        new_status = ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED

        with self._store_lock:
            req = self._store.get(approval_id)
            if req is None:
                return self._not_found_result(approval_id)

            if req.status != ApprovalStatus.PENDING:
                return self._result_from_request(
                    req,
                    success=False,
                    message=(
                        f"Cannot record decision: request is already "
                        f"{req.status.value}."
                    ),
                )

            if req.is_expired(now):
                # Lazily expire before recording decision
                expired = ApprovalRequest(
                    approval_id=req.approval_id,
                    request_id=req.request_id,
                    requester=req.requester,
                    approver=req.approver,
                    title=req.title,
                    description=req.description,
                    reason=req.reason,
                    risk_level=req.risk_level,
                    payload=req.payload,
                    status=ApprovalStatus.EXPIRED,
                    created_at=req.created_at,
                    expires_at=req.expires_at,
                    metadata=req.metadata,
                )
                self._store[approval_id] = expired
                return self._result_from_request(
                    expired,
                    success=False,
                    message="Approval request has expired; decision cannot be recorded.",
                )

            # Transition to decided state
            decided_req = ApprovalRequest(
                approval_id=req.approval_id,
                request_id=req.request_id,
                requester=req.requester,
                approver=req.approver,
                title=req.title,
                description=req.description,
                reason=req.reason,
                risk_level=req.risk_level,
                payload=req.payload,
                status=new_status,
                created_at=req.created_at,
                expires_at=req.expires_at,
                metadata=req.metadata,
            )
            self._store[approval_id] = decided_req

            decision = ApprovalDecision(
                approval_id=approval_id,
                approved=approved,
                reviewer=reviewer,
                comments=comments,
                decision_time=now,
                metadata=metadata,
            )
            self._decisions[approval_id] = decision

        verb = "approved" if approved else "rejected"
        self._logger.info(
            f"Approval request {approval_id!r} {verb} by {reviewer!r}."
        )
        return self._result_from_request(
            decided_req,
            success=True,
            message=f"Approval request {verb} by {reviewer!r}.",
        )

    def _result_from_request(
        self,
        req: ApprovalRequest,
        success: bool,
        message: str,
    ) -> ApprovalResult:
        """Build an :class:`ApprovalResult` from a stored request."""
        approved: bool | None = None
        if req.status == ApprovalStatus.APPROVED:
            approved = True
        elif req.status in (
            ApprovalStatus.REJECTED,
            ApprovalStatus.EXPIRED,
            ApprovalStatus.CANCELLED,
        ):
            approved = False

        return ApprovalResult(
            success=success,
            approval_required=True,
            approved=approved,
            approval_id=req.approval_id,
            status=req.status.value,
            message=message,
            request_id=req.request_id,
            risk_level=req.risk_level.value,
            metadata={
                "title": req.title,
                "requester": req.requester,
                "approver": req.approver,
                "created_at": req.created_at,
                "expires_at": req.expires_at,
            },
        )

    def _not_found_result(self, approval_id: str) -> ApprovalResult:
        """Build a not-found :class:`ApprovalResult`."""
        return ApprovalResult(
            success=False,
            approval_required=False,
            approved=None,
            approval_id=approval_id,
            status="NOT_FOUND",
            message=f"Approval request {approval_id!r} not found.",
            request_id="",
        )

    def _run_pipeline(self, request: LLMRequest, t_start: float) -> LLMResponse:
        """Handle run() when called with an LLMRequest (pipeline mode)."""
        req_id = request.request_id
        meta = request.metadata or {}

        operation = str(meta.get("operation", ""))
        title = str(meta.get("title", operation or "Enterprise Operation"))
        requester = str(meta.get("requester", "system"))
        approver = str(meta.get("approver", "manager"))
        payload: Mapping[str, Any] = meta.get("payload", {})  # type: ignore[assignment]
        create = bool(meta.get("create", True))

        needs, risk, reason = self.requires_approval(operation, payload)

        if not needs:
            result = ApprovalResult(
                success=True,
                approval_required=False,
                approved=None,
                approval_id="",
                status=ApprovalStatus.PENDING.value,
                message=reason,
                request_id=req_id,
                risk_level=risk.value,
            )
        elif create:
            req_obj = self.create_request(
                title=title,
                description=request.user_prompt,
                requester=requester,
                approver=approver,
                operation=operation,
                payload=payload,
                request_id=req_id,
            )
            result = self._result_from_request(
                req_obj,
                success=True,
                message=f"Approval request created. Awaiting decision by {approver!r}.",
            )
        else:
            result = ApprovalResult(
                success=True,
                approval_required=True,
                approved=None,
                approval_id="",
                status=ApprovalStatus.PENDING.value,
                message=reason,
                request_id=req_id,
                risk_level=risk.value,
            )

        elapsed_ms = (time.perf_counter() - t_start) * 1000
        self._logger.info(
            f"[{req_id}] run() pipeline complete in {elapsed_ms:.1f}ms. "
            f"approval_required={result.approval_required}"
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

    def _run_direct(
        self, data: Mapping[str, Any], t_start: float
    ) -> ApprovalResult:
        """Handle run() when called with a plain dict (direct mode)."""
        operation = str(data.get("operation", ""))
        title = str(data.get("title", operation or "Enterprise Operation"))
        requester = str(data.get("requester", "system"))
        approver = str(data.get("approver", "manager"))
        description = str(data.get("description", title))
        payload: Mapping[str, Any] = data.get("payload", {})  # type: ignore[assignment]
        request_id = str(data.get("request_id", str(uuid.uuid4())))
        create = bool(data.get("create", True))

        needs, risk, reason = self.requires_approval(operation, payload)

        if not needs:
            return ApprovalResult(
                success=True,
                approval_required=False,
                approved=None,
                approval_id="",
                status="NOT_REQUIRED",
                message=reason,
                request_id=request_id,
                risk_level=risk.value,
            )

        if not create:
            return ApprovalResult(
                success=True,
                approval_required=True,
                approved=None,
                approval_id="",
                status=ApprovalStatus.PENDING.value,
                message=reason,
                request_id=request_id,
                risk_level=risk.value,
            )

        req_obj = self.create_request(
            title=title,
            description=description,
            requester=requester,
            approver=approver,
            operation=operation,
            payload=payload,
            request_id=request_id,
        )
        result = self._result_from_request(
            req_obj,
            success=True,
            message=f"Approval request created. Awaiting decision by {approver!r}.",
        )
        elapsed_ms = (time.perf_counter() - t_start) * 1000
        self._logger.info(
            f"[{request_id}] run() direct complete in {elapsed_ms:.1f}ms."
        )
        return result


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------

__all__: list[str] = [
    "HumanInLoopAgent",
    "ApprovalRequest",
    "ApprovalDecision",
    "ApprovalResult",
    "ApprovalStatus",
    "RiskLevel",
]
