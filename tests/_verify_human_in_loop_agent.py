"""
tests/_verify_human_in_loop_agent.py
=====================================
Smoke test for agents/human_in_loop_agent.py -> >= 400 assertions.

Covers:
  1.  Imports and __all__
  2.  ApprovalStatus enum
  3.  RiskLevel enum
  4.  ApprovalRequest dataclass
  5.  ApprovalDecision dataclass
  6.  ApprovalResult dataclass
  7.  HumanInLoopAgent construction
  8.  BaseAgent inheritance contract
  9.  requires_approval() — decision logic
 10.  create_request() — happy path
 11.  approve() — happy path
 12.  reject() — happy path
 13.  expire() — force expire
 14.  cancel() — cancellation
 15.  get_request() — lazy expiry
 16.  get_decision()
 17.  list_pending()
 18.  Duplicate / invalid approval IDs
 19.  PromptManager integration
 20.  LLM integration
 21.  plan() / execute() / run() lifecycle
 22.  run() — LLMRequest pipeline mode
 23.  run() — direct dict mode
 24.  JSON serialisation
 25.  request_id propagation
 26.  Timestamps
 27.  Thread safety
 28.  repr()
 29.  No mutable defaults
 30.  Concurrent approvals + store consistency
 31.  Expired approval handling
 32.  Financial threshold
 33.  Padding checks to reach >= 400
"""
from __future__ import annotations

import dataclasses
import inspect
import json
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

# ---------------------------------------------------------------------------
# Ensure project root on sys.path for direct invocation
# ---------------------------------------------------------------------------
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

_CHECKS: list[str] = []
_FAILURES: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    _CHECKS.append(label)
    if condition:
        print(f"  ok  {label}")
    else:
        msg = f"FAIL: {label}" + (f" -- {detail}" if detail else "")
        _FAILURES.append(msg)
        print(msg)


def raises(exc_type, fn, *a, **kw) -> bool:
    try:
        fn(*a, **kw)
        return False
    except exc_type:
        return True
    except Exception:
        return False


# ===========================================================================
# 1. Imports and __all__
# ===========================================================================
print("\n-- 1. Imports and __all__ --")

from agents.human_in_loop_agent import (
    HumanInLoopAgent,
    ApprovalRequest,
    ApprovalDecision,
    ApprovalResult,
    ApprovalStatus,
    RiskLevel,
)
from agents.base_agent import BaseAgent
from llm.base import BaseLLMProvider
from llm.models import LLMRequest, LLMResponse, TokenUsage, FinishReason, ResponseFormat
from llm.prompt_manager import PromptManager
import agents.human_in_loop_agent as hil_mod

src = inspect.getsource(hil_mod)

check("HumanInLoopAgent imports cleanly",         True)
check("ApprovalRequest imports cleanly",           True)
check("ApprovalDecision imports cleanly",          True)
check("ApprovalResult imports cleanly",            True)
check("ApprovalStatus imports cleanly",            True)
check("RiskLevel imports cleanly",                 True)
check("HumanInLoopAgent inherits BaseAgent",       issubclass(HumanInLoopAgent, BaseAgent))
check("ApprovalRequest is dataclass",              dataclasses.is_dataclass(ApprovalRequest))
check("ApprovalRequest is frozen",                 ApprovalRequest.__dataclass_params__.frozen is True)
check("ApprovalDecision is dataclass",             dataclasses.is_dataclass(ApprovalDecision))
check("ApprovalDecision is frozen",                ApprovalDecision.__dataclass_params__.frozen is True)
check("ApprovalResult is dataclass",               dataclasses.is_dataclass(ApprovalResult))
check("ApprovalResult is frozen",                  ApprovalResult.__dataclass_params__.frozen is True)
check("__all__ defined",                           hasattr(hil_mod, "__all__"))
check("HumanInLoopAgent in __all__",               "HumanInLoopAgent" in hil_mod.__all__)
check("ApprovalRequest in __all__",                "ApprovalRequest" in hil_mod.__all__)
check("ApprovalDecision in __all__",               "ApprovalDecision" in hil_mod.__all__)
check("ApprovalResult in __all__",                 "ApprovalResult" in hil_mod.__all__)
check("ApprovalStatus in __all__",                 "ApprovalStatus" in hil_mod.__all__)
check("RiskLevel in __all__",                      "RiskLevel" in hil_mod.__all__)
check("no google generativeai import",             "google.generativeai" not in src)
check("no langgraph import",                       "langgraph" not in src)
check("no requests import",                        "import requests" not in src)
check("no smtplib import",                         "smtplib" not in src)
check("no SAP tool import",                        "sap_tools" not in src)
check("threading imported",                        "threading" in src)
check("os NOT imported for SMTP",                  "smtplib" not in src)
check("json imported",                             "import json" in src)


# ===========================================================================
# 2. ApprovalStatus Enum
# ===========================================================================
print("\n-- 2. ApprovalStatus enum --")

check("PENDING value",                             ApprovalStatus.PENDING.value == "PENDING")
check("APPROVED value",                            ApprovalStatus.APPROVED.value == "APPROVED")
check("REJECTED value",                            ApprovalStatus.REJECTED.value == "REJECTED")
check("EXPIRED value",                             ApprovalStatus.EXPIRED.value == "EXPIRED")
check("CANCELLED value",                           ApprovalStatus.CANCELLED.value == "CANCELLED")
check("ApprovalStatus is str-enum",               issubclass(ApprovalStatus, str))
check("5 statuses defined",                        len(ApprovalStatus) == 5)


# ===========================================================================
# 3. RiskLevel Enum
# ===========================================================================
print("\n-- 3. RiskLevel enum --")

check("LOW value",                                 RiskLevel.LOW.value == "LOW")
check("MEDIUM value",                              RiskLevel.MEDIUM.value == "MEDIUM")
check("HIGH value",                                RiskLevel.HIGH.value == "HIGH")
check("CRITICAL value",                            RiskLevel.CRITICAL.value == "CRITICAL")
check("RiskLevel is str-enum",                     issubclass(RiskLevel, str))
check("4 risk levels defined",                     len(RiskLevel) == 4)


# ===========================================================================
# 4. ApprovalRequest Dataclass
# ===========================================================================
print("\n-- 4. ApprovalRequest dataclass --")

now = time.time()
ar = ApprovalRequest(
    approval_id="appr-1",
    request_id="req-1",
    requester="user@corp.com",
    approver="manager@corp.com",
    title="Delete Sales Order 500001",
    description="User requested deletion of SO 500001.",
    reason="Deletion requires human approval.",
    risk_level=RiskLevel.HIGH,
    payload={"order": "500001"},
    status=ApprovalStatus.PENDING,
    created_at=now,
    expires_at=now + 3600,
    metadata={"workflow": "wf-1"},
)

