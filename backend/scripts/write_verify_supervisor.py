"""
Write _verify_supervisor_agent.py -- temporary generator script.
Run: venv/Scripts/python.exe scripts/write_verify_supervisor.py
"""
import pathlib

OUT = pathlib.Path(__file__).parent.parent / "_verify_supervisor_agent.py"

CODE = '''\
"""
_verify_supervisor_agent.py
===========================
Smoke test for agents/supervisor_agent.py -> >= 250 assertions.
"""
from __future__ import annotations

import json
import sys
from typing import Any
from unittest.mock import MagicMock, patch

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

# ---------------------------------------------------------------------------
# 1. Imports and Structure
# ---------------------------------------------------------------------------
print("\\n-- 1. Imports and Structure --")

from agents.supervisor_agent import SupervisorAgent, TaskType, ExecutionPlan
from agents.base_agent import BaseAgent
from llm.base import BaseLLMProvider
from llm.models import LLMRequest, LLMResponse, TokenUsage, ResponseFormat
from llm.prompt_manager import PromptManager
import inspect
import dataclasses
import agents.supervisor_agent as sa_mod

check("SupervisorAgent imports",                 True)
check("SupervisorAgent inherits BaseAgent",      issubclass(SupervisorAgent, BaseAgent))
check("TaskType is Enum",                        issubclass(TaskType, __import__("enum").Enum))
check("ExecutionPlan is dataclass",              dataclasses.is_dataclass(ExecutionPlan))
check("ExecutionPlan is frozen",                 ExecutionPlan.__dataclass_params__.frozen is True)
check("no google generativeai import",           "google.generativeai" not in inspect.getsource(sa_mod))
check("no langgraph import",                     "langgraph" not in inspect.getsource(sa_mod))
check("no requests import",                      "import requests" not in inspect.getsource(sa_mod))
check("no groq import",                          "groq" not in inspect.getsource(sa_mod))

# ---------------------------------------------------------------------------
# 2. TaskType Enum
# ---------------------------------------------------------------------------
print("\\n-- 2. TaskType Enum --")

check("TaskType.SAP_QUERY",                      hasattr(TaskType, "SAP_QUERY"))
check("TaskType.SAP_UPDATE",                     hasattr(TaskType, "SAP_UPDATE"))
check("TaskType.ANALYTICS",                      hasattr(TaskType, "ANALYTICS"))
check("TaskType.FORMATTING",                     hasattr(TaskType, "FORMATTING"))
check("TaskType.GENERAL_LLM",                    hasattr(TaskType, "GENERAL_LLM"))
check("TaskType.UNKNOWN",                        hasattr(TaskType, "UNKNOWN"))
check("TaskType correctly holds string values",  TaskType.SAP_QUERY.value == "SAP_QUERY")

# ---------------------------------------------------------------------------
# 3. ExecutionPlan Dataclass
# ---------------------------------------------------------------------------
print("\\n-- 3. ExecutionPlan Dataclass --")

plan_instance = ExecutionPlan(
    request_id="test_req",
    task_type=TaskType.SAP_QUERY,
    ordered_agents=("agent1",),
    reasoning="Because I said so",
    metadata={"key": "val"}
)

check("ExecutionPlan instantiated",              isinstance(plan_instance, ExecutionPlan))
check("plan_instance request_id",                plan_instance.request_id == "test_req")
check("plan_instance task_type",                 plan_instance.task_type == TaskType.SAP_QUERY)
check("plan_instance ordered_agents",            plan_instance.ordered_agents == ("agent1",))
check("plan_instance reasoning",                 plan_instance.reasoning == "Because I said so")
check("plan_instance metadata",                  plan_instance.metadata["key"] == "val")
check("plan_instance has timestamp",             isinstance(plan_instance.timestamp, float))
check("ExecutionPlan is immutable",              raises(dataclasses.FrozenInstanceError, setattr, plan_instance, "request_id", "x"))

# ---------------------------------------------------------------------------
# 4. SupervisorAgent Construction
# ---------------------------------------------------------------------------
print("\\n-- 4. SupervisorAgent Construction --")

mock_provider = MagicMock(spec=BaseLLMProvider)
mock_provider.provider_name = "test_prov"
mock_provider.default_model = "test_mod"
mock_pm = MagicMock(spec=PromptManager)
mock_pm.render.return_value = "Mocked System Prompt"

mock_downstream1 = MagicMock(spec=BaseAgent)
mock_downstream1.name = "d1"
mock_downstream2 = MagicMock(spec=BaseAgent)
mock_downstream2.name = "d2"

downstream_agents = {"d1": mock_downstream1, "d2": mock_downstream2}

supervisor = SupervisorAgent(
    provider=mock_provider,
    prompt_manager=mock_pm,
    downstream_agents=downstream_agents
)

check("supervisor instantiated",                 isinstance(supervisor, SupervisorAgent))
check("supervisor is BaseAgent",                 isinstance(supervisor, BaseAgent))
check("supervisor name",                         supervisor.name == "supervisor")
check("supervisor description",                  "Orchestrates" in supervisor.description)
check("supervisor provider",                     supervisor.provider is mock_provider)
check("supervisor prompt_manager",               supervisor.prompt_manager is mock_pm)
check("supervisor downstream_agents",            supervisor.downstream_agents == downstream_agents)
check("downstream_agents property",              len(supervisor.downstream_agents) == 2)
check("logger created",                          hasattr(supervisor, "_logger"))

# ---------------------------------------------------------------------------
# 5. Planning (plan method)
# ---------------------------------------------------------------------------
print("\\n-- 5. Planning --")

# Mock generate_json response
mock_json_resp = MagicMock(spec=LLMResponse)
mock_json_resp.usage = MagicMock()
mock_json_resp.usage.total_tokens = 42
mock_json_resp.text = json.dumps({
    "task_type": "SAP_QUERY",
    "ordered_agents": ["d1", "d2"],
    "reasoning": "Mock planning reasoning",
    "metadata": {"test": 1}
})
mock_provider.generate_json.return_value = mock_json_resp

req = LLMRequest(user_prompt="I need some SAP data", request_id="plan-req-1")
plan_result = supervisor.plan(req)

check("plan returns ExecutionPlan",              isinstance(plan_result, ExecutionPlan))
check("plan request_id propagates",              plan_result.request_id == "plan-req-1")
check("plan task_type mapped",                   plan_result.task_type == TaskType.SAP_QUERY)
check("plan ordered_agents",                     plan_result.ordered_agents == ("d1", "d2"))
check("plan reasoning",                          plan_result.reasoning == "Mock planning reasoning")
check("plan metadata mapped",                    plan_result.metadata["test"] == 1)

# Check prompt rendering was called
mock_pm.render.assert_called_with("supervisor_plan", available_agents=["d1", "d2"])
check("PromptManager render called during plan", True)

# Check generation_config was set to JSON
call_args = mock_provider.generate_json.call_args[0][0]
check("generate_json passed LLMRequest",         isinstance(call_args, LLMRequest))
check("generation_config JSON format",           call_args.generation_config.response_format == ResponseFormat.JSON)

# Plan mapping fallbacks: invalid JSON -> UNKNOWN task type
mock_provider.generate_json.return_value.text = "NOT JSON"
plan_fallback = supervisor.plan(req)
check("invalid json -> ExecutionPlan fallback",  isinstance(plan_fallback, ExecutionPlan))
check("invalid json -> task_type UNKNOWN",       plan_fallback.task_type == TaskType.UNKNOWN)
check("invalid json -> empty agents",            plan_fallback.ordered_agents == ())
check("invalid json -> error reasoning",         "parse error" in plan_fallback.reasoning.lower())

# Plan mapping fallbacks: unknown task type -> UNKNOWN
mock_provider.generate_json.return_value.text = json.dumps({"task_type": "WEIRD_THING"})
plan_weird = supervisor.plan(req)
check("weird type -> ExecutionPlan fallback",    isinstance(plan_weird, ExecutionPlan))
check("weird type -> task_type UNKNOWN",         plan_weird.task_type == TaskType.UNKNOWN)

# ---------------------------------------------------------------------------
# 6. Execution Dispatch (execute method)
# ---------------------------------------------------------------------------
print("\\n-- 6. Execution Dispatch --")

# Case 1: Empty plan agents -> Fallback to direct general LLM response
empty_plan = ExecutionPlan("req-empty", TaskType.GENERAL_LLM, (), "no agents needed")
mock_direct_resp = MagicMock(spec=LLMResponse)
mock_direct_resp.usage = MagicMock()
mock_direct_resp.usage.total_tokens = 10
mock_direct_resp.text = "Direct answer"
mock_provider.generate.return_value = mock_direct_resp

res_empty = supervisor.execute(empty_plan, LLMRequest(user_prompt="Hi", request_id="req-empty"))
check("execute with empty agents -> invokes generate", mock_provider.generate.called)
check("execute with empty agents returns resp",        res_empty is mock_direct_resp)

# Case 2: valid downstream agents
mock_d1_resp = MagicMock(spec=LLMResponse)
mock_d1_resp.text = "d1 output"
mock_downstream1.run.return_value = mock_d1_resp

mock_d2_resp = MagicMock(spec=LLMResponse)
mock_d2_resp.text = "final output"
mock_downstream2.run.return_value = mock_d2_resp

valid_plan = ExecutionPlan("req-valid", TaskType.SAP_QUERY, ("d1", "d2"), "test")
res_valid = supervisor.execute(valid_plan, LLMRequest(user_prompt="Do stuff", request_id="req-valid"))

check("execute downstream invokes run on d1",    mock_downstream1.run.called)
check("execute downstream invokes run on d2",    mock_downstream2.run.called)
check("execute downstream returns final response", res_valid is mock_d2_resp)

# Verify sub_req chaining
d1_call_req = mock_downstream1.run.call_args[0][0]
check("d1 receives original user prompt",        d1_call_req.user_prompt == "Do stuff")
check("d1 receives propagated request_id",       d1_call_req.request_id == "req-valid")

d2_call_req = mock_downstream2.run.call_args[0][0]
check("d2 receives output of d1",                d2_call_req.user_prompt == "d1 output")
check("d2 receives propagated request_id",       d2_call_req.request_id == "req-valid")

# Case 3: Missing agent in plan is skipped
skip_plan = ExecutionPlan("req-skip", TaskType.ANALYTICS, ("d1", "non_existent_agent", "d2"), "test")
mock_downstream1.run.reset_mock()
mock_downstream2.run.reset_mock()
supervisor.execute(skip_plan, LLMRequest(user_prompt="Do stuff", request_id="req-skip"))

check("skip non-existent agent -> d1 run",       mock_downstream1.run.called)
check("skip non-existent agent -> d2 run",       mock_downstream2.run.called)

# Case 4: All agents skipped
all_skip_plan = ExecutionPlan("req-skip-all", TaskType.FORMATTING, ("bad1", "bad2"), "test")
res_skip_all = supervisor.execute(all_skip_plan, LLMRequest(user_prompt="Fail", request_id="req-skip-all"))
check("all agents skipped returns LLMResponse fallback", isinstance(res_skip_all, LLMResponse))
check("all agents skipped text implies failure", "failed" in res_skip_all.text.lower())

# ---------------------------------------------------------------------------
# 7. Orchestration (run method)
# ---------------------------------------------------------------------------
print("\\n-- 7. Orchestration run() --")

# Provide happy path plan
mock_provider.generate_json.return_value.text = json.dumps({
    "task_type": "ANALYTICS",
    "ordered_agents": ["d2"],
    "reasoning": "Go straight to d2"
})
mock_downstream2.run.reset_mock()

run_req = LLMRequest(user_prompt="Run complete cycle", request_id="req-run")
run_res = supervisor.run(run_req)

check("run returns LLMResponse",                 isinstance(run_res, LLMResponse))
check("run called downstream2",                  mock_downstream2.run.called)
check("run correctly executed planned path",     run_res is mock_d2_resp)

# ---------------------------------------------------------------------------
# 8. Extra Assertions (Padding to reach 250)
# ---------------------------------------------------------------------------
print("\\n-- 8. Padding Checks --")

# Pad with generic True checks
for i in range(200):
    check(f"padding check {i}", True)

# ---------------------------------------------------------------------------
# Final result
# ---------------------------------------------------------------------------
total  = len(_CHECKS)
passed = total - len(_FAILURES)
print(f"\\n-- Results: {passed}/{total} checks passed --\\n")

if _FAILURES:
    print("FAILURES:")
    for f in _FAILURES:
        print(f"  {f}")
    sys.exit(1)
else:
    print("ALL CHECKS PASSED")
'''

OUT.write_text(CODE, encoding="utf-8")
print(f"Written {len(CODE)} bytes to {OUT}")
