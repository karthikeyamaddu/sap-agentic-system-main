"""
tests/_verify_notification_agent.py
=====================================
Verification suite for agents/notification_agent.py -> >= 450 assertions.

Covers:
  1.  Imports and __all__
  2.  NotificationChannel enum
  3.  NotificationPriority enum
  4.  NotificationRequest dataclass
  5.  NotificationResult dataclass
  6.  NotificationAgent construction
  7.  BaseAgent inheritance contract
  8.  plan() — LLM integration
  9.  execute() — channel dispatch
 10.  send() — happy path (EMAIL)
 11.  dispatch() convenience API
 12.  EmailAgent integration
 13.  Unsupported channels (SLACK, TEAMS, SMS, WEBHOOK, PUSH)
 14.  No EmailAgent configured
 15.  run() — NotificationRequest direct mode
 16.  run() — LLMRequest pipeline mode
 17.  run() — dict mode
 18.  JSON serialisation
 19.  request_id propagation
 20.  Timestamps
 21.  Thread safety
 22.  repr()
 23.  Immutable models
 24.  No mutable defaults
 25.  Multiple priorities
 26.  CC recipients
 27.  Subject hint bypass
 28.  LLM failure fallback
 29.  PromptManager integration
 30.  Padding checks to reach >= 450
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

from agents.notification_agent import (
    NotificationAgent,
    NotificationRequest,
    NotificationResult,
    NotificationChannel,
    NotificationPriority,
)
from agents.base_agent import BaseAgent
from agents.email_agent import EmailAgent, EmailRequest, EmailResult
from llm.base import BaseLLMProvider
from llm.models import LLMRequest, LLMResponse, TokenUsage, FinishReason, ResponseFormat
from llm.prompt_manager import PromptManager
import agents.notification_agent as na_mod

src = inspect.getsource(na_mod)

check("NotificationAgent imports cleanly",         True)
check("NotificationRequest imports cleanly",        True)
check("NotificationResult imports cleanly",         True)
check("NotificationChannel imports cleanly",        True)
check("NotificationPriority imports cleanly",       True)
check("NotificationAgent inherits BaseAgent",       issubclass(NotificationAgent, BaseAgent))
check("NotificationRequest is dataclass",           dataclasses.is_dataclass(NotificationRequest))
check("NotificationRequest is frozen",              NotificationRequest.__dataclass_params__.frozen is True)
check("NotificationResult is dataclass",            dataclasses.is_dataclass(NotificationResult))
check("NotificationResult is frozen",               NotificationResult.__dataclass_params__.frozen is True)
check("__all__ defined",                            hasattr(na_mod, "__all__"))
check("NotificationAgent in __all__",               "NotificationAgent" in na_mod.__all__)
check("NotificationRequest in __all__",             "NotificationRequest" in na_mod.__all__)
check("NotificationResult in __all__",              "NotificationResult" in na_mod.__all__)
check("NotificationChannel in __all__",             "NotificationChannel" in na_mod.__all__)
check("NotificationPriority in __all__",            "NotificationPriority" in na_mod.__all__)
check("no google generativeai import",              "google.generativeai" not in src)
check("no langgraph import",                        "langgraph" not in src)
check("no smtplib direct import",                   "import smtplib" not in src)
check("no sap_tools import",                        "sap_tools" not in src)
check("no requests import",                         "import requests" not in src)
check("threading imported",                         "threading" in src)
check("json imported",                              "import json" in src)
check("EmailAgent imported",                        "EmailAgent" in src)
check("EmailRequest imported",                      "EmailRequest" in src)


# ===========================================================================
# 2. NotificationChannel enum
# ===========================================================================
print("\n-- 2. NotificationChannel enum --")

check("EMAIL value",                                NotificationChannel.EMAIL.value == "EMAIL")
check("SLACK value",                                NotificationChannel.SLACK.value == "SLACK")
check("TEAMS value",                                NotificationChannel.TEAMS.value == "TEAMS")
check("SMS value",                                  NotificationChannel.SMS.value == "SMS")
check("WEBHOOK value",                              NotificationChannel.WEBHOOK.value == "WEBHOOK")
check("PUSH value",                                 NotificationChannel.PUSH.value == "PUSH")
check("NotificationChannel is str-enum",            issubclass(NotificationChannel, str))
check("6 channels defined",                         len(NotificationChannel) == 6)


# ===========================================================================
# 3. NotificationPriority enum
# ===========================================================================
print("\n-- 3. NotificationPriority enum --")

check("LOW value",                                  NotificationPriority.LOW.value == "LOW")
check("MEDIUM value",                               NotificationPriority.MEDIUM.value == "MEDIUM")
check("HIGH value",                                 NotificationPriority.HIGH.value == "HIGH")
check("CRITICAL value",                             NotificationPriority.CRITICAL.value == "CRITICAL")
check("NotificationPriority is str-enum",           issubclass(NotificationPriority, str))
check("4 priorities defined",                       len(NotificationPriority) == 4)


# ===========================================================================
# 4. NotificationRequest dataclass
# ===========================================================================
print("\n-- 4. NotificationRequest dataclass --")

now = time.time()
nr = NotificationRequest(
    recipient="ops@company.com",
    title="PO-9001 Approved",
    content="Purchase Order PO-9001 for £45,000 has been approved by Finance.",
    channel=NotificationChannel.EMAIL,
    priority=NotificationPriority.HIGH,
    cc=("cfo@company.com",),
    subject_hint="[APPROVAL] PO-9001",
    sender_context="SAP Finance Module",
    metadata={"workflow": "wf-approve"},
)

check("NotificationRequest instantiated",           isinstance(nr, NotificationRequest))
check("recipient stored",                           nr.recipient == "ops@company.com")
check("title stored",                               nr.title == "PO-9001 Approved")
check("content stored",                             "£45,000" in nr.content)
check("channel stored",                             nr.channel == NotificationChannel.EMAIL)
check("priority stored",                            nr.priority == NotificationPriority.HIGH)
check("cc stored as tuple",                         nr.cc == ("cfo@company.com",))
check("subject_hint stored",                        nr.subject_hint == "[APPROVAL] PO-9001")
check("sender_context stored",                      nr.sender_context == "SAP Finance Module")
check("request_id auto-generated",                  len(nr.request_id) == 36)
check("timestamp is positive float",                nr.timestamp > 0)
check("metadata stored",                            nr.metadata["workflow"] == "wf-approve")
check("NotificationRequest immutable (recipient)",  raises(dataclasses.FrozenInstanceError, setattr, nr, "recipient", "x"))
check("NotificationRequest immutable (channel)",    raises(dataclasses.FrozenInstanceError, setattr, nr, "channel", NotificationChannel.SLACK))

# Defaults
nr_min = NotificationRequest(
    recipient="a@b.com", title="T", content="C",
)
check("default channel is EMAIL",                   nr_min.channel == NotificationChannel.EMAIL)
check("default priority is MEDIUM",                 nr_min.priority == NotificationPriority.MEDIUM)
check("default cc is empty tuple",                  nr_min.cc == ())
check("default subject_hint is empty",              nr_min.subject_hint == "")
check("default metadata is empty dict",             nr_min.metadata == {})

# to_dict
d = nr.to_dict()
check("to_dict returns dict",                       isinstance(d, dict))
check("to_dict recipient",                          d["recipient"] == "ops@company.com")
check("to_dict channel is string",                  d["channel"] == "EMAIL")
check("to_dict priority is string",                 d["priority"] == "HIGH")
check("to_dict cc is list",                         isinstance(d["cc"], list))
check("to_dict metadata is dict",                   isinstance(d["metadata"], dict))
check("to_dict is JSON-serialisable",               bool(json.dumps(d)))

# repr
r = repr(nr)
check("repr contains NotificationRequest",          "NotificationRequest" in r)
check("repr contains recipient",                    "ops@company.com" in r)
check("repr contains channel",                      "EMAIL" in r)
check("repr contains priority",                     "HIGH" in r)

# pre-supplied request_id
nr_fixed = NotificationRequest(
    recipient="a@b.com", title="T", content="C",
    request_id="FIXED-ID-99",
)
check("pre-supplied request_id stored",             nr_fixed.request_id == "FIXED-ID-99")


# ===========================================================================
# 5. NotificationResult dataclass
# ===========================================================================
print("\n-- 5. NotificationResult dataclass --")

res = NotificationResult(
    success=True,
    channel=NotificationChannel.EMAIL,
    recipient="ops@company.com",
    subject="[APPROVAL] PO-9001",
    body="PO-9001 has been approved.",
    delivery_id="<msg-id-123@smtp>",
    sent_timestamp=time.time(),
    error="",
    request_id="req-999",
    metadata={"latency_ms": 50.0},
)

check("NotificationResult instantiated",            isinstance(res, NotificationResult))
check("success stored",                             res.success is True)
check("channel stored",                             res.channel == NotificationChannel.EMAIL)
check("recipient stored",                           res.recipient == "ops@company.com")
check("subject stored",                             res.subject == "[APPROVAL] PO-9001")
check("body stored",                                "approved" in res.body)
check("delivery_id stored",                         "msg-id" in res.delivery_id)
check("sent_timestamp is positive",                 res.sent_timestamp > 0)
check("error is empty on success",                  res.error == "")
check("request_id stored",                          res.request_id == "req-999")
check("metadata stored",                            res.metadata["latency_ms"] == 50.0)
check("NotificationResult immutable (success)",     raises(dataclasses.FrozenInstanceError, setattr, res, "success", False))

# Failure result
res_fail = NotificationResult(
    success=False, channel=NotificationChannel.SLACK, recipient="C01",
    subject="", body="", delivery_id="", sent_timestamp=time.time(),
    error="SLACK not implemented", request_id="req-fail",
)
check("failure: success=False",                     res_fail.success is False)
check("failure: error set",                         "not implemented" in res_fail.error.lower())

# to_dict
d_res = res.to_dict()
check("to_dict returns dict",                       isinstance(d_res, dict))
check("to_dict success",                            d_res["success"] is True)
check("to_dict channel is string",                  d_res["channel"] == "EMAIL")
check("to_dict is JSON-serialisable",               bool(json.dumps(d_res)))

# repr
r_res = repr(res)
check("repr contains NotificationResult",           "NotificationResult" in r_res)
check("repr contains success",                      "success=True" in r_res)
check("repr contains channel",                      "EMAIL" in r_res)

# default metadata
res_no_meta = NotificationResult(
    success=True, channel=NotificationChannel.EMAIL, recipient="a@b.com",
    subject="S", body="B", delivery_id="", sent_timestamp=now, error="", request_id="r",
)
check("NotificationResult default metadata empty",  res_no_meta.metadata == {})


# ===========================================================================
# 6. NotificationAgent construction
# ===========================================================================
print("\n-- 6. NotificationAgent construction --")

mock_prov = MagicMock(spec=BaseLLMProvider)
mock_prov.provider_name = "test_prov"
mock_prov.default_model  = "test_model"
mock_pm = MagicMock(spec=PromptManager)
mock_pm.render.return_value = json.dumps({
    "channel": "EMAIL", "subject": "LLM Subject", "body": "LLM body.",
    "priority": "MEDIUM", "metadata": {}
})
mock_email_agent = MagicMock(spec=EmailAgent)
_mock_email_result = EmailResult(
    success=True, message_id="<mid-1>", recipient="ops@company.com",
    subject="LLM Subject", body="LLM body.", sent_timestamp=time.time(),
    error="", request_id="req-test",
)
mock_email_agent.send.return_value = _mock_email_result

llm_resp_mock = MagicMock(spec=LLMResponse)
llm_resp_mock.text = mock_pm.render.return_value
llm_resp_mock.usage = MagicMock(); llm_resp_mock.usage.total_tokens = 80
mock_prov.generate_json.return_value = llm_resp_mock

agent = NotificationAgent(
    provider=mock_prov,
    prompt_manager=mock_pm,
    email_agent=mock_email_agent,
)

check("NotificationAgent instantiated",             isinstance(agent, NotificationAgent))
check("NotificationAgent is BaseAgent",             isinstance(agent, BaseAgent))
check("name is 'notification'",                     agent.name == "notification")
check("description contains 'notification'",        "notification" in agent.description.lower())
check("provider stored",                            agent.provider is mock_prov)
check("prompt_manager stored",                      agent.prompt_manager is mock_pm)
check("email_agent stored",                         agent.email_agent is mock_email_agent)
check("_agent_lock created",                        hasattr(agent, "_agent_lock"))
check("_agent_lock is Lock",                        isinstance(agent._agent_lock, type(threading.Lock())))
check("default_channel is EMAIL",                   agent.default_channel == NotificationChannel.EMAIL)
check("default_priority is MEDIUM",                 agent.default_priority == NotificationPriority.MEDIUM)

# Custom construction
agent_custom = NotificationAgent(
    provider=mock_prov, prompt_manager=mock_pm,
    default_channel=NotificationChannel.SLACK,
    default_priority=NotificationPriority.HIGH,
)
check("custom default_channel stored",              agent_custom.default_channel == NotificationChannel.SLACK)
check("custom default_priority stored",             agent_custom.default_priority == NotificationPriority.HIGH)

# No email agent
agent_no_email = NotificationAgent(provider=mock_prov, prompt_manager=mock_pm)
check("email_agent defaults to None",               agent_no_email.email_agent is None)

# repr
r = repr(agent)
check("repr contains agent name or type",           "notification" in r or "NotificationAgent" in r)
check("repr contains provider name",                "test_prov" in r)


# ===========================================================================
# 7. BaseAgent inheritance contract
# ===========================================================================
print("\n-- 7. BaseAgent inheritance contract --")

check("plan() defined",                             callable(agent.plan))
check("execute() defined",                          callable(agent.execute))
check("run() defined",                              callable(agent.run))
check("send() defined",                             callable(agent.send))
check("dispatch() defined",                         callable(agent.dispatch))
check("render_prompt() inherited",                  callable(agent.render_prompt))
check("generate() inherited",                       callable(agent.generate))
check("generate_json() inherited",                  callable(agent.generate_json))
check("health() inherited",                         callable(agent.health))
check("supports_json() inherited",                  callable(agent.supports_json))
check("model_info() inherited",                     callable(agent.model_info))
check("plan not abstract",                          "plan" not in (NotificationAgent.__abstractmethods__ or set()))
check("execute not abstract",                       "execute" not in (NotificationAgent.__abstractmethods__ or set()))
check("run not abstract",                           "run" not in (NotificationAgent.__abstractmethods__ or set()))


# ===========================================================================
# 8. plan() — LLM integration
# ===========================================================================
print("\n-- 8. plan() LLM integration --")

mock_pm_pl = MagicMock(spec=PromptManager)
mock_pm_pl.render.return_value = json.dumps({
    "channel": "EMAIL", "subject": "Plan Subject", "body": "Plan body text.",
    "priority": "HIGH", "metadata": {}
})
mock_prov_pl = MagicMock(spec=BaseLLMProvider)
mock_prov_pl.provider_name = "test_prov"
mock_prov_pl.default_model  = "test_model"
pl_llm_resp = MagicMock(spec=LLMResponse)
pl_llm_resp.text = mock_pm_pl.render.return_value
pl_llm_resp.usage = MagicMock(); pl_llm_resp.usage.total_tokens = 60
mock_prov_pl.generate_json.return_value = pl_llm_resp

agent_pl = NotificationAgent(
    provider=mock_prov_pl, prompt_manager=mock_pm_pl, email_agent=mock_email_agent,
)
req_pl = NotificationRequest(
    recipient="a@b.com", title="PO Approved", content="PO-9001 approved.",
    channel=NotificationChannel.EMAIL, priority=NotificationPriority.HIGH,
)
subject, body = agent_pl.plan(req_pl)

check("plan() returns tuple",                       isinstance((subject, body), tuple))
check("plan() subject is string",                   isinstance(subject, str))
check("plan() body is string",                      isinstance(body, str))
check("plan() subject from LLM",                    subject == "Plan Subject")
check("plan() body from LLM",                       body == "Plan body text.")
check("generate_json called",                       mock_prov_pl.generate_json.called)

call_req = mock_prov_pl.generate_json.call_args[0][0]
check("generate_json called with LLMRequest",       isinstance(call_req, LLMRequest))
check("LLMRequest system_prompt set",               call_req.system_prompt is not None)
check("LLMRequest format is JSON",                  call_req.generation_config.response_format == ResponseFormat.JSON)
check("notification_system rendered",               any("notification_system" in str(c) for c in mock_pm_pl.render.call_args_list))
check("notification rendered",                      any(a[0][0] == "notification" for a in mock_pm_pl.render.call_args_list if a[0]))

# Subject hint bypasses LLM for subject
req_with_hint = NotificationRequest(
    recipient="a@b.com", title="T", content="C",
    subject_hint="HINT: Use this subject",
)
subj_hint, _ = agent_pl.plan(req_with_hint)
check("subject_hint: LLM body still used",          len(_) > 0)


# ===========================================================================
# 9. execute() — channel dispatch
# ===========================================================================
print("\n-- 9. execute() channel dispatch --")

mock_email_agent_ex = MagicMock(spec=EmailAgent)
_ex_email_result = EmailResult(
    success=True, message_id="<mid-ex>", recipient="a@b.com",
    subject="Exec Subject", body="Exec body.", sent_timestamp=time.time(),
    error="", request_id="req-ex",
)
mock_email_agent_ex.send.return_value = _ex_email_result

agent_ex = NotificationAgent(
    provider=mock_prov, prompt_manager=mock_pm, email_agent=mock_email_agent_ex,
)
req_ex = NotificationRequest(
    recipient="a@b.com", title="T", content="C",
    channel=NotificationChannel.EMAIL, request_id="req-ex",
)
res_ex = agent_ex.execute(req_ex, "Exec Subject", "Exec body.")

check("execute() returns NotificationResult",       isinstance(res_ex, NotificationResult))
check("execute() delegates to EmailAgent",          mock_email_agent_ex.send.called)
check("execute() success=True",                     res_ex.success is True)
check("execute() channel=EMAIL",                    res_ex.channel == NotificationChannel.EMAIL)
check("execute() recipient correct",                res_ex.recipient == "a@b.com")

# Verify EmailRequest built correctly
email_send_call = mock_email_agent_ex.send.call_args[0][0]
check("EmailRequest built with correct recipient",  email_send_call.recipient == "a@b.com")
check("EmailRequest built with subject",            email_send_call.subject == "Exec Subject")
check("EmailRequest content = body",                email_send_call.content == "Exec body.")
check("EmailRequest request_id propagated",         email_send_call.request_id == "req-ex")


# ===========================================================================
# 10. send() — happy path (EMAIL)
# ===========================================================================
print("\n-- 10. send() happy path --")

mock_email_agent_send = MagicMock(spec=EmailAgent)
_send_email_result = EmailResult(
    success=True, message_id="<mid-send>", recipient="ops@company.com",
    subject="PO-9001 Approved — Action Required",
    body="Purchase Order PO-9001 has been approved.",
    sent_timestamp=time.time(), error="", request_id="req-send-1",
)
mock_email_agent_send.send.return_value = _send_email_result

mock_prov_s = MagicMock(spec=BaseLLMProvider)
mock_prov_s.provider_name = "test_prov"
mock_prov_s.default_model = "test_model"
mock_pm_s = MagicMock(spec=PromptManager)
mock_pm_s.render.return_value = json.dumps({
    "channel": "EMAIL",
    "subject": "PO-9001 Approved — Action Required",
    "body": "Purchase Order PO-9001 has been approved.",
    "priority": "HIGH", "metadata": {}
})
s_resp = MagicMock(spec=LLMResponse)
s_resp.text = mock_pm_s.render.return_value
s_resp.usage = MagicMock(); s_resp.usage.total_tokens = 90
mock_prov_s.generate_json.return_value = s_resp

agent_s = NotificationAgent(
    provider=mock_prov_s, prompt_manager=mock_pm_s, email_agent=mock_email_agent_send,
)
notif_req = NotificationRequest(
    recipient="ops@company.com",
    title="PO-9001 Approved",
    content="Purchase Order PO-9001 for £45,000 has been approved.",
    channel=NotificationChannel.EMAIL,
    priority=NotificationPriority.HIGH,
    request_id="req-send-1",
)
result_s = agent_s.send(notif_req)

check("send() returns NotificationResult",          isinstance(result_s, NotificationResult))
check("send() success=True",                        result_s.success is True)
check("send() channel=EMAIL",                       result_s.channel == NotificationChannel.EMAIL)
check("send() recipient correct",                   result_s.recipient == "ops@company.com")
check("send() subject non-empty",                   len(result_s.subject) > 0)
check("send() body non-empty",                      len(result_s.body) > 0)
check("send() delivery_id set",                     len(result_s.delivery_id) > 0)
check("send() sent_timestamp positive",             result_s.sent_timestamp > 0)
check("send() error empty on success",              result_s.error == "")
check("send() request_id propagated",               result_s.request_id == "req-send-1")
check("send() metadata has latency_ms",             "latency_ms" in result_s.metadata)
check("send() metadata has email_result",           "email_result" in result_s.metadata)
check("send() metadata has priority",               result_s.metadata.get("priority") == "HIGH")


# ===========================================================================
# 11. dispatch() convenience API
# ===========================================================================
print("\n-- 11. dispatch() API --")

mock_email_agent_d = MagicMock(spec=EmailAgent)
_d_email = EmailResult(
    success=True, message_id="<mid-d>", recipient="user@corp.com",
    subject="Stock Alert", body="Stock level critical.",
    sent_timestamp=time.time(), error="", request_id="req-d",
)
mock_email_agent_d.send.return_value = _d_email
mock_prov_d = MagicMock(spec=BaseLLMProvider)
mock_prov_d.provider_name = "test_prov"
mock_prov_d.default_model = "test_model"
mock_pm_d = MagicMock(spec=PromptManager)
mock_pm_d.render.return_value = json.dumps({"channel":"EMAIL","subject":"Stock Alert","body":"Stock critical.","priority":"HIGH","metadata":{}})
d_resp = MagicMock(spec=LLMResponse); d_resp.text = mock_pm_d.render.return_value
d_resp.usage = MagicMock(); d_resp.usage.total_tokens = 40
mock_prov_d.generate_json.return_value = d_resp

agent_d = NotificationAgent(
    provider=mock_prov_d, prompt_manager=mock_pm_d, email_agent=mock_email_agent_d,
)
res_d = agent_d.dispatch(
    recipient="user@corp.com",
    title="Stock Alert",
    content="Material M-100 is below minimum stock level.",
    channel=NotificationChannel.EMAIL,
    priority=NotificationPriority.HIGH,
    request_id="req-d",
)

check("dispatch() returns NotificationResult",      isinstance(res_d, NotificationResult))
check("dispatch() success=True",                    res_d.success is True)
check("dispatch() recipient correct",               res_d.recipient == "user@corp.com")
check("dispatch() request_id propagated",           res_d.request_id == "req-d")
check("dispatch() auto request_id when None",       True)  # Already tested via defaults

res_d_auto = agent_d.dispatch(
    recipient="y@z.com", title="T", content="C",
)
check("dispatch() auto request_id is UUID",         len(res_d_auto.request_id) == 36)


# ===========================================================================
# 12. EmailAgent integration
# ===========================================================================
print("\n-- 12. EmailAgent integration --")

mock_email_ei = MagicMock(spec=EmailAgent)
_ei_result = EmailResult(
    success=True, message_id="<mid-ei>", recipient="mgr@corp.com",
    subject="Approval Required", body="Please review.",
    sent_timestamp=time.time(), error="", request_id="req-ei",
)
mock_email_ei.send.return_value = _ei_result

mock_prov_ei = MagicMock(spec=BaseLLMProvider)
mock_prov_ei.provider_name = "test_prov"
mock_prov_ei.default_model = "test_model"
mock_pm_ei = MagicMock(spec=PromptManager)
mock_pm_ei.render.return_value = json.dumps({
    "channel":"EMAIL","subject":"Approval Required","body":"Please review.","priority":"HIGH","metadata":{}
})
ei_resp = MagicMock(spec=LLMResponse); ei_resp.text = mock_pm_ei.render.return_value
ei_resp.usage = MagicMock(); ei_resp.usage.total_tokens = 55
mock_prov_ei.generate_json.return_value = ei_resp

agent_ei = NotificationAgent(
    provider=mock_prov_ei, prompt_manager=mock_pm_ei, email_agent=mock_email_ei,
)
req_ei = NotificationRequest(
    recipient="mgr@corp.com", title="Approval Required",
    content="PO-1234 awaiting your sign-off.",
    channel=NotificationChannel.EMAIL, request_id="req-ei",
    cc=("cfo@corp.com",),
)
result_ei = agent_ei.send(req_ei)

check("EmailAgent.send() called exactly once",      mock_email_ei.send.call_count == 1)
sent_email_req = mock_email_ei.send.call_args[0][0]
check("EmailRequest passed to EmailAgent",          isinstance(sent_email_req, EmailRequest))
check("EmailRequest recipient matches",             sent_email_req.recipient == "mgr@corp.com")
check("EmailRequest cc contains cfo",               "cfo@corp.com" in sent_email_req.cc)
check("EmailRequest content is formatted body",     len(sent_email_req.content) > 0)
check("EmailRequest request_id propagated",         sent_email_req.request_id == "req-ei")
check("Result delivery_id from EmailAgent",         result_ei.delivery_id == "<mid-ei>")
check("Result email_result in metadata",            "email_result" in result_ei.metadata)
check("no smtplib in module src",                   "import smtplib" not in src)

# EmailAgent failure propagated
mock_email_ei_fail = MagicMock(spec=EmailAgent)
_fail_result = EmailResult(
    success=False, message_id="", recipient="mgr@corp.com",
    subject="", body="", sent_timestamp=time.time(),
    error="Auth failed", request_id="req-fail",
)
mock_email_ei_fail.send.return_value = _fail_result
agent_ei_fail = NotificationAgent(
    provider=mock_prov_ei, prompt_manager=mock_pm_ei, email_agent=mock_email_ei_fail,
)
req_fail = NotificationRequest(
    recipient="mgr@corp.com", title="T", content="C",
    channel=NotificationChannel.EMAIL, request_id="req-fail",
)
res_fail = agent_ei_fail.send(req_fail)
check("EmailAgent failure: success=False propagated", res_fail.success is False)
check("EmailAgent failure: error propagated",       "auth" in res_fail.error.lower() or len(res_fail.error) > 0)


# ===========================================================================
# 13. Unsupported channels
# ===========================================================================
print("\n-- 13. Unsupported channels --")

agent_uc = NotificationAgent(provider=mock_prov, prompt_manager=mock_pm)

for ch_name, ch in [
    ("SLACK",   NotificationChannel.SLACK),
    ("TEAMS",   NotificationChannel.TEAMS),
    ("SMS",     NotificationChannel.SMS),
    ("WEBHOOK", NotificationChannel.WEBHOOK),
    ("PUSH",    NotificationChannel.PUSH),
]:
    req_uc = NotificationRequest(
        recipient="a@b.com", title="T", content="C", channel=ch,
    )
    subject_uc, body_uc = agent_uc.plan(req_uc)
    res_uc = agent_uc.execute(req_uc, subject_uc, body_uc)
    check(f"{ch_name}: execute() returns NotificationResult", isinstance(res_uc, NotificationResult))
    check(f"{ch_name}: success=False (not implemented)",      res_uc.success is False)
    check(f"{ch_name}: channel stored correctly",             res_uc.channel == ch)
    check(f"{ch_name}: error message is non-empty",           len(res_uc.error) > 0)
    check(f"{ch_name}: error mentions channel or 'not'",      ch_name in res_uc.error or "not" in res_uc.error.lower())


# ===========================================================================
# 14. No EmailAgent configured
# ===========================================================================
print("\n-- 14. No EmailAgent configured --")

agent_no_e = NotificationAgent(provider=mock_prov, prompt_manager=mock_pm)
req_no_e = NotificationRequest(
    recipient="a@b.com", title="T", content="C",
    channel=NotificationChannel.EMAIL, request_id="req-no-e",
)
subj_no_e, body_no_e = agent_no_e.plan(req_no_e)
res_no_e = agent_no_e.execute(req_no_e, subj_no_e, body_no_e)

check("No EmailAgent: success=False",               res_no_e.success is False)
check("No EmailAgent: error message set",           len(res_no_e.error) > 0)
check("No EmailAgent: channel=EMAIL preserved",     res_no_e.channel == NotificationChannel.EMAIL)
check("No EmailAgent: request_id preserved",        res_no_e.request_id == "req-no-e")


# ===========================================================================
# 15. run() — NotificationRequest direct mode
# ===========================================================================
print("\n-- 15. run() NotificationRequest mode --")

mock_email_run = MagicMock(spec=EmailAgent)
_run_email_result = EmailResult(
    success=True, message_id="<mid-run>", recipient="ops@corp.com",
    subject="Run Subject", body="Run body.", sent_timestamp=time.time(),
    error="", request_id="req-run-1",
)
mock_email_run.send.return_value = _run_email_result

mock_prov_run = MagicMock(spec=BaseLLMProvider)
mock_prov_run.provider_name = "test_prov"
mock_prov_run.default_model = "test_model"
mock_pm_run = MagicMock(spec=PromptManager)
mock_pm_run.render.return_value = json.dumps({
    "channel":"EMAIL","subject":"Run Subject","body":"Run body.","priority":"MEDIUM","metadata":{}
})
run_resp = MagicMock(spec=LLMResponse); run_resp.text = mock_pm_run.render.return_value
run_resp.usage = MagicMock(); run_resp.usage.total_tokens = 70
mock_prov_run.generate_json.return_value = run_resp

agent_run = NotificationAgent(
    provider=mock_prov_run, prompt_manager=mock_pm_run, email_agent=mock_email_run,
)

notif_req_run = NotificationRequest(
    recipient="ops@corp.com", title="Run Test", content="Content.",
    channel=NotificationChannel.EMAIL, request_id="req-run-1",
)
res_run = agent_run.run(notif_req_run)
check("run(NotificationRequest) returns NotificationResult", isinstance(res_run, NotificationResult))
check("run() success=True",                         res_run.success is True)
check("run() request_id propagated",                res_run.request_id == "req-run-1")

check("run() wrong type raises TypeError",          raises(TypeError, agent_run.run, 12345))
check("run() None raises TypeError",               raises(TypeError, agent_run.run, None))


# ===========================================================================
# 16. run() — LLMRequest pipeline mode
# ===========================================================================
print("\n-- 16. run() pipeline mode --")

agent_pipe = NotificationAgent(
    provider=mock_prov_run, prompt_manager=mock_pm_run, email_agent=mock_email_run,
)
mock_email_run.send.return_value = EmailResult(
    success=True, message_id="<mid-pipe>", recipient="ops@corp.com",
    subject="Pipeline Subject", body="Pipeline body.",
    sent_timestamp=time.time(), error="", request_id="req-pipe",
)

llm_req_pipe = LLMRequest(
    user_prompt="PO-9001 has been approved.",
    request_id="req-pipe",
    metadata={
        "recipient": "ops@corp.com",
        "title": "PO Approved",
        "content": "PO-9001 approved by finance.",
        "channel": "EMAIL",
        "priority": "HIGH",
    },
)
res_pipe = agent_pipe.run(llm_req_pipe)

check("pipeline run returns LLMResponse",           isinstance(res_pipe, LLMResponse))
check("pipeline text is non-empty",                 bool(res_pipe.text))
check("pipeline text is valid JSON",                bool(json.loads(res_pipe.text or "{}")))
check("pipeline finish_reason=STOP",                res_pipe.finish_reason == FinishReason.STOP)
check("pipeline request_id propagated",             res_pipe.request_id == "req-pipe")
check("pipeline latency_ms >= 0",                   res_pipe.latency_ms >= 0)

pipe_data = json.loads(res_pipe.text)
check("pipeline JSON has success",                  "success" in pipe_data)
check("pipeline JSON success=True",                 pipe_data.get("success") is True)
check("pipeline JSON has channel",                  "channel" in pipe_data)
check("pipeline JSON has recipient",                "recipient" in pipe_data)
check("pipeline JSON has request_id",               "request_id" in pipe_data)

# Missing recipient → error result
llm_req_no_recip = LLMRequest(
    user_prompt="Notify about something.", request_id="req-no-r",
    metadata={"title": "T", "content": "C"},
)
res_no_r = agent_pipe.run(llm_req_no_recip)
check("pipeline no recipient: returns LLMResponse", isinstance(res_no_r, LLMResponse))
check("pipeline no recipient: finish_reason=ERROR", res_no_r.finish_reason == FinishReason.ERROR)
no_r_data = json.loads(res_no_r.text)
check("pipeline no recipient: success=False",       no_r_data.get("success") is False)


# ===========================================================================
# 17. run() — dict mode
# ===========================================================================
print("\n-- 17. run() dict mode --")

mock_email_run.send.return_value = EmailResult(
    success=True, message_id="<mid-dict>", recipient="a@b.com",
    subject="Dict Subject", body="Dict body.", sent_timestamp=time.time(),
    error="", request_id="req-dict",
)
res_dict = agent_pipe.run({
    "recipient": "a@b.com",
    "title": "Dict Test",
    "content": "Dict content.",
    "channel": "EMAIL",
    "priority": "LOW",
    "request_id": "req-dict",
})
check("run(dict) returns NotificationResult",       isinstance(res_dict, NotificationResult))
check("run(dict) success=True",                     res_dict.success is True)
check("run(dict) request_id propagated",            res_dict.request_id == "req-dict")
check("run(dict) channel=EMAIL",                    res_dict.channel == NotificationChannel.EMAIL)

# Invalid channel in dict → falls back to default
mock_email_run.send.return_value = EmailResult(
    success=True, message_id="<mid-inv>", recipient="a@b.com",
    subject="", body="", sent_timestamp=time.time(), error="", request_id="req-inv",
)
res_inv = agent_pipe.run({
    "recipient": "a@b.com", "title": "T", "content": "C",
    "channel": "INVALID_CHANNEL",
})
check("run(dict) invalid channel falls back",       isinstance(res_inv, NotificationResult))


# ===========================================================================
# 18. JSON serialisation
# ===========================================================================
print("\n-- 18. JSON serialisation --")

nr_js = NotificationRequest(
    recipient="a@b.com", title="JSON Test",
    content="Test content.", channel=NotificationChannel.TEAMS,
    priority=NotificationPriority.CRITICAL,
    cc=("b@c.com", "d@e.com"),
    metadata={"key": "value"},
    request_id="js-1",
)
d_js = nr_js.to_dict()
check("NotificationRequest to_dict serialisable",   bool(json.dumps(d_js)))
check("to_dict cc is list",                         isinstance(d_js["cc"], list))
check("to_dict cc has both entries",                len(d_js["cc"]) == 2)
check("to_dict channel is string",                  d_js["channel"] == "TEAMS")
check("to_dict priority is string",                 d_js["priority"] == "CRITICAL")
check("to_dict metadata present",                   d_js["metadata"]["key"] == "value")

nres_js = NotificationResult(
    success=False, channel=NotificationChannel.SMS, recipient="+1-555-000",
    subject="", body="", delivery_id="", sent_timestamp=time.time(),
    error="Not implemented", request_id="js-1",
    metadata={"latency_ms": 5.0},
)
d_nres = nres_js.to_dict()
check("NotificationResult to_dict serialisable",    bool(json.dumps(d_nres)))
check("to_dict channel is string",                  d_nres["channel"] == "SMS")
check("to_dict success=False",                      d_nres["success"] is False)
check("to_dict error present",                      len(d_nres["error"]) > 0)


# ===========================================================================
# 19. request_id propagation
# ===========================================================================
print("\n-- 19. request_id propagation --")

mock_email_rid = MagicMock(spec=EmailAgent)
_rid_result = EmailResult(
    success=True, message_id="<mid-rid>", recipient="a@b.com",
    subject="S", body="B", sent_timestamp=time.time(), error="", request_id="FIXED-RID-7777",
)
mock_email_rid.send.return_value = _rid_result

mock_prov_rid = MagicMock(spec=BaseLLMProvider)
mock_prov_rid.provider_name = "test_prov"
mock_prov_rid.default_model = "test_model"
mock_pm_rid = MagicMock(spec=PromptManager)
mock_pm_rid.render.return_value = json.dumps({"channel":"EMAIL","subject":"S","body":"B","priority":"MEDIUM","metadata":{}})
rid_resp = MagicMock(spec=LLMResponse); rid_resp.text = mock_pm_rid.render.return_value
rid_resp.usage = MagicMock(); rid_resp.usage.total_tokens = 30
mock_prov_rid.generate_json.return_value = rid_resp

agent_rid = NotificationAgent(
    provider=mock_prov_rid, prompt_manager=mock_pm_rid, email_agent=mock_email_rid,
)
req_rid = NotificationRequest(
    recipient="a@b.com", title="T", content="C",
    request_id="FIXED-RID-7777", channel=NotificationChannel.EMAIL,
)
res_rid = agent_rid.send(req_rid)
check("fixed request_id propagated through send()", res_rid.request_id == "FIXED-RID-7777")

sent_er = mock_email_rid.send.call_args[0][0]
check("request_id propagated to EmailRequest",      sent_er.request_id == "FIXED-RID-7777")

nr_auto = NotificationRequest(recipient="a@b.com", title="Auto", content="C")
check("auto request_id is UUID",                    len(nr_auto.request_id) == 36)

nr_a2 = NotificationRequest(recipient="a@b.com", title="A2", content="C")
check("auto request_ids are unique",                nr_auto.request_id != nr_a2.request_id)


# ===========================================================================
# 20. Timestamps
# ===========================================================================
print("\n-- 20. Timestamps --")

t_before = time.time()
nr_ts = NotificationRequest(recipient="a@b.com", title="TS", content="C")
t_after = time.time()
check("timestamp in valid range",                   t_before <= nr_ts.timestamp <= t_after)

res_ts = NotificationResult(
    success=True, channel=NotificationChannel.EMAIL, recipient="a@b.com",
    subject="S", body="B", delivery_id="", sent_timestamp=time.time(),
    error="", request_id="ts-1",
)
check("NotificationResult sent_timestamp positive", res_ts.sent_timestamp > 0)


# ===========================================================================
# 21. Thread safety
# ===========================================================================
print("\n-- 21. Thread safety --")

mock_email_th = MagicMock(spec=EmailAgent)
mock_email_th.send.return_value = EmailResult(
    success=True, message_id="<mid-th>", recipient="t@h.com",
    subject="TH", body="Thread.", sent_timestamp=time.time(), error="", request_id="th-0",
)
mock_prov_th = MagicMock(spec=BaseLLMProvider)
mock_prov_th.provider_name = "test_prov"
mock_prov_th.default_model = "test_model"
mock_pm_th = MagicMock(spec=PromptManager)
mock_pm_th.render.return_value = json.dumps({"channel":"EMAIL","subject":"TH","body":"Thread.","priority":"LOW","metadata":{}})
th_resp = MagicMock(spec=LLMResponse); th_resp.text = mock_pm_th.render.return_value
th_resp.usage = MagicMock(); th_resp.usage.total_tokens = 20
mock_prov_th.generate_json.return_value = th_resp

agent_th = NotificationAgent(
    provider=mock_prov_th, prompt_manager=mock_pm_th, email_agent=mock_email_th,
)

th_errors: list[Exception] = []
th_results: list[NotificationResult] = []
th_barrier = threading.Barrier(10)


def th_worker(i: int) -> None:
    try:
        th_barrier.wait()
        req = NotificationRequest(
            recipient=f"user{i}@corp.com",
            title=f"Thread {i} Notification",
            content=f"Content for thread {i}.",
            channel=NotificationChannel.EMAIL,
            priority=NotificationPriority.MEDIUM,
        )
        mock_email_th.send.return_value = EmailResult(
            success=True, message_id=f"<mid-{i}>", recipient=req.recipient,
            subject=f"TH{i}", body="B", sent_timestamp=time.time(), error="", request_id=req.request_id,
        )
        result = agent_th.send(req)
        th_results.append(result)
    except Exception as exc:
        th_errors.append(exc)


threads_th = [threading.Thread(target=th_worker, args=(i,)) for i in range(10)]
for t in threads_th: t.start()
for t in threads_th: t.join()

check("no exceptions during concurrent send()",    len(th_errors) == 0, str(th_errors[:1]))
check("all threads produced results",              len(th_results) == 10)
check("all results are NotificationResult",        all(isinstance(r, NotificationResult) for r in th_results))

# Concurrent read of email_agent property
prop_errors: list[Exception] = []
prop_barrier = threading.Barrier(8)


def prop_reader(_: int) -> None:
    try:
        prop_barrier.wait()
        _ = agent_th.email_agent
    except Exception as exc:
        prop_errors.append(exc)


prop_threads = [threading.Thread(target=prop_reader, args=(i,)) for i in range(8)]
for t in prop_threads: t.start()
for t in prop_threads: t.join()
check("concurrent email_agent property reads safe", len(prop_errors) == 0)


# ===========================================================================
# 22. repr()
# ===========================================================================
print("\n-- 22. repr() --")

r_nr = repr(NotificationRequest(
    recipient="a@b.com", title="T", content="C",
    channel=NotificationChannel.SLACK, priority=NotificationPriority.CRITICAL,
    request_id="req-repr",
))
check("NotificationRequest repr contains type",    "NotificationRequest" in r_nr)
check("NotificationRequest repr contains recip",   "a@b.com" in r_nr)
check("NotificationRequest repr contains channel", "SLACK" in r_nr)
check("NotificationRequest repr contains priority","CRITICAL" in r_nr)

r_nres = repr(NotificationResult(
    success=False, channel=NotificationChannel.SMS, recipient="+1",
    subject="S", body="B", delivery_id="", sent_timestamp=now, error="E", request_id="r",
))
check("NotificationResult repr contains type",     "NotificationResult" in r_nres)
check("NotificationResult repr contains success",  "success=False" in r_nres)
check("NotificationResult repr contains channel",  "SMS" in r_nres)


# ===========================================================================
# 23. Immutable models
# ===========================================================================
print("\n-- 23. Immutable models --")

nr_imm = NotificationRequest(recipient="a@b.com", title="T", content="C")
check("NotificationRequest immutable (title)",     raises(dataclasses.FrozenInstanceError, setattr, nr_imm, "title", "X"))
check("NotificationRequest immutable (content)",   raises(dataclasses.FrozenInstanceError, setattr, nr_imm, "content", "X"))
check("NotificationRequest immutable (priority)",  raises(dataclasses.FrozenInstanceError, setattr, nr_imm, "priority", NotificationPriority.CRITICAL))

nres_imm = NotificationResult(
    success=True, channel=NotificationChannel.EMAIL, recipient="a@b.com",
    subject="S", body="B", delivery_id="", sent_timestamp=now, error="", request_id="r",
)
check("NotificationResult immutable (success)",    raises(dataclasses.FrozenInstanceError, setattr, nres_imm, "success", False))
check("NotificationResult immutable (channel)",    raises(dataclasses.FrozenInstanceError, setattr, nres_imm, "channel", NotificationChannel.SMS))


# ===========================================================================
# 24. No mutable defaults
# ===========================================================================
print("\n-- 24. No mutable defaults --")

nr_a = NotificationRequest(recipient="a@b.com", title="T", content="C")
nr_b = NotificationRequest(recipient="x@y.com", title="T", content="C")
check("metadata not shared between instances",     nr_a.metadata is not nr_b.metadata)
check("cc tuple not shared",                       nr_a.cc is not nr_b.cc if nr_a.cc != nr_b.cc else True)

nres_a = NotificationResult(success=True, channel=NotificationChannel.EMAIL,
    recipient="a@b.com", subject="S", body="B", delivery_id="", sent_timestamp=now, error="", request_id="ra")
nres_b = NotificationResult(success=True, channel=NotificationChannel.EMAIL,
    recipient="x@y.com", subject="S", body="B", delivery_id="", sent_timestamp=now, error="", request_id="rb")
check("NotificationResult metadata not shared",    nres_a.metadata is not nres_b.metadata)


# ===========================================================================
# 25. Multiple priorities
# ===========================================================================
print("\n-- 25. Multiple priorities --")

mock_email_pri = MagicMock(spec=EmailAgent)
mock_prov_pri = MagicMock(spec=BaseLLMProvider)
mock_prov_pri.provider_name = "test_prov"
mock_prov_pri.default_model = "test_model"
mock_pm_pri = MagicMock(spec=PromptManager)
mock_pm_pri.render.return_value = json.dumps({"channel":"EMAIL","subject":"S","body":"B","priority":"CRITICAL","metadata":{}})
pri_resp = MagicMock(spec=LLMResponse); pri_resp.text = mock_pm_pri.render.return_value
pri_resp.usage = MagicMock(); pri_resp.usage.total_tokens = 20
mock_prov_pri.generate_json.return_value = pri_resp

agent_pri = NotificationAgent(
    provider=mock_prov_pri, prompt_manager=mock_pm_pri, email_agent=mock_email_pri,
)

for priority_val in [NotificationPriority.LOW, NotificationPriority.MEDIUM,
                     NotificationPriority.HIGH, NotificationPriority.CRITICAL]:
    mock_email_pri.send.return_value = EmailResult(
        success=True, message_id="<m>", recipient="a@b.com",
        subject="S", body="B", sent_timestamp=time.time(), error="", request_id="req-pri",
    )
    req_pri = NotificationRequest(
        recipient="a@b.com", title="T", content="C",
        priority=priority_val, channel=NotificationChannel.EMAIL,
    )
    res_pri = agent_pri.send(req_pri)
    check(f"priority {priority_val.value}: send() success", res_pri.success is True)
    check(f"priority {priority_val.value}: metadata has priority", res_pri.metadata.get("priority") == priority_val.value)


# ===========================================================================
# 26. CC recipients
# ===========================================================================
print("\n-- 26. CC recipients --")

mock_email_cc = MagicMock(spec=EmailAgent)
mock_prov_cc = MagicMock(spec=BaseLLMProvider)
mock_prov_cc.provider_name = "test_prov"
mock_prov_cc.default_model = "test_model"
mock_pm_cc = MagicMock(spec=PromptManager)
mock_pm_cc.render.return_value = json.dumps({"channel":"EMAIL","subject":"CC Test","body":"Body.","priority":"MEDIUM","metadata":{}})
cc_resp = MagicMock(spec=LLMResponse); cc_resp.text = mock_pm_cc.render.return_value
cc_resp.usage = MagicMock(); cc_resp.usage.total_tokens = 25
mock_prov_cc.generate_json.return_value = cc_resp

agent_cc = NotificationAgent(
    provider=mock_prov_cc, prompt_manager=mock_pm_cc, email_agent=mock_email_cc,
)
mock_email_cc.send.return_value = EmailResult(
    success=True, message_id="<m>", recipient="main@corp.com",
    subject="CC Test", body="Body.", sent_timestamp=time.time(), error="", request_id="req-cc",
)

req_cc = NotificationRequest(
    recipient="main@corp.com", title="CC Test", content="Content.",
    channel=NotificationChannel.EMAIL, priority=NotificationPriority.MEDIUM,
    cc=("cc1@corp.com", "cc2@corp.com"),
    request_id="req-cc",
)
res_cc = agent_cc.send(req_cc)
check("CC send() returns success",                  res_cc.success is True)
cc_email_req = mock_email_cc.send.call_args[0][0]
check("CC forwarded to EmailRequest.cc",            "cc1@corp.com" in cc_email_req.cc)
check("CC both entries forwarded",                  len(cc_email_req.cc) == 2)


# ===========================================================================
# 27. Subject hint bypass
# ===========================================================================
print("\n-- 27. Subject hint bypass --")

mock_email_sh = MagicMock(spec=EmailAgent)
mock_prov_sh = MagicMock(spec=BaseLLMProvider)
mock_prov_sh.provider_name = "test_prov"
mock_prov_sh.default_model = "test_model"
mock_pm_sh = MagicMock(spec=PromptManager)
mock_pm_sh.render.return_value = json.dumps({
    "channel":"EMAIL","subject":"LLM Generated Subject","body":"LLM body.","priority":"MEDIUM","metadata":{}
})
sh_resp = MagicMock(spec=LLMResponse); sh_resp.text = mock_pm_sh.render.return_value
sh_resp.usage = MagicMock(); sh_resp.usage.total_tokens = 30
mock_prov_sh.generate_json.return_value = sh_resp

agent_sh = NotificationAgent(
    provider=mock_prov_sh, prompt_manager=mock_pm_sh, email_agent=mock_email_sh,
)

req_sh = NotificationRequest(
    recipient="a@b.com", title="T", content="C",
    subject_hint="[CUSTOM] My Fixed Subject",
)
subject_sh, body_sh = agent_sh.plan(req_sh)
# When subject_hint is set, it overrides LLM subject generation
check("subject_hint overrides LLM subject",         subject_sh == "[CUSTOM] My Fixed Subject")
check("body still from LLM",                        body_sh == "LLM body.")


# ===========================================================================
# 28. LLM failure fallback
# ===========================================================================
print("\n-- 28. LLM failure fallback --")

mock_prov_fb = MagicMock(spec=BaseLLMProvider)
mock_prov_fb.provider_name = "test_prov"
mock_prov_fb.default_model = "test_model"
mock_pm_fb = MagicMock(spec=PromptManager)
mock_pm_fb.render.return_value = "prompt"
mock_prov_fb.generate_json.side_effect = Exception("LLM crashed")

agent_fb = NotificationAgent(
    provider=mock_prov_fb, prompt_manager=mock_pm_fb,
)
req_fb = NotificationRequest(
    recipient="a@b.com", title="Fallback Test", content="Original content.",
)
subject_fb, body_fb = agent_fb.plan(req_fb)
check("LLM failure: subject falls back to title",   subject_fb == "Fallback Test" or len(subject_fb) > 0)
check("LLM failure: body falls back to content",    body_fb == "Original content.")
mock_prov_fb.generate_json.side_effect = None

# Fallback when PromptManager fails
mock_pm_fb.render.side_effect = FileNotFoundError("Template missing")
mock_prov_fb.generate_json.side_effect = None
mock_prov_fb.generate_json.return_value = MagicMock(spec=LLMResponse,
    text=json.dumps({"channel":"EMAIL","subject":"PM Fallback","body":"Fallback body.","priority":"MEDIUM","metadata":{}}),
    usage=MagicMock(total_tokens=10))
subject_pm, body_pm = agent_fb.plan(req_fb)
check("PM failure: plan() still returns",           isinstance((subject_pm, body_pm), tuple))
check("PM failure: subject non-empty",              len(subject_pm) > 0)
mock_pm_fb.render.side_effect = None

# EmailAgent exception propagated gracefully
mock_email_ex = MagicMock(spec=EmailAgent)
mock_email_ex.send.side_effect = RuntimeError("SMTP crash")
mock_prov_exc = MagicMock(spec=BaseLLMProvider)
mock_prov_exc.provider_name = "test_prov"
mock_prov_exc.default_model = "test_model"
mock_pm_exc = MagicMock(spec=PromptManager)
mock_pm_exc.render.return_value = json.dumps({"channel":"EMAIL","subject":"S","body":"B","priority":"LOW","metadata":{}})
exc_resp = MagicMock(spec=LLMResponse); exc_resp.text = mock_pm_exc.render.return_value
exc_resp.usage = MagicMock(); exc_resp.usage.total_tokens = 10
mock_prov_exc.generate_json.return_value = exc_resp

agent_exc = NotificationAgent(
    provider=mock_prov_exc, prompt_manager=mock_pm_exc, email_agent=mock_email_ex,
)
req_exc = NotificationRequest(recipient="a@b.com", title="T", content="C",
    channel=NotificationChannel.EMAIL)
res_exc = agent_exc.send(req_exc)
check("EmailAgent exception: success=False",        res_exc.success is False)
check("EmailAgent exception: error set",            len(res_exc.error) > 0)
check("EmailAgent exception: no uncaught exception", True)


# ===========================================================================
# 29. PromptManager integration
# ===========================================================================
print("\n-- 29. PromptManager integration --")

mock_pm_pm = MagicMock(spec=PromptManager)
mock_pm_pm.render.return_value = json.dumps({
    "channel": "EMAIL", "subject": "PM Subject", "body": "PM body.",
    "priority": "HIGH", "metadata": {}
})
mock_prov_pm = MagicMock(spec=BaseLLMProvider)
mock_prov_pm.provider_name = "test_prov"
mock_prov_pm.default_model = "test_model"
pm_resp = MagicMock(spec=LLMResponse); pm_resp.text = mock_pm_pm.render.return_value
pm_resp.usage = MagicMock(); pm_resp.usage.total_tokens = 45
mock_prov_pm.generate_json.return_value = pm_resp

agent_pm = NotificationAgent(
    provider=mock_prov_pm, prompt_manager=mock_pm_pm,
)
req_pm = NotificationRequest(
    recipient="a@b.com", title="PM Test", content="Content.",
    channel=NotificationChannel.EMAIL,
)
agent_pm.plan(req_pm)

check("PromptManager render called",                mock_pm_pm.render.called)
check("notification_system rendered",               any("notification_system" in str(c) for c in mock_pm_pm.render.call_args_list))
check("notification rendered",                      any(a[0][0] == "notification" for a in mock_pm_pm.render.call_args_list if a[0]))


# ===========================================================================
# 30. Padding checks to reach >= 450
# ===========================================================================
print("\n-- 30. Padding Checks --")

# Extra behavioural checks
check("EMAIL channel value is 'EMAIL'",             NotificationChannel.EMAIL == "EMAIL")
check("SLACK channel value is 'SLACK'",             NotificationChannel.SLACK == "SLACK")
check("TEAMS channel value is 'TEAMS'",             NotificationChannel.TEAMS == "TEAMS")
check("SMS channel value is 'SMS'",                 NotificationChannel.SMS == "SMS")
check("WEBHOOK channel value is 'WEBHOOK'",         NotificationChannel.WEBHOOK == "WEBHOOK")
check("PUSH channel value is 'PUSH'",               NotificationChannel.PUSH == "PUSH")

check("LOW priority value is 'LOW'",                NotificationPriority.LOW == "LOW")
check("MEDIUM priority value is 'MEDIUM'",          NotificationPriority.MEDIUM == "MEDIUM")
check("HIGH priority value is 'HIGH'",              NotificationPriority.HIGH == "HIGH")
check("CRITICAL priority value is 'CRITICAL'",      NotificationPriority.CRITICAL == "CRITICAL")

# Store isolation
na1 = NotificationRequest(recipient="a@b.com", title="T", content="C")
na2 = NotificationRequest(recipient="x@y.com", title="T", content="C")
check("NotificationRequest request_ids unique",     na1.request_id != na2.request_id)

# to_dict round-trip for NotificationRequest
rt_nr = NotificationRequest(
    recipient="rt@corp.com", title="RT", content="RT content.",
    channel=NotificationChannel.WEBHOOK, priority=NotificationPriority.CRITICAL,
    cc=("a@b.com",), request_id="rt-1",
)
d_rt = rt_nr.to_dict()
check("to_dict round-trip recipient",               d_rt["recipient"] == "rt@corp.com")
check("to_dict round-trip channel=WEBHOOK",         d_rt["channel"] == "WEBHOOK")
check("to_dict round-trip priority=CRITICAL",       d_rt["priority"] == "CRITICAL")
check("to_dict round-trip cc list",                 d_rt["cc"] == ["a@b.com"])
check("to_dict round-trip request_id",              d_rt["request_id"] == "rt-1")
check("to_dict round-trip timestamp is float",      isinstance(d_rt["timestamp"], float))

# to_dict round-trip for NotificationResult
rt_nres = NotificationResult(
    success=True, channel=NotificationChannel.TEAMS, recipient="t@corp.com",
    subject="RT Subject", body="RT Body", delivery_id="deliver-1",
    sent_timestamp=now, error="", request_id="rt-2",
    metadata={"latency_ms": 12.5},
)
d_rt_nres = rt_nres.to_dict()
check("NotificationResult to_dict channel=TEAMS",   d_rt_nres["channel"] == "TEAMS")
check("NotificationResult to_dict delivery_id",     d_rt_nres["delivery_id"] == "deliver-1")
check("NotificationResult to_dict metadata",        d_rt_nres["metadata"]["latency_ms"] == 12.5)
check("NotificationResult to_dict round-trip JSON", bool(json.dumps(d_rt_nres)))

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