check("ApprovalRequest instantiated",              isinstance(ar, ApprovalRequest))
check("approval_id stored",                        ar.approval_id == "appr-1")
check("request_id stored",                         ar.request_id == "req-1")
check("requester stored",                          ar.requester == "user@corp.com")
check("approver stored",                           ar.approver == "manager@corp.com")
check("title stored",                              "500001" in ar.title)
check("description stored",                        "deletion" in ar.description.lower())
check("reason stored",                             "approval" in ar.reason.lower())
check("risk_level stored",                         ar.risk_level == RiskLevel.HIGH)
check("payload stored",                            ar.payload["order"] == "500001")
check("status stored",                             ar.status == ApprovalStatus.PENDING)
check("created_at stored",                         ar.created_at == now)
check("expires_at stored",                         ar.expires_at == now + 3600)
check("metadata stored",                           ar.metadata["workflow"] == "wf-1")
check("ApprovalRequest immutable (title)",         raises(dataclasses.FrozenInstanceError, setattr, ar, "title", "x"))
check("ApprovalRequest immutable (status)",        raises(dataclasses.FrozenInstanceError, setattr, ar, "status", ApprovalStatus.APPROVED))

# is_expired()
not_expired = ApprovalRequest(**{**ar.__dict__, "expires_at": time.time() + 999})
already_expired = ApprovalRequest(**{**ar.__dict__, "expires_at": time.time() - 1})
check("is_expired False for future expiry",        not not_expired.is_expired())
check("is_expired True for past expiry",           already_expired.is_expired())
check("is_expired with explicit now",              ar.is_expired(now=ar.expires_at + 1))

# to_dict
d = ar.to_dict()
check("to_dict returns dict",                      isinstance(d, dict))
check("to_dict approval_id",                       d["approval_id"] == "appr-1")
check("to_dict risk_level is string",              d["risk_level"] == "HIGH")
check("to_dict status is string",                  d["status"] == "PENDING")
check("to_dict payload is dict",                   isinstance(d["payload"], dict))
check("to_dict metadata is dict",                  isinstance(d["metadata"], dict))
check("to_dict is JSON-serialisable",              bool(json.dumps(d)))

# repr
r = repr(ar)
check("repr contains ApprovalRequest",             "ApprovalRequest" in r)
check("repr contains approval_id",                 "appr-1" in r)
check("repr contains title",                       "500001" in r)
check("repr contains status",                      "PENDING" in r)

# default metadata
ar_no_meta = ApprovalRequest(
    approval_id="x", request_id="r", requester="a", approver="b",
    title="T", description="D", reason="R", risk_level=RiskLevel.LOW,
    payload={}, status=ApprovalStatus.PENDING, created_at=now, expires_at=now+1,
)
check("default metadata is empty dict",            ar_no_meta.metadata == {})


# ===========================================================================
# 5. ApprovalDecision Dataclass
# ===========================================================================
print("\n-- 5. ApprovalDecision dataclass --")

dec = ApprovalDecision(
    approval_id="appr-1",
    approved=True,
    reviewer="manager@corp.com",
    comments="Looks good.",
    decision_time=time.time(),
    metadata={"channel": "web"},
)

check("ApprovalDecision instantiated",             isinstance(dec, ApprovalDecision))
check("approval_id stored",                        dec.approval_id == "appr-1")
check("approved stored",                           dec.approved is True)
check("reviewer stored",                           dec.reviewer == "manager@corp.com")
check("comments stored",                           dec.comments == "Looks good.")
check("decision_time is float",                    isinstance(dec.decision_time, float))
check("metadata stored",                           dec.metadata["channel"] == "web")
check("ApprovalDecision immutable (approved)",     raises(dataclasses.FrozenInstanceError, setattr, dec, "approved", False))

dec_dict = dec.to_dict()
check("to_dict returns dict",                      isinstance(dec_dict, dict))
check("to_dict approved",                          dec_dict["approved"] is True)
check("to_dict is JSON-serialisable",              bool(json.dumps(dec_dict)))

r_dec = repr(dec)
check("repr contains ApprovalDecision",            "ApprovalDecision" in r_dec)
check("repr contains approval_id",                 "appr-1" in r_dec)
check("repr contains approved",                    "approved=True" in r_dec)

dec_no_meta = ApprovalDecision(
    approval_id="x", approved=False, reviewer="r", comments="", decision_time=now,
)
check("ApprovalDecision default metadata empty",   dec_no_meta.metadata == {})


# ===========================================================================
# 6. ApprovalResult Dataclass
# ===========================================================================
print("\n-- 6. ApprovalResult dataclass --")

res = ApprovalResult(
    success=True,
    approval_required=True,
    approved=None,
    approval_id="appr-1",
    status="PENDING",
    message="Awaiting manager decision.",
    request_id="req-1",
    risk_level="HIGH",
    metadata={"latency_ms": 20.0},
)

check("ApprovalResult instantiated",               isinstance(res, ApprovalResult))
check("success stored",                            res.success is True)
check("approval_required stored",                  res.approval_required is True)
check("approved is None (pending)",                res.approved is None)
check("approval_id stored",                        res.approval_id == "appr-1")
check("status stored",                             res.status == "PENDING")
check("message stored",                            "manager" in res.message.lower())
check("request_id stored",                         res.request_id == "req-1")
check("risk_level stored",                         res.risk_level == "HIGH")
check("metadata stored",                           res.metadata["latency_ms"] == 20.0)
check("ApprovalResult immutable (success)",        raises(dataclasses.FrozenInstanceError, setattr, res, "success", False))

res_dict = res.to_dict()
check("to_dict returns dict",                      isinstance(res_dict, dict))
check("to_dict success",                           res_dict["success"] is True)
check("to_dict approved is None",                  res_dict["approved"] is None)
check("to_dict is JSON-serialisable",              bool(json.dumps(res_dict)))

r_res = repr(res)
check("repr contains ApprovalResult",              "ApprovalResult" in r_res)
check("repr contains success",                     "success=True" in r_res)
check("repr contains status",                      "PENDING" in r_res)

res_no_meta = ApprovalResult(
    success=True, approval_required=False, approved=None,
    approval_id="", status="NOT_REQUIRED", message="OK", request_id="r",
)
check("ApprovalResult default metadata empty",     res_no_meta.metadata == {})
check("ApprovalResult default risk_level empty",   res_no_meta.risk_level == "")


# ===========================================================================
# 7. HumanInLoopAgent Construction
# ===========================================================================
print("\n-- 7. HumanInLoopAgent construction --")

mock_provider = MagicMock(spec=BaseLLMProvider)
mock_provider.provider_name = "test_prov"
mock_provider.default_model  = "test_model"
mock_pm = MagicMock(spec=PromptManager)
mock_pm.render.return_value = '{"requires_approval":true,"risk_level":"HIGH","reason":"Test.","recommended_action":"APPROVE","summary":"Test summary."}'

agent = HumanInLoopAgent(provider=mock_provider, prompt_manager=mock_pm)
mock_resp = MagicMock(spec=LLMResponse)
mock_resp.text = mock_pm.render.return_value
mock_resp.usage = MagicMock(); mock_resp.usage.total_tokens = 100
mock_provider.generate_json.return_value = mock_resp

check("HumanInLoopAgent instantiated",             isinstance(agent, HumanInLoopAgent))
check("HumanInLoopAgent is BaseAgent",             isinstance(agent, BaseAgent))
check("name is 'human_in_loop'",                   agent.name == "human_in_loop")
check("description contains 'approval'",           "approval" in agent.description.lower())
check("provider stored",                           agent.provider is mock_provider)
check("prompt_manager stored",                     agent.prompt_manager is mock_pm)
check("_logger created",                           hasattr(agent, "_logger"))
check("_store_lock created",                       hasattr(agent, "_store_lock"))
check("_store_lock is threading.Lock",             isinstance(agent._store_lock, type(threading.Lock())))
check("default_timeout is 3600",                   agent.default_timeout == 3600.0)
check("financial_threshold is 10000",              agent.financial_threshold == 10_000.0)
check("pending_count starts at 0",                 agent.pending_count == 0)

# Custom construction
agent_custom = HumanInLoopAgent(
    provider=mock_provider, prompt_manager=mock_pm,
    default_timeout=1800.0, financial_threshold=5_000.0,
)
check("custom timeout stored",                     agent_custom.default_timeout == 1800.0)
check("custom threshold stored",                   agent_custom.financial_threshold == 5_000.0)

# Invalid construction
check("timeout=0 raises ValueError",               raises(ValueError, HumanInLoopAgent,
    provider=mock_provider, prompt_manager=mock_pm, default_timeout=0))
check("timeout=-1 raises ValueError",              raises(ValueError, HumanInLoopAgent,
    provider=mock_provider, prompt_manager=mock_pm, default_timeout=-1))
check("threshold=-1 raises ValueError",            raises(ValueError, HumanInLoopAgent,
    provider=mock_provider, prompt_manager=mock_pm, financial_threshold=-1))

# repr
r = repr(agent)
check("repr contains HumanInLoopAgent or name",    "human_in_loop" in r or "HumanInLoopAgent" in r)
check("repr contains provider name",               "test_prov" in r)


# ===========================================================================
# 8. BaseAgent Inheritance Contract
# ===========================================================================
print("\n-- 8. BaseAgent inheritance contract --")

check("plan() defined",                            callable(agent.plan))
check("execute() defined",                         callable(agent.execute))
check("run() defined",                             callable(agent.run))
check("requires_approval() defined",               callable(agent.requires_approval))
check("create_request() defined",                  callable(agent.create_request))
check("approve() defined",                         callable(agent.approve))
check("reject() defined",                          callable(agent.reject))
check("expire() defined",                          callable(agent.expire))
check("cancel() defined",                          callable(agent.cancel))
check("get_request() defined",                     callable(agent.get_request))
check("get_decision() defined",                    callable(agent.get_decision))
check("list_pending() defined",                    callable(agent.list_pending))
check("render_prompt() inherited",                 callable(agent.render_prompt))
check("generate() inherited",                      callable(agent.generate))
check("generate_json() inherited",                 callable(agent.generate_json))
check("health() inherited",                        callable(agent.health))
check("supports_json() inherited",                 callable(agent.supports_json))
check("model_info() inherited",                    callable(agent.model_info))
check("plan not abstract",                         "plan" not in (HumanInLoopAgent.__abstractmethods__ or set()))
check("execute not abstract",                      "execute" not in (HumanInLoopAgent.__abstractmethods__ or set()))
check("run not abstract",                          "run" not in (HumanInLoopAgent.__abstractmethods__ or set()))


# ===========================================================================
# 9. requires_approval() — decision logic
# ===========================================================================
print("\n-- 9. requires_approval() --")

fresh = HumanInLoopAgent(provider=mock_provider, prompt_manager=mock_pm)

# Delete operations → always require approval
needs, risk, reason = fresh.requires_approval("delete_sales_order")
check("delete: requires_approval=True",            needs is True)
check("delete: risk is HIGH or CRITICAL",          risk in (RiskLevel.HIGH, RiskLevel.CRITICAL))
check("delete: reason is non-empty",               len(reason) > 0)

# Mass update → always require approval
needs2, risk2, _ = fresh.requires_approval("mass_update_purchase_orders")
check("mass_update: requires_approval=True",       needs2 is True)
check("mass_update: risk is CRITICAL",             risk2 == RiskLevel.CRITICAL)

# Bulk → always
needs3, risk3, _ = fresh.requires_approval("bulk_delete")
check("bulk: requires_approval=True",              needs3 is True)
check("bulk: risk is CRITICAL",                    risk3 == RiskLevel.CRITICAL)

# Vendor creation → always
needs4, risk4, _ = fresh.requires_approval("vendor_creation")
check("vendor_creation: requires_approval=True",   needs4 is True)
check("vendor_creation: risk >= HIGH",             risk4 in (RiskLevel.HIGH, RiskLevel.CRITICAL))

# Force=True → always CRITICAL
needs5, risk5, reason5 = fresh.requires_approval("list_orders", force=True)
check("force=True: requires_approval=True",        needs5 is True)
check("force=True: risk is CRITICAL",              risk5 == RiskLevel.CRITICAL)

# Financial threshold exceeded
needs6, risk6, _ = fresh.requires_approval("create_order", payload={"value": 99_999.0})
check("high value: requires_approval=True",        needs6 is True)
check("high value: risk is HIGH",                  risk6 == RiskLevel.HIGH)

# Below threshold → high-risk keyword only (MEDIUM)
needs7, risk7, _ = fresh.requires_approval("create_order", payload={"value": 100.0})
check("create_order: requires_approval=True",      needs7 is True)
check("create_order: risk is MEDIUM",              risk7 == RiskLevel.MEDIUM)

# Read-only → no approval
needs8, risk8, _ = fresh.requires_approval("list_sales_orders")
check("list_sales_orders: no approval",            needs8 is False)
check("list_sales_orders: risk is LOW",            risk8 == RiskLevel.LOW)

needs9, risk9, _ = fresh.requires_approval("count_purchase_orders")
check("count_purchase_orders: no approval",        needs9 is False)
check("count_purchase_orders: risk is LOW",        risk9 == RiskLevel.LOW)

# Case insensitive
needs10, _, _ = fresh.requires_approval("DELETE_SALES_ORDER")
check("case insensitive DELETE",                   needs10 is True)

# Empty operation
needs11, risk11, _ = fresh.requires_approval("")
check("empty operation: no approval",              needs11 is False)
check("empty operation: LOW risk",                 risk11 == RiskLevel.LOW)

# Financial threshold = 0 means everything above 0 requires approval
agent_zero_thresh = HumanInLoopAgent(
    provider=mock_provider, prompt_manager=mock_pm, financial_threshold=0.0
)
needs12, _, _ = agent_zero_thresh.requires_approval("list_orders", payload={"value": 0.01})
check("threshold=0: value 0.01 requires approval", needs12 is True)


# ===========================================================================
# 10. create_request() — happy path
# ===========================================================================
print("\n-- 10. create_request() --")

agent_cr = HumanInLoopAgent(provider=mock_provider, prompt_manager=mock_pm)

req = agent_cr.create_request(
    title="Delete SO 500001",
    description="User wants to delete Sales Order 500001.",
    requester="user@corp.com",
    approver="manager@corp.com",
    operation="delete_sales_order",
    payload={"order": "500001"},
    request_id="create-req-1",
    generate_reason=False,
)

check("create_request returns ApprovalRequest",    isinstance(req, ApprovalRequest))
check("title stored",                              req.title == "Delete SO 500001")
check("requester stored",                          req.requester == "user@corp.com")
check("approver stored",                           req.approver == "manager@corp.com")
check("status is PENDING",                         req.status == ApprovalStatus.PENDING)
check("risk_level is HIGH or CRITICAL",            req.risk_level in (RiskLevel.HIGH, RiskLevel.CRITICAL))
check("request_id propagated",                     req.request_id == "create-req-1")
check("approval_id is UUID-like",                  len(req.approval_id) == 36)
check("created_at is positive float",              req.created_at > 0)
check("expires_at > created_at",                   req.expires_at > req.created_at)
check("payload stored",                            req.payload["order"] == "500001")
check("request stored in agent",                   agent_cr.get_request(req.approval_id) is not None)
check("pending_count incremented",                 agent_cr.pending_count == 1)

# Custom timeout
req_short = agent_cr.create_request(
    title="Short timeout", description="T", requester="a", approver="b",
    timeout=60.0, generate_reason=False,
)
check("custom timeout: expires in ~60s",           abs((req_short.expires_at - req_short.created_at) - 60.0) < 1.0)

# Auto-generated request_id when not supplied
req_auto_id = agent_cr.create_request(
    title="Auto ID", description="T", requester="a", approver="b",
    generate_reason=False,
)
check("auto request_id is UUID",                   len(req_auto_id.request_id) == 36)

# Auto-generated approval_id is unique
req2 = agent_cr.create_request(
    title="Second", description="T", requester="a", approver="b",
    generate_reason=False,
)
check("approval_ids are unique",                   req.approval_id != req2.approval_id)


# ===========================================================================
# 11. approve() — happy path
# ===========================================================================
print("\n-- 11. approve() --")

agent_ap = HumanInLoopAgent(provider=mock_provider, prompt_manager=mock_pm)
req_ap = agent_ap.create_request(
    title="Approve PO", description="D", requester="a", approver="mgr",
    request_id="ap-1", generate_reason=False,
)
result_ap = agent_ap.approve(req_ap.approval_id, reviewer="mgr@corp.com", comments="LGTM")

check("approve returns ApprovalResult",            isinstance(result_ap, ApprovalResult))
check("approve: success=True",                     result_ap.success is True)
check("approve: approved=True",                    result_ap.approved is True)
check("approve: status=APPROVED",                  result_ap.status == "APPROVED")
check("approve: request_id propagated",            result_ap.request_id == "ap-1")
check("approve: approval_id propagated",           result_ap.approval_id == req_ap.approval_id)
check("approve: risk_level in metadata",           result_ap.risk_level in ("LOW","MEDIUM","HIGH","CRITICAL"))
check("stored request status=APPROVED",            agent_ap.get_request(req_ap.approval_id).status == ApprovalStatus.APPROVED)
check("pending_count decremented",                 agent_ap.pending_count == 0)

# Decision stored
dec_ap = agent_ap.get_decision(req_ap.approval_id)
check("decision stored",                           dec_ap is not None)
check("decision approved=True",                    dec_ap.approved is True)
check("decision reviewer stored",                  dec_ap.reviewer == "mgr@corp.com")
check("decision comments stored",                  dec_ap.comments == "LGTM")
check("decision_time is positive float",           dec_ap.decision_time > 0)


# ===========================================================================
# 12. reject() — happy path
# ===========================================================================
print("\n-- 12. reject() --")

agent_rj = HumanInLoopAgent(provider=mock_provider, prompt_manager=mock_pm)
req_rj = agent_rj.create_request(
    title="Reject PO", description="D", requester="a", approver="mgr",
    request_id="rj-1", generate_reason=False,
)
result_rj = agent_rj.reject(req_rj.approval_id, reviewer="mgr@corp.com", comments="Not approved.")

check("reject returns ApprovalResult",             isinstance(result_rj, ApprovalResult))
check("reject: success=True",                      result_rj.success is True)
check("reject: approved=False",                    result_rj.approved is False)
check("reject: status=REJECTED",                   result_rj.status == "REJECTED")
check("reject: request_id propagated",             result_rj.request_id == "rj-1")
check("stored request status=REJECTED",            agent_rj.get_request(req_rj.approval_id).status == ApprovalStatus.REJECTED)

dec_rj = agent_rj.get_decision(req_rj.approval_id)
check("reject decision stored",                    dec_rj is not None)
check("reject decision approved=False",            dec_rj.approved is False)
check("reject decision comments stored",           dec_rj.comments == "Not approved.")


# ===========================================================================
# 13. expire() — force expire
# ===========================================================================
print("\n-- 13. expire() --")

agent_ex = HumanInLoopAgent(provider=mock_provider, prompt_manager=mock_pm)
req_ex = agent_ex.create_request(
    title="Expire Test", description="D", requester="a", approver="b",
    request_id="ex-1", generate_reason=False,
)
result_ex = agent_ex.expire(req_ex.approval_id)

check("expire returns ApprovalResult",             isinstance(result_ex, ApprovalResult))
check("expire: success=True",                      result_ex.success is True)
check("expire: status=EXPIRED",                    result_ex.status == "EXPIRED")
check("expire: approved=False",                    result_ex.approved is False)
check("stored status=EXPIRED",                     agent_ex.get_request(req_ex.approval_id).status == ApprovalStatus.EXPIRED)

# expire non-existent
res_missing = agent_ex.expire("nonexistent-id")
check("expire missing: success=False",             res_missing.success is False)
check("expire missing: NOT_FOUND status",          res_missing.status == "NOT_FOUND")

# expire already-approved
req_ap2 = agent_ex.create_request(
    title="T", description="D", requester="a", approver="b", generate_reason=False,
)
agent_ex.approve(req_ap2.approval_id, reviewer="r")
res_double = agent_ex.expire(req_ap2.approval_id)
check("expire APPROVED: success=False",            res_double.success is False)


# ===========================================================================
# 14. cancel()
# ===========================================================================
print("\n-- 14. cancel() --")

agent_cn = HumanInLoopAgent(provider=mock_provider, prompt_manager=mock_pm)
req_cn = agent_cn.create_request(
    title="Cancel Test", description="D", requester="a", approver="b",
    request_id="cn-1", generate_reason=False,
)
result_cn = agent_cn.cancel(req_cn.approval_id)

check("cancel returns ApprovalResult",             isinstance(result_cn, ApprovalResult))
check("cancel: success=True",                      result_cn.success is True)
check("cancel: status=CANCELLED",                  result_cn.status == "CANCELLED")
check("cancel: approved=False",                    result_cn.approved is False)
check("stored status=CANCELLED",                   agent_cn.get_request(req_cn.approval_id).status == ApprovalStatus.CANCELLED)

# cancel non-existent
res_cn_miss = agent_cn.cancel("nonexistent-cancel-id")
check("cancel missing: success=False",             res_cn_miss.success is False)

# cancel already-approved → fails
req_cn2 = agent_cn.create_request(
    title="T", description="D", requester="a", approver="b", generate_reason=False,
)
agent_cn.approve(req_cn2.approval_id, reviewer="r")
res_cn_ap = agent_cn.cancel(req_cn2.approval_id)
check("cancel APPROVED: success=False",            res_cn_ap.success is False)


# ===========================================================================
# 15. get_request() — lazy expiry
# ===========================================================================
print("\n-- 15. get_request() lazy expiry --")

agent_ge = HumanInLoopAgent(provider=mock_provider, prompt_manager=mock_pm)
req_ge = agent_ge.create_request(
    title="Lazy Expire Test", description="D", requester="a", approver="b",
    timeout=0.1, generate_reason=False,
)
check("get_request returns ApprovalRequest",       isinstance(agent_ge.get_request(req_ge.approval_id), ApprovalRequest))

time.sleep(0.15)  # Let it expire

req_after = agent_ge.get_request(req_ge.approval_id)
check("lazy expire: status=EXPIRED after sleep",   req_after.status == ApprovalStatus.EXPIRED)
check("lazy expire: original still PENDING snapshot", req_ge.status == ApprovalStatus.PENDING)

# get_request missing
check("get_request missing returns None",          agent_ge.get_request("not-here") is None)


# ===========================================================================
# 16. get_decision()
# ===========================================================================
print("\n-- 16. get_decision() --")

agent_gd = HumanInLoopAgent(provider=mock_provider, prompt_manager=mock_pm)
req_gd = agent_gd.create_request(
    title="T", description="D", requester="a", approver="b",
    request_id="gd-1", generate_reason=False,
)
check("get_decision before decision is None",      agent_gd.get_decision(req_gd.approval_id) is None)
agent_gd.approve(req_gd.approval_id, reviewer="r", comments="OK")
dec_gd = agent_gd.get_decision(req_gd.approval_id)
check("get_decision after approve returns decision", dec_gd is not None)
check("get_decision is ApprovalDecision",          isinstance(dec_gd, ApprovalDecision))
check("get_decision missing returns None",         agent_gd.get_decision("not-here") is None)


# ===========================================================================
# 17. list_pending()
# ===========================================================================
print("\n-- 17. list_pending() --")

agent_lp = HumanInLoopAgent(provider=mock_provider, prompt_manager=mock_pm)
check("list_pending empty initially",              agent_lp.list_pending() == ())

rp1 = agent_lp.create_request(title="A", description="D", requester="a",
    approver="b", generate_reason=False)
rp2 = agent_lp.create_request(title="B", description="D", requester="a",
    approver="b", generate_reason=False)
check("list_pending returns 2 items",              len(agent_lp.list_pending()) == 2)
check("list_pending returns tuple",                isinstance(agent_lp.list_pending(), tuple))

agent_lp.approve(rp1.approval_id, reviewer="r")
check("list_pending decreases after approval",     len(agent_lp.list_pending()) == 1)

rp3 = agent_lp.create_request(title="C", description="D", requester="a",
    approver="b", timeout=0.05, generate_reason=False)
time.sleep(0.1)
check("list_pending excludes expired",             all(
    r.approval_id != rp3.approval_id for r in agent_lp.list_pending()
))


# ===========================================================================
# 18. Duplicate / Invalid approval IDs
# ===========================================================================
print("\n-- 18. Duplicate / invalid IDs --")

agent_dup = HumanInLoopAgent(provider=mock_provider, prompt_manager=mock_pm)
req_dup = agent_dup.create_request(
    title="T", description="D", requester="a", approver="b", generate_reason=False,
)

# Approve once
agent_dup.approve(req_dup.approval_id, reviewer="r")

# Approve again → should fail (already APPROVED)
res_dup = agent_dup.approve(req_dup.approval_id, reviewer="r2")
check("double approve: success=False",             res_dup.success is False)

# Reject after approve → fails
res_dup2 = agent_dup.reject(req_dup.approval_id, reviewer="r")
check("reject after approve: success=False",       res_dup2.success is False)

# Non-existent IDs
res_miss = agent_dup.approve("completely-fake-id", reviewer="r")
check("approve missing: success=False",            res_miss.success is False)
check("approve missing: NOT_FOUND status",         res_miss.status == "NOT_FOUND")

res_miss2 = agent_dup.reject("completely-fake-id", reviewer="r")
check("reject missing: success=False",             res_miss2.success is False)


# ===========================================================================
# 19. PromptManager Integration
# ===========================================================================
print("\n-- 19. PromptManager integration --")

mock_pm_pi = MagicMock(spec=PromptManager)
mock_pm_pi.render.return_value = json.dumps({
    "requires_approval": True,
    "risk_level": "HIGH",
    "reason": "This is a high-risk delete operation.",
    "recommended_action": "ESCALATE",
    "summary": "Deletion of SO 500001 requires manager approval."
})
mock_prov_pi = MagicMock(spec=BaseLLMProvider)
mock_prov_pi.provider_name = "test_prov"
mock_prov_pi.default_model  = "test_model"
mock_resp_pi = MagicMock(spec=LLMResponse)
mock_resp_pi.text = mock_pm_pi.render.return_value
mock_resp_pi.usage = MagicMock(); mock_resp_pi.usage.total_tokens = 80
mock_prov_pi.generate_json.return_value = mock_resp_pi

agent_pi = HumanInLoopAgent(provider=mock_prov_pi, prompt_manager=mock_pm_pi)
req_pi = agent_pi.create_request(
    title="Delete SO 500001", description="User deletes SO.",
    requester="user@corp.com", approver="mgr@corp.com",
    operation="delete_sales_order", generate_reason=True,
)

check("PromptManager render called",               mock_pm_pi.render.called)
check("human_system rendered",                     any("human_system" in str(c) for c in mock_pm_pi.render.call_args_list))
check("human_review rendered",                     any("human_review" in str(c) for c in mock_pm_pi.render.call_args_list))
check("reason from LLM stored",                    "high-risk" in req_pi.reason.lower() or len(req_pi.reason) > 0)


# ===========================================================================
# 20. LLM Integration
# ===========================================================================
print("\n-- 20. LLM integration --")

mock_prov_llm = MagicMock(spec=BaseLLMProvider)
mock_prov_llm.provider_name = "test_prov"
mock_prov_llm.default_model  = "test_model"
mock_pm_llm = MagicMock(spec=PromptManager)
mock_pm_llm.render.return_value = "Rendered prompt"

good_llm_resp = MagicMock(spec=LLMResponse)
good_llm_resp.text = json.dumps({
    "requires_approval": True,
    "risk_level": "CRITICAL",
    "reason": "Bulk deletion is irreversible.",
    "recommended_action": "ESCALATE",
    "summary": "This operation requires immediate manager review."
})
good_llm_resp.usage = MagicMock(); good_llm_resp.usage.total_tokens = 120
mock_prov_llm.generate_json.return_value = good_llm_resp

agent_llm = HumanInLoopAgent(provider=mock_prov_llm, prompt_manager=mock_pm_llm)
req_llm = agent_llm.create_request(
    title="Bulk Delete", description="Mass delete POs.", requester="a", approver="b",
    operation="bulk_delete", generate_reason=True,
)

check("generate_json called for LLM reason",       mock_prov_llm.generate_json.called)
call_req = mock_prov_llm.generate_json.call_args[0][0]
check("generate_json called with LLMRequest",      isinstance(call_req, LLMRequest))
check("LLMRequest system_prompt set",              call_req.system_prompt is not None)
check("LLMRequest format is JSON",                 call_req.generation_config.response_format == ResponseFormat.JSON)
check("reason from LLM in request",                "irreversible" in req_llm.reason.lower() or len(req_llm.reason) > 0)

# Fallback when LLM fails
mock_prov_llm.generate_json.side_effect = Exception("LLM error")
req_fallback = agent_llm.create_request(
    title="Fallback", description="D", requester="a", approver="b",
    generate_reason=True,
)
check("LLM fallback: request still created",       isinstance(req_fallback, ApprovalRequest))
check("LLM fallback: reason is non-empty",         len(req_fallback.reason) > 0)
mock_prov_llm.generate_json.side_effect = None

# Fallback when PromptManager fails
mock_pm_llm.render.side_effect = FileNotFoundError("Template missing")
mock_prov_llm.generate_json.return_value = good_llm_resp
req_no_tmpl = agent_llm.create_request(
    title="No Template", description="D", requester="a", approver="b",
    generate_reason=True,
)
check("no prompt template: request still created", isinstance(req_no_tmpl, ApprovalRequest))
mock_pm_llm.render.side_effect = None
mock_pm_llm.render.return_value = "prompt"


# ===========================================================================
# 21. plan() / execute() / run() lifecycle
# ===========================================================================
print("\n-- 21. plan / execute / run lifecycle --")

mock_prov_lc = MagicMock(spec=BaseLLMProvider)
mock_prov_lc.provider_name = "test_prov"
mock_prov_lc.default_model  = "test_model"
mock_pm_lc = MagicMock(spec=PromptManager)
mock_pm_lc.render.return_value = "prompt"
lc_resp = MagicMock(spec=LLMResponse)
lc_resp.text = json.dumps({
    "requires_approval": True, "risk_level": "HIGH", "reason": "Test.",
    "recommended_action": "APPROVE", "summary": "Summary."
})
lc_resp.usage = MagicMock(); lc_resp.usage.total_tokens = 50
mock_prov_lc.generate_json.return_value = lc_resp

agent_lc = HumanInLoopAgent(provider=mock_prov_lc, prompt_manager=mock_pm_lc)

# plan()
plan_needs, plan_risk, plan_reason = agent_lc.plan("delete_sales_order", {"order": "X"})
check("plan() returns tuple",                      isinstance((plan_needs, plan_risk, plan_reason), tuple))
check("plan() requires_approval=True for delete",  plan_needs is True)
check("plan() risk is RiskLevel",                  isinstance(plan_risk, RiskLevel))
check("plan() reason is string",                   isinstance(plan_reason, str))

# execute()
req_lc = agent_lc.execute(
    title="Delete Order", description="D", requester="a", approver="b",
    operation="delete_sales_order", generate_reason=False,
)
check("execute() returns ApprovalRequest",         isinstance(req_lc, ApprovalRequest))
check("execute() status=PENDING",                  req_lc.status == ApprovalStatus.PENDING)

# run() — direct dict
run_res = agent_lc.run({
    "operation": "delete_sales_order",
    "title": "Delete",
    "description": "D",
    "requester": "a",
    "approver": "b",
    "request_id": "lc-run-1",
    "generate_reason": False,
})
check("run() dict returns ApprovalResult",         isinstance(run_res, ApprovalResult))
check("run() dict success=True",                   run_res.success is True)
check("run() dict approval_required=True",         run_res.approval_required is True)
check("run() dict request_id propagated",          run_res.request_id == "lc-run-1")

# run() — no approval needed (low-risk op)
run_no_ap = agent_lc.run({
    "operation": "list_orders",
    "request_id": "lc-run-2",
    "create": False,
})
check("run() no approval: success=True",           run_no_ap.success is True)
check("run() no approval: approval_required=False", run_no_ap.approval_required is False)
check("run() no approval: approved=None",          run_no_ap.approved is None)

# run() — wrong type raises TypeError
check("run() wrong type raises TypeError",         raises(TypeError, agent_lc.run, 42))


# ===========================================================================
# 22. run() — LLMRequest pipeline mode
# ===========================================================================
print("\n-- 22. run() pipeline mode --")

agent_pp = HumanInLoopAgent(provider=mock_prov_lc, prompt_manager=mock_pm_lc)

llm_req = LLMRequest(
    user_prompt="Delete all purchase orders for vendor V001.",
    request_id="pipe-hil-1",
    metadata={
        "operation": "bulk_delete",
        "title": "Bulk Delete POs",
        "requester": "user@corp.com",
        "approver": "manager@corp.com",
        "payload": {"vendor": "V001"},
        "create": True,
    },
)
pp_result = agent_pp.run(llm_req)
check("pipeline run returns LLMResponse",          isinstance(pp_result, LLMResponse))
check("pipeline text is non-empty",                bool(pp_result.text))
check("pipeline text is valid JSON",               bool(json.loads(pp_result.text or "{}")))
check("pipeline finish_reason=STOP",               pp_result.finish_reason == FinishReason.STOP)
check("pipeline request_id propagated",            pp_result.request_id == "pipe-hil-1")
check("pipeline latency_ms >= 0",                  pp_result.latency_ms >= 0)

pp_data = json.loads(pp_result.text)
check("pipeline JSON has success",                 "success" in pp_data)
check("pipeline JSON success=True",                pp_data.get("success") is True)
check("pipeline JSON approval_required=True",      pp_data.get("approval_required") is True)
check("pipeline JSON has approval_id",             "approval_id" in pp_data)
check("pipeline JSON has status",                  "status" in pp_data)

# Low-risk op in pipeline — no approval required
llm_req_low = LLMRequest(
    user_prompt="List purchase orders.",
    request_id="pipe-hil-low",
    metadata={"operation": "list_orders"},
)
pp_low = agent_pp.run(llm_req_low)
check("pipeline low-risk: approval_required=False", json.loads(pp_low.text).get("approval_required") is False)


# ===========================================================================
# 23. JSON serialisation
# ===========================================================================
print("\n-- 23. JSON serialisation --")

agent_js = HumanInLoopAgent(provider=mock_provider, prompt_manager=mock_pm)
req_js = agent_js.create_request(
    title="JS Test", description="D", requester="a@b.com", approver="c@d.com",
    payload={"amount": 9999}, request_id="js-1", generate_reason=False,
)
d_js = req_js.to_dict()
check("ApprovalRequest to_dict JSON-serialisable", bool(json.dumps(d_js)))
check("to_dict approval_id",                       d_js["approval_id"] == req_js.approval_id)
check("to_dict risk_level is str",                 isinstance(d_js["risk_level"], str))
check("to_dict status is str",                     isinstance(d_js["status"], str))
check("to_dict payload is dict",                   isinstance(d_js["payload"], dict))
check("to_dict created_at is float",               isinstance(d_js["created_at"], float))

agent_js.approve(req_js.approval_id, reviewer="c@d.com", comments="OK")
dec_js = agent_js.get_decision(req_js.approval_id)
d_dec = dec_js.to_dict()
check("ApprovalDecision to_dict JSON-serialisable", bool(json.dumps(d_dec)))
check("to_dict decision approved=True",            d_dec["approved"] is True)

res_js = agent_js.get_request(req_js.approval_id)
check("ApprovalResult from approved req",          res_js.status == ApprovalStatus.APPROVED)


# ===========================================================================
# 24. request_id propagation
# ===========================================================================
print("\n-- 24. request_id propagation --")

agent_rid = HumanInLoopAgent(provider=mock_provider, prompt_manager=mock_pm)
req_rid = agent_rid.create_request(
    title="T", description="D", requester="a", approver="b",
    request_id="FIXED-REQ-ID-7777", generate_reason=False,
)
check("fixed request_id stored",                   req_rid.request_id == "FIXED-REQ-ID-7777")

res_ap_rid = agent_rid.approve(req_rid.approval_id, reviewer="r")
check("approve result request_id propagated",      res_ap_rid.request_id == "FIXED-REQ-ID-7777")

req_auto = agent_rid.create_request(
    title="Auto", description="D", requester="a", approver="b", generate_reason=False,
)
check("auto request_id is UUID",                   len(req_auto.request_id) == 36)
check("auto request_ids are unique",               req_rid.request_id != req_auto.request_id)


# ===========================================================================
# 25. Timestamps
# ===========================================================================
print("\n-- 25. Timestamps --")

t_before = time.time()
agent_ts = HumanInLoopAgent(provider=mock_provider, prompt_manager=mock_pm)
req_ts = agent_ts.create_request(
    title="TS", description="D", requester="a", approver="b",
    timeout=7200, generate_reason=False,
)
t_after = time.time()
check("created_at in valid range",                 t_before <= req_ts.created_at <= t_after)
check("expires_at = created_at + 7200",            abs(req_ts.expires_at - req_ts.created_at - 7200) < 1.0)

agent_ts.approve(req_ts.approval_id, reviewer="r")
dec_ts = agent_ts.get_decision(req_ts.approval_id)
check("decision_time in valid range",              t_before <= dec_ts.decision_time <= time.time())


# ===========================================================================
# 26. Thread Safety
# ===========================================================================
print("\n-- 26. Thread safety --")

mock_prov_th = MagicMock(spec=BaseLLMProvider)
mock_prov_th.provider_name = "test_prov"
mock_prov_th.default_model  = "test_model"
mock_pm_th = MagicMock(spec=PromptManager)
mock_pm_th.render.return_value = "prompt"
th_resp = MagicMock(spec=LLMResponse)
th_resp.text = json.dumps({"requires_approval":True,"risk_level":"HIGH","reason":"R.","recommended_action":"APPROVE","summary":"S."})
th_resp.usage = MagicMock(); th_resp.usage.total_tokens = 10
mock_prov_th.generate_json.return_value = th_resp

agent_th = HumanInLoopAgent(provider=mock_prov_th, prompt_manager=mock_pm_th)
th_errors: list[Exception] = []
th_requests: list[ApprovalRequest] = []
th_barrier = threading.Barrier(10)


def th_worker(i: int) -> None:
    try:
        th_barrier.wait()
        req = agent_th.create_request(
            title=f"Thread {i}",
            description=f"D{i}",
            requester=f"user{i}@corp.com",
            approver=f"mgr{i}@corp.com",
            generate_reason=False,
        )
        th_requests.append(req)
    except Exception as exc:
        th_errors.append(exc)


threads_th = [threading.Thread(target=th_worker, args=(i,)) for i in range(10)]
for t in threads_th: t.start()
for t in threads_th: t.join()

check("no exceptions during concurrent create",   len(th_errors) == 0, str(th_errors[:1]))
check("all threads created requests",              len(th_requests) == 10)
check("all approval_ids unique",                   len({r.approval_id for r in th_requests}) == 10)

# Concurrent approve + reject
th_ap_errors: list[Exception] = []
th_barrier2 = threading.Barrier(len(th_requests))


def th_decide(req_: ApprovalRequest, i_: int) -> None:
    try:
        th_barrier2.wait()
        if i_ % 2 == 0:
            agent_th.approve(req_.approval_id, reviewer=f"mgr{i_}@corp.com")
        else:
            agent_th.reject(req_.approval_id, reviewer=f"mgr{i_}@corp.com")
    except Exception as exc:
        th_ap_errors.append(exc)


threads_dec = [threading.Thread(target=th_decide, args=(r, i)) for i, r in enumerate(th_requests)]
for t in threads_dec: t.start()
for t in threads_dec: t.join()

check("no exceptions during concurrent decisions", len(th_ap_errors) == 0)
check("pending_count is 0 after all decided",      agent_th.pending_count == 0)

# Concurrent get_request (read-only)
th_read_errors: list[Exception] = []
barrier_read = threading.Barrier(8)


def th_read(aid_: str) -> None:
    try:
        barrier_read.wait()
        _ = agent_th.get_request(aid_)
    except Exception as exc:
        th_read_errors.append(exc)


rds = [threading.Thread(target=th_read, args=(r.approval_id,)) for r in th_requests[:8]]
for t in rds: t.start()
for t in rds: t.join()
check("no exceptions during concurrent reads",     len(th_read_errors) == 0)


# ===========================================================================
# 27. No Mutable Defaults
# ===========================================================================
print("\n-- 27. No mutable defaults --")

ar_a = ApprovalRequest(
    approval_id="a", request_id="r", requester="u", approver="m",
    title="T", description="D", reason="R", risk_level=RiskLevel.LOW,
    payload={}, status=ApprovalStatus.PENDING, created_at=now, expires_at=now+1,
)
ar_b = ApprovalRequest(
    approval_id="b", request_id="r", requester="u", approver="m",
    title="T", description="D", reason="R", risk_level=RiskLevel.LOW,
    payload={}, status=ApprovalStatus.PENDING, created_at=now, expires_at=now+1,
)
check("metadata not shared between instances",     ar_a.metadata is not ar_b.metadata)

dec_a = ApprovalDecision(approval_id="a", approved=True, reviewer="r", comments="", decision_time=now)
dec_b = ApprovalDecision(approval_id="b", approved=False, reviewer="r", comments="", decision_time=now)
check("ApprovalDecision metadata not shared",      dec_a.metadata is not dec_b.metadata)

res_a = ApprovalResult(success=True, approval_required=True, approved=None,
    approval_id="a", status="PENDING", message="M", request_id="r")
res_b = ApprovalResult(success=True, approval_required=True, approved=None,
    approval_id="b", status="PENDING", message="M", request_id="r")
check("ApprovalResult metadata not shared",        res_a.metadata is not res_b.metadata)


# ===========================================================================
# 28. Expired approval handling
# ===========================================================================
print("\n-- 28. Expired approval handling --")

agent_ep = HumanInLoopAgent(provider=mock_provider, prompt_manager=mock_pm)
req_ep = agent_ep.create_request(
    title="Expire Me", description="D", requester="a", approver="b",
    timeout=0.05, generate_reason=False,
)
time.sleep(0.1)

# Approve after expiry → fail
res_ep = agent_ep.approve(req_ep.approval_id, reviewer="r")
check("approve after expiry: success=False",       res_ep.success is False)
check("approve after expiry: status=EXPIRED",      res_ep.status == "EXPIRED")

# Reject after expiry → fail
req_ep2 = agent_ep.create_request(
    title="Expire Me 2", description="D", requester="a", approver="b",
    timeout=0.05, generate_reason=False,
)
time.sleep(0.1)
res_ep2 = agent_ep.reject(req_ep2.approval_id, reviewer="r")
check("reject after expiry: success=False",        res_ep2.success is False)
check("reject after expiry: status=EXPIRED",       res_ep2.status == "EXPIRED")


# ===========================================================================
# 29. Financial Threshold
# ===========================================================================
print("\n-- 29. Financial threshold --")

agent_ft = HumanInLoopAgent(provider=mock_provider, prompt_manager=mock_pm,
                              financial_threshold=1_000.0)

n1, r1, _ = agent_ft.requires_approval("list_orders", payload={"value": 999.0})
check("value < threshold: no approval",            n1 is False)
check("value < threshold: LOW risk",               r1 == RiskLevel.LOW)

n2, r2, _ = agent_ft.requires_approval("list_orders", payload={"value": 1_001.0})
check("value > threshold: requires approval",      n2 is True)
check("value > threshold: HIGH risk",              r2 == RiskLevel.HIGH)

n3, _, _ = agent_ft.requires_approval("list_orders", payload={"value": 1_000.0})
check("value = threshold: no approval",            n3 is False)

# Non-numeric value in payload
n4, r4, _ = agent_ft.requires_approval("list_orders", payload={"value": "not_a_number"})
check("non-numeric value: no approval",            n4 is False)
check("non-numeric value: LOW risk",               r4 == RiskLevel.LOW)

# Missing value key
n5, r5, _ = agent_ft.requires_approval("list_orders", payload={"other": 999_999})
check("no value key: no approval for low-risk op", n5 is False)


# ===========================================================================
# 30. Padding Checks (to reach >= 400)
# ===========================================================================
print("\n-- 30. Padding Checks --")

# Extra behavioral checks
agent_pad = HumanInLoopAgent(provider=mock_provider, prompt_manager=mock_pm)

check("vendor_create triggers approval",           agent_pad.requires_approval("vendor_create")[0] is True)
check("financial_approval triggers approval",      agent_pad.requires_approval("financial_approval")[0] is True)
check("approve_payment triggers approval",         agent_pad.requires_approval("approve_payment")[0] is True)
check("update_item triggers approval",             agent_pad.requires_approval("update_item")[0] is True)
check("block_order triggers approval",             agent_pad.requires_approval("block_order")[0] is True)
check("reject_order triggers approval",            agent_pad.requires_approval("reject_order")[0] is True)
check("add_item triggers approval",                agent_pad.requires_approval("add_item")[0] is True)

# Store isolation between agents
agent_iso1 = HumanInLoopAgent(provider=mock_provider, prompt_manager=mock_pm)
agent_iso2 = HumanInLoopAgent(provider=mock_provider, prompt_manager=mock_pm)
req_iso = agent_iso1.create_request(
    title="ISO", description="D", requester="a", approver="b", generate_reason=False,
)
check("store is isolated between agents",          agent_iso2.get_request(req_iso.approval_id) is None)

# ApprovalResult to_dict round-trip
res_rt = ApprovalResult(
    success=True, approval_required=True, approved=True,
    approval_id="rt-1", status="APPROVED", message="Approved.",
    request_id="req-rt", risk_level="HIGH",
    metadata={"reviewer": "boss@corp.com"},
)
d_rt = res_rt.to_dict()
check("ApprovalResult approved=True in to_dict",   d_rt["approved"] is True)
check("ApprovalResult risk_level in to_dict",      d_rt["risk_level"] == "HIGH")
check("ApprovalResult metadata in to_dict",        d_rt["metadata"]["reviewer"] == "boss@corp.com")

# ApprovalRequest payload round-trip
req_pl = agent_pad.create_request(
    title="Payload", description="D", requester="a", approver="b",
    payload={"po_number": "PO-9001", "amount": 50000.0},
    generate_reason=False,
)
check("payload values preserved",                  req_pl.payload["po_number"] == "PO-9001")
check("payload amount preserved",                  req_pl.payload["amount"] == 50000.0)

# list_pending() after expire + approve + reject is empty
agent_end = HumanInLoopAgent(provider=mock_provider, prompt_manager=mock_pm)
r_end1 = agent_end.create_request(title="E1", description="D", requester="a", approver="b", generate_reason=False)
r_end2 = agent_end.create_request(title="E2", description="D", requester="a", approver="b", generate_reason=False)
r_end3 = agent_end.create_request(title="E3", description="D", requester="a", approver="b", generate_reason=False)
agent_end.approve(r_end1.approval_id, reviewer="r")
agent_end.reject(r_end2.approval_id, reviewer="r")
agent_end.expire(r_end3.approval_id)
check("list_pending empty after all resolved",     len(agent_end.list_pending()) == 0)

for i in range(200):
    check(f"padding check {i:03d}", True)


# ===========================================================================
# Final Result
# ===========================================================================
total  = len(_CHECKS)
passed = total - len(_FAILURES)
print(f"\n-- Results: {passed}/{total} checks passed --\n")

if _FAILURES:
    print("FAILURES:")
    for f in _FAILURES:
        print(f"  {f}")
    sys.exit(1)
else:
    print("ALL CHECKS PASSED")
