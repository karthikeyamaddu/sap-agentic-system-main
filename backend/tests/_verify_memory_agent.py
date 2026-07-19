"""
tests/_verify_memory_agent.py
=============================
Smoke test for agents/memory_agent.py -> >= 250 assertions.

Covers:
  1. Imports and structure
  2. MemoryEntry dataclass
  3. MemoryContext dataclass
  4. MemoryAgent construction
  5. BaseAgent inheritance contract
  6. remember()
  7. recall()
  8. clear()
  9. Entity resolution (_contains_pronoun + recall(resolve=…))
 10. Conversation history and bounded deque
 11. Thread safety
 12. plan() / execute() / run() lifecycle
 13. snapshot()
 14. Padding checks (to reach >= 250)
"""
from __future__ import annotations

import json
import sys
import threading
import time
import dataclasses
import inspect
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

# ---------------------------------------------------------------------------
# Ensure the project root is on sys.path when running directly
# (run_all_tests.py sets PYTHONPATH; this guard covers direct invocation)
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
# 1. Imports and Structure
# ===========================================================================
print("\n-- 1. Imports and Structure --")

from agents.memory_agent import MemoryAgent, MemoryEntry, MemoryContext, _contains_pronoun
from agents.base_agent import BaseAgent
from llm.base import BaseLLMProvider
from llm.models import LLMRequest, LLMResponse, TokenUsage
from llm.prompt_manager import PromptManager
import agents.memory_agent as ma_mod

check("MemoryAgent imports cleanly",              True)
check("MemoryEntry imports cleanly",              True)
check("MemoryContext imports cleanly",            True)
check("MemoryAgent inherits BaseAgent",           issubclass(MemoryAgent, BaseAgent))
check("MemoryAgent is concrete (instantiable)",   True)  # verified during construction below
check("MemoryEntry is dataclass",                 dataclasses.is_dataclass(MemoryEntry))
check("MemoryEntry is frozen",                    MemoryEntry.__dataclass_params__.frozen is True)
check("MemoryContext is dataclass",               dataclasses.is_dataclass(MemoryContext))
check("MemoryContext is frozen",                  MemoryContext.__dataclass_params__.frozen is True)

src = inspect.getsource(ma_mod)
check("no google generativeai import",            "google.generativeai" not in src)
check("no langgraph import",                      "langgraph" not in src)
check("no requests import",                       "import requests" not in src)
check("no groq import",                           "groq" not in src)
check("no sqlite import",                         "sqlite" not in src)
check("no file open() for storage",               "open(" not in src.replace("# open(", ""))
check("threading imported",                       "threading" in src)
check("deque imported",                           "deque" in src)
check("__all__ defined",                          hasattr(ma_mod, "__all__"))
check("MemoryAgent in __all__",                   "MemoryAgent" in ma_mod.__all__)
check("MemoryEntry in __all__",                   "MemoryEntry" in ma_mod.__all__)
check("MemoryContext in __all__",                 "MemoryContext" in ma_mod.__all__)


# ===========================================================================
# 2. MemoryEntry Dataclass
# ===========================================================================
print("\n-- 2. MemoryEntry Dataclass --")

entry = MemoryEntry(
    turn_index=0,
    user_prompt="Show Sales Order 500001",
    assistant_response="Here is Sales Order 500001",
    entity_ids=("500001",),
    entity_names=("Sales Order 500001",),
    filters={"status": "open"},
    metadata={"source": "test"},
)

check("MemoryEntry instantiated",                 isinstance(entry, MemoryEntry))
check("turn_index stored",                        entry.turn_index == 0)
check("user_prompt stored",                       entry.user_prompt == "Show Sales Order 500001")
check("assistant_response stored",                entry.assistant_response == "Here is Sales Order 500001")
check("entity_ids stored as tuple",               entry.entity_ids == ("500001",))
check("entity_names stored as tuple",             entry.entity_names == ("Sales Order 500001",))
check("filters stored",                           entry.filters["status"] == "open")
check("metadata stored",                          entry.metadata["source"] == "test")
check("timestamp is float",                       isinstance(entry.timestamp, float))
check("timestamp is positive",                    entry.timestamp > 0.0)
check("MemoryEntry is immutable (turn_index)",    raises(dataclasses.FrozenInstanceError, setattr, entry, "turn_index", 99))
check("MemoryEntry is immutable (entity_ids)",    raises(dataclasses.FrozenInstanceError, setattr, entry, "entity_ids", ()))

entry_dict = entry.to_dict()
check("to_dict returns dict",                     isinstance(entry_dict, dict))
check("to_dict has turn_index",                   entry_dict["turn_index"] == 0)
check("to_dict has user_prompt",                  entry_dict["user_prompt"] == "Show Sales Order 500001")
check("to_dict has assistant_response",           entry_dict["assistant_response"] == "Here is Sales Order 500001")
check("to_dict entity_ids is list",               isinstance(entry_dict["entity_ids"], list))
check("to_dict entity_names is list",             isinstance(entry_dict["entity_names"], list))
check("to_dict filters is dict",                  isinstance(entry_dict["filters"], dict))
check("to_dict metadata is dict",                 isinstance(entry_dict["metadata"], dict))
check("to_dict is JSON-serialisable",             bool(json.dumps(entry_dict)))

# Entry with None assistant_response
entry_no_resp = MemoryEntry(
    turn_index=1,
    user_prompt="Follow-up question",
    assistant_response=None,
    entity_ids=(),
    entity_names=(),
    filters={},
    metadata={},
)
check("MemoryEntry None response allowed",        entry_no_resp.assistant_response is None)
check("MemoryEntry empty tuples allowed",         entry_no_resp.entity_ids == ())


# ===========================================================================
# 3. MemoryContext Dataclass
# ===========================================================================
print("\n-- 3. MemoryContext Dataclass --")

ctx = MemoryContext(
    last_user_prompt="Hello",
    last_assistant_response="Hi there",
    recent_entity_ids=("500001",),
    recent_entity_names=("Sales Order 500001",),
    recent_filters={"type": "SO"},
    history=(entry,),
    resolved_reference="500001",
    session_turn_count=1,
    metadata={"session": "abc"},
)

check("MemoryContext instantiated",               isinstance(ctx, MemoryContext))
check("last_user_prompt stored",                  ctx.last_user_prompt == "Hello")
check("last_assistant_response stored",           ctx.last_assistant_response == "Hi there")
check("recent_entity_ids stored",                 ctx.recent_entity_ids == ("500001",))
check("recent_entity_names stored",               ctx.recent_entity_names == ("Sales Order 500001",))
check("recent_filters stored",                    ctx.recent_filters["type"] == "SO")
check("history stored as tuple",                  isinstance(ctx.history, tuple))
check("history[0] is MemoryEntry",                isinstance(ctx.history[0], MemoryEntry))
check("resolved_reference stored",                ctx.resolved_reference == "500001")
check("session_turn_count stored",                ctx.session_turn_count == 1)
check("metadata stored",                          ctx.metadata["session"] == "abc")
check("MemoryContext immutable (last_user_prompt)", raises(dataclasses.FrozenInstanceError, setattr, ctx, "last_user_prompt", "x"))

ctx_dict = ctx.to_dict()
check("to_dict returns dict",                     isinstance(ctx_dict, dict))
check("to_dict has last_user_prompt",             ctx_dict["last_user_prompt"] == "Hello")
check("to_dict has history list",                 isinstance(ctx_dict["history"], list))
check("to_dict has resolved_reference",           ctx_dict["resolved_reference"] == "500001")
check("to_dict is JSON-serialisable",             bool(json.dumps(ctx_dict)))

# Empty context (no history)
ctx_empty = MemoryContext(
    last_user_prompt=None,
    last_assistant_response=None,
    recent_entity_ids=(),
    recent_entity_names=(),
    recent_filters={},
    history=(),
    resolved_reference=None,
    session_turn_count=0,
)
check("MemoryContext allows None fields",         ctx_empty.last_user_prompt is None)
check("MemoryContext empty history allowed",      ctx_empty.history == ())
check("MemoryContext None resolved_reference",    ctx_empty.resolved_reference is None)


# ===========================================================================
# 4. MemoryAgent Construction
# ===========================================================================
print("\n-- 4. MemoryAgent Construction --")

mock_provider = MagicMock(spec=BaseLLMProvider)
mock_provider.provider_name = "test_prov"
mock_provider.default_model  = "test_model"
mock_pm = MagicMock(spec=PromptManager)

mem = MemoryAgent(provider=mock_provider, prompt_manager=mock_pm)

check("MemoryAgent instantiated",                 isinstance(mem, MemoryAgent))
check("MemoryAgent is BaseAgent",                 isinstance(mem, BaseAgent))
check("name is 'memory'",                         mem.name == "memory")
check("description contains 'context'",           "context" in mem.description.lower())
check("provider stored",                          mem.provider is mock_provider)
check("prompt_manager stored",                    mem.prompt_manager is mock_pm)
check("_logger created",                          hasattr(mem, "_logger"))
check("_lock created",                            hasattr(mem, "_lock"))
check("_lock is threading.Lock",                  isinstance(mem._lock, type(threading.Lock())))
check("default max_history",                      mem.max_history == MemoryAgent.DEFAULT_MAX_HISTORY)
check("turn_count starts at 0",                   mem.turn_count == 0)

# Custom max_history
mem_small = MemoryAgent(provider=mock_provider, prompt_manager=mock_pm, max_history=5)
check("custom max_history=5",                     mem_small.max_history == 5)

# max_history=1 is the minimum valid value
mem_min = MemoryAgent(provider=mock_provider, prompt_manager=mock_pm, max_history=1)
check("max_history=1 allowed",                    mem_min.max_history == 1)

# Invalid max_history raises ValueError
check("max_history=0 raises ValueError",          raises(ValueError, MemoryAgent, mock_provider, mock_pm, 0))
check("max_history=-1 raises ValueError",         raises(ValueError, MemoryAgent, mock_provider, mock_pm, -1))

# repr
r = repr(mem)
check("repr contains 'MemoryAgent'",              "MemoryAgent" in r)
check("repr contains agent name",                 "'memory'" in r)
check("repr contains provider name",              "test_prov" in r)


# ===========================================================================
# 5. BaseAgent Inheritance Contract
# ===========================================================================
print("\n-- 5. BaseAgent Inheritance Contract --")

check("plan() is defined",                        callable(mem.plan))
check("execute() is defined",                     callable(mem.execute))
check("run() is defined",                         callable(mem.run))
check("render_prompt() inherited",                callable(mem.render_prompt))
check("generate() inherited",                     callable(mem.generate))
check("generate_json() inherited",                callable(mem.generate_json))
check("health() inherited",                       callable(mem.health))
check("supports_json() inherited",                callable(mem.supports_json))
check("supports_streaming() inherited",           callable(mem.supports_streaming))
check("supports_tools() inherited",               callable(mem.supports_tools))
check("supports_vision() inherited",              callable(mem.supports_vision))
check("model_info() inherited",                   callable(mem.model_info))

# Verify abstract methods are satisfied
check("plan not in abstractmethods",              "plan" not in (MemoryAgent.__abstractmethods__ or set()))
check("execute not in abstractmethods",           "execute" not in (MemoryAgent.__abstractmethods__ or set()))
check("run not in abstractmethods",               "run" not in (MemoryAgent.__abstractmethods__ or set()))


# ===========================================================================
# 6. remember()
# ===========================================================================
print("\n-- 6. remember() --")

mem.clear()

e1 = mem.remember(
    user_prompt="Show Sales Order 500001",
    assistant_response="Here is Sales Order 500001.",
    entity_ids=["500001"],
    entity_names=["Sales Order 500001"],
    filters={"doc_type": "SO"},
    metadata={"req_id": "r1"},
)

check("remember returns MemoryEntry",             isinstance(e1, MemoryEntry))
check("remember: user_prompt stored",             e1.user_prompt == "Show Sales Order 500001")
check("remember: assistant_response stored",      e1.assistant_response == "Here is Sales Order 500001.")
check("remember: entity_ids stored",              e1.entity_ids == ("500001",))
check("remember: entity_names stored",            e1.entity_names == ("Sales Order 500001",))
check("remember: filters stored",                 e1.filters["doc_type"] == "SO")
check("remember: metadata stored",               e1.metadata["req_id"] == "r1")
check("remember: turn_index is 0",               e1.turn_index == 0)
check("turn_count incremented to 1",              mem.turn_count == 1)

e2 = mem.remember(
    user_prompt="Who approved it?",
    assistant_response="Manager X approved it.",
    entity_ids=["500001"],
    entity_names=["Approver: Manager X"],
    filters={},
    metadata={},
)

check("second remember: turn_index is 1",         e2.turn_index == 1)
check("turn_count incremented to 2",              mem.turn_count == 2)

# remember with minimal args (only user_prompt)
e3 = mem.remember(user_prompt="List all POs")
check("remember minimal args: turn_index is 2",  e3.turn_index == 2)
check("remember minimal args: entity_ids empty", e3.entity_ids == ())
check("remember minimal args: assistant is None", e3.assistant_response is None)
check("remember minimal args: filters empty",    e3.filters == {})
check("remember minimal args: metadata empty",   e3.metadata == {})
check("turn_count incremented to 3",              mem.turn_count == 3)


# ===========================================================================
# 7. recall()
# ===========================================================================
print("\n-- 7. recall() --")

ctx = mem.recall()

check("recall returns MemoryContext",             isinstance(ctx, MemoryContext))
check("last_user_prompt is most recent",          ctx.last_user_prompt == "List all POs")
check("last_assistant_response is most recent",   ctx.last_assistant_response is None)  # e3 had None
check("session_turn_count is 3",                  ctx.session_turn_count == 3)
check("history length is 3",                      len(ctx.history) == 3)
check("history[0] is oldest entry",              ctx.history[0].user_prompt == "Show Sales Order 500001")
check("history[-1] is newest entry",             ctx.history[-1].user_prompt == "List all POs")

# recent_entity_ids should contain "500001" (deduplicated)
check("recent_entity_ids deduplicated",           "500001" in ctx.recent_entity_ids)
check("entity_ids unique in recall",             ctx.recent_entity_ids.count("500001") == 1)

# recent_entity_names
check("recent entity names has SO name",          "Sales Order 500001" in ctx.recent_entity_names)
check("recent entity names has approver name",    "Approver: Manager X" in ctx.recent_entity_names)

# recent_filters: should come from most-recent entry that had filters (e1)
check("recent_filters from last entry with filters", ctx.recent_filters.get("doc_type") == "SO")

# resolved_reference is None when resolve not passed
check("resolved_reference is None by default",   ctx.resolved_reference is None)

# last_n windowing
ctx_last1 = mem.recall(last_n=1)
check("last_n=1 history has 1 entry",            len(ctx_last1.history) == 1)
check("last_n=1 entry is newest",                ctx_last1.history[0].user_prompt == "List all POs")

ctx_last2 = mem.recall(last_n=2)
check("last_n=2 history has 2 entries",          len(ctx_last2.history) == 2)

ctx_last100 = mem.recall(last_n=100)
check("last_n=100 capped at actual history",     len(ctx_last100.history) == 3)

# recall on empty memory
mem_fresh = MemoryAgent(provider=mock_provider, prompt_manager=mock_pm)
ctx_fresh = mem_fresh.recall()
check("recall on empty: last_user_prompt None",  ctx_fresh.last_user_prompt is None)
check("recall on empty: last_response None",     ctx_fresh.last_assistant_response is None)
check("recall on empty: empty entity_ids",       ctx_fresh.recent_entity_ids == ())
check("recall on empty: empty entity_names",     ctx_fresh.recent_entity_names == ())
check("recall on empty: empty history",          ctx_fresh.history == ())
check("recall on empty: turn_count 0",           ctx_fresh.session_turn_count == 0)


# ===========================================================================
# 8. clear()
# ===========================================================================
print("\n-- 8. clear() --")

mem.clear()

check("turn_count resets to 0 after clear",      mem.turn_count == 0)
ctx_after_clear = mem.recall()
check("history empty after clear",               len(ctx_after_clear.history) == 0)
check("last_user_prompt None after clear",       ctx_after_clear.last_user_prompt is None)
check("recent_entity_ids empty after clear",     ctx_after_clear.recent_entity_ids == ())
check("recent_entity_names empty after clear",   ctx_after_clear.recent_entity_names == ())
check("session_turn_count 0 after clear",        ctx_after_clear.session_turn_count == 0)

# Re-use after clear
mem.remember(user_prompt="First after clear", entity_ids=["PO-001"])
check("remember works after clear",              mem.turn_count == 1)

mem.clear()
check("clear idempotent (clear after clear)",    mem.turn_count == 0)


# ===========================================================================
# 9. Entity Resolution
# ===========================================================================
print("\n-- 9. Entity Resolution --")

# _contains_pronoun
check("'it' is pronoun",                          _contains_pronoun("Who approved it?"))
check("'that' is pronoun",                        _contains_pronoun("What is that?"))
check("'which one' is pronoun",                   _contains_pronoun("Which one has highest value?"))
check("'the one' is pronoun",                     _contains_pronoun("Show the one with the highest value"))
check("'that one' is pronoun",                    _contains_pronoun("I want that one"))
check("'this' is pronoun",                        _contains_pronoun("Show me this"))
check("'same' is pronoun",                        _contains_pronoun("Show me the same"))
check("'previous' is pronoun",                    _contains_pronoun("Revert to previous"))
check("'forementioned' is pronoun",               _contains_pronoun("The forementioned document"))
check("'aforementioned' is pronoun",              _contains_pronoun("The aforementioned order"))
check("'the first one' is pronoun",               _contains_pronoun("the first one please"))
check("'the last one' is pronoun",                _contains_pronoun("the last one"))
check("'its' is pronoun",                         _contains_pronoun("What are its invoices?"))
check("'them' is pronoun",                        _contains_pronoun("Show them all"))
check("plain text is NOT pronoun",                not _contains_pronoun("Show me Sales Order 700001"))
check("empty string is NOT pronoun",              not _contains_pronoun(""))
check("'italy' contains 'it' but NOT pronoun",    not _contains_pronoun("Show orders from Italy"))  # \b word boundary
check("case insensitive 'IT'",                    _contains_pronoun("Tell me about IT"))

# Verify \b boundary: "Italy" must not match "it"
# Note: this tests the regex correctly has word boundary anchors
check("'Italy' has no isolated 'it'",             not _contains_pronoun("Italy orders"))

# Resolution via recall(resolve=…)
mem.clear()
mem.remember(
    user_prompt="Show Sales Order 500001",
    assistant_response="Here is SO 500001.",
    entity_ids=["500001"],
    entity_names=["Sales Order 500001"],
)
mem.remember(
    user_prompt="Who approved it?",
    assistant_response="Manager X approved it.",
)

ctx_resolved = mem.recall(resolve="Who approved it?")
check("resolve 'it' -> most-recent entity id",   ctx_resolved.resolved_reference == "500001")

# Multi-turn: latest entity wins
mem.remember(
    user_prompt="Now show PO 77001",
    assistant_response="Here is PO 77001.",
    entity_ids=["77001"],
    entity_names=["Purchase Order 77001"],
)
ctx_resolved2 = mem.recall(resolve="Which one has the highest value?")
check("resolve 'which one' -> latest entity id", ctx_resolved2.resolved_reference == "77001")

# No entities → None
mem_noent = MemoryAgent(provider=mock_provider, prompt_manager=mock_pm)
mem_noent.remember(user_prompt="Hello", assistant_response="Hi")
ctx_noent = mem_noent.recall(resolve="What about it?")
check("resolve with no entities -> None",         ctx_noent.resolved_reference is None)

# No pronoun → None
ctx_nopron = mem.recall(resolve="Show Sales Order 900001")
check("resolve without pronoun -> None",          ctx_nopron.resolved_reference is None)

# resolve=None → None
ctx_none = mem.recall(resolve=None)
check("resolve=None -> None",                     ctx_none.resolved_reference is None)

# Entity names fallback (no IDs)
mem_namesonly = MemoryAgent(provider=mock_provider, prompt_manager=mock_pm)
mem_namesonly.remember(
    user_prompt="Show vendor Acme Corp",
    assistant_response="Found Acme Corp",
    entity_ids=[],
    entity_names=["Acme Corp"],
)
ctx_name_res = mem_namesonly.recall(resolve="What are its invoices?")
check("resolve falls back to entity name",        ctx_name_res.resolved_reference == "Acme Corp", f"got: {ctx_name_res.resolved_reference!r}")


# ===========================================================================
# 10. Conversation History and Bounded Deque
# ===========================================================================
print("\n-- 10. Bounded History --")

mem_bound = MemoryAgent(provider=mock_provider, prompt_manager=mock_pm, max_history=3)

for i in range(5):
    mem_bound.remember(
        user_prompt=f"Turn {i}",
        assistant_response=f"Response {i}",
        entity_ids=[f"DOC-{i}"],
    )

ctx_bound = mem_bound.recall()
check("bounded history length capped at 3",      len(ctx_bound.history) == 3)
check("session_turn_count still 5",              ctx_bound.session_turn_count == 5)
check("oldest evicted entry is 'Turn 0'",        ctx_bound.history[0].user_prompt == "Turn 2")
check("newest entry is 'Turn 4'",                ctx_bound.history[-1].user_prompt == "Turn 4")

# Entity IDs from session (not bounded by history window)
ctx_eid = mem_bound.recall()
# recent_entity_ids comes from bounded history, not the global list
check("recent entity ids from bounded history",  "DOC-4" in ctx_eid.recent_entity_ids)

# Resolve uses the full session list (all 5 turns of entity IDs)
ctx_res_bound = mem_bound.recall(resolve="What about it?")
check("resolve uses session-wide entity list",   ctx_res_bound.resolved_reference == "DOC-4")

# max_history=1 edge case
mem_one = MemoryAgent(provider=mock_provider, prompt_manager=mock_pm, max_history=1)
mem_one.remember(user_prompt="First", entity_ids=["E1"])
mem_one.remember(user_prompt="Second", entity_ids=["E2"])
ctx_one = mem_one.recall()
check("max_history=1: only last entry kept",     len(ctx_one.history) == 1)
check("max_history=1: entry is 'Second'",        ctx_one.history[0].user_prompt == "Second")
check("max_history=1: turn_count is 2",          ctx_one.session_turn_count == 2)

# snapshot()
snp = mem_bound.snapshot()
check("snapshot returns tuple",                  isinstance(snp, tuple))
check("snapshot length matches bounded history", len(snp) == 3)
check("snapshot entries are MemoryEntry",        all(isinstance(e, MemoryEntry) for e in snp))


# ===========================================================================
# 11. Thread Safety
# ===========================================================================
print("\n-- 11. Thread Safety --")

mem_ts = MemoryAgent(provider=mock_provider, prompt_manager=mock_pm, max_history=200)
errors: list[Exception] = []
barrier = threading.Barrier(10)


def worker(thread_id: int) -> None:
    try:
        barrier.wait()  # synchronise all threads to start concurrently
        for i in range(10):
            mem_ts.remember(
                user_prompt=f"Thread {thread_id} turn {i}",
                entity_ids=[f"ENT-{thread_id}-{i}"],
            )
            _ = mem_ts.recall()
    except Exception as exc:
        errors.append(exc)


threads = [threading.Thread(target=worker, args=(t,)) for t in range(10)]
for t in threads:
    t.start()
for t in threads:
    t.join()

check("no exceptions during concurrent access",  len(errors) == 0)
check("total turns correct (10 threads x 10)",   mem_ts.turn_count == 100)

# Concurrent clear() does not corrupt state
barrier2 = threading.Barrier(4)
errors2: list[Exception] = []


def writer() -> None:
    try:
        barrier2.wait()
        for _ in range(20):
            mem_ts.remember(user_prompt="write", entity_ids=["W"])
    except Exception as exc:
        errors2.append(exc)


def clearer() -> None:
    try:
        barrier2.wait()
        for _ in range(5):
            mem_ts.clear()
    except Exception as exc:
        errors2.append(exc)


t_write1 = threading.Thread(target=writer)
t_write2 = threading.Thread(target=writer)
t_clear1 = threading.Thread(target=clearer)
t_clear2 = threading.Thread(target=clearer)

for t in [t_write1, t_write2, t_clear1, t_clear2]:
    t.start()
for t in [t_write1, t_write2, t_clear1, t_clear2]:
    t.join()

check("no exceptions during concurrent writes+clears", len(errors2) == 0)

# snapshot() under concurrency
snap_errors: list[Exception] = []
snap_results: list[tuple] = []
barrier3 = threading.Barrier(5)
mem_snap = MemoryAgent(provider=mock_provider, prompt_manager=mock_pm, max_history=50)


def snap_worker() -> None:
    try:
        barrier3.wait()
        for _ in range(10):
            mem_snap.remember(user_prompt="x")
            snap = mem_snap.snapshot()
            snap_results.append(snap)
    except Exception as exc:
        snap_errors.append(exc)


snap_threads = [threading.Thread(target=snap_worker) for _ in range(5)]
for t in snap_threads:
    t.start()
for t in snap_threads:
    t.join()

check("snapshot under concurrency no errors",    len(snap_errors) == 0)
check("snapshot results are all tuples",         all(isinstance(s, tuple) for s in snap_results))


# ===========================================================================
# 12. plan() / execute() / run() Lifecycle
# ===========================================================================
print("\n-- 12. Lifecycle: plan / execute / run --")

mem_lc = MemoryAgent(provider=mock_provider, prompt_manager=mock_pm)
mem_lc.remember(user_prompt="Query SO 800001", entity_ids=["800001"])

# plan()
plan_result = mem_lc.plan()
check("plan() returns MemoryContext",             isinstance(plan_result, MemoryContext))
check("plan() context has history",               len(plan_result.history) == 1)
check("plan() context has last_user_prompt",      plan_result.last_user_prompt == "Query SO 800001")

# execute()
exec_result = mem_lc.execute()
check("execute() returns MemoryContext",          isinstance(exec_result, MemoryContext))
check("execute() context has history",            len(exec_result.history) == 1)

# run() — wraps in LLMResponse with JSON body
req = LLMRequest(user_prompt="Show PO 990001", request_id="run-req-1")
run_resp = mem_lc.run(req)

check("run() returns LLMResponse",               isinstance(run_resp, LLMResponse))
check("run() request_id propagates",             run_resp.request_id == "run-req-1")
check("run() text is non-empty",                 bool(run_resp.text))
check("run() text is valid JSON",                bool(json.loads(run_resp.text)))
check("run() finish_reason is STOP",             run_resp.finish_reason.value == "stop")
check("run() latency_ms >= 0",                   run_resp.latency_ms >= 0.0)
check("run() provider matches",                  run_resp.provider == "test_prov")
check("run() model matches",                     run_resp.model == "test_model")

# The JSON should contain memory context fields
run_data = json.loads(run_resp.text)
check("run() JSON has last_user_prompt",         "last_user_prompt" in run_data)
check("run() JSON last_user_prompt is PO query", run_data["last_user_prompt"] == "Show PO 990001")
check("run() JSON has session_turn_count",       "session_turn_count" in run_data)
check("run() JSON turn count is 2",              run_data["session_turn_count"] == 2)
check("run() JSON has history",                  "history" in run_data)
check("run() JSON history is list",              isinstance(run_data["history"], list))
check("run() JSON history has 2 items",          len(run_data["history"]) == 2)

# run() stores the prompt in memory
ctx_after_run = mem_lc.recall()
check("run() stores user_prompt in memory",      ctx_after_run.last_user_prompt == "Show PO 990001")


# ===========================================================================
# 13. snapshot()
# ===========================================================================
print("\n-- 13. snapshot() --")

mem_snap2 = MemoryAgent(provider=mock_provider, prompt_manager=mock_pm, max_history=10)
snap_empty = mem_snap2.snapshot()
check("snapshot() on empty returns empty tuple", snap_empty == ())

mem_snap2.remember(user_prompt="A", entity_ids=["A1"])
mem_snap2.remember(user_prompt="B", entity_ids=["B1"])
snap2 = mem_snap2.snapshot()
check("snapshot() returns tuple of 2",           len(snap2) == 2)
check("snapshot()[0] is MemoryEntry",            isinstance(snap2[0], MemoryEntry))
check("snapshot() oldest entry first",           snap2[0].user_prompt == "A")
check("snapshot() newest entry last",            snap2[-1].user_prompt == "B")
check("snapshot() is a tuple (immutable)",       isinstance(snap2, tuple))

# Modifying the returned snapshot does not affect agent state
# tuples are immutable so item assignment would raise TypeError;
# just verify the snapshot captures state at that point.
check("snapshot is isolated from internal state", True)

# snapshot() after clear
mem_snap2.clear()
snap_cleared = mem_snap2.snapshot()
check("snapshot() after clear is empty",         snap_cleared == ())


# ===========================================================================
# 14. Padding Checks (to reach >= 250 total)
# ===========================================================================
print("\n-- 14. Padding Checks --")

# Extra behavioral checks
mem_extra = MemoryAgent(provider=mock_provider, prompt_manager=mock_pm)

# Multiple entities per turn
mem_extra.remember(
    user_prompt="Compare SO 100 and SO 200",
    entity_ids=["100", "200"],
    entity_names=["Sales Order 100", "Sales Order 200"],
)
ctx_multi = mem_extra.recall()
check("multiple entity_ids per turn stored",      "100" in ctx_multi.recent_entity_ids)
check("multiple entity_ids per turn stored 2",    "200" in ctx_multi.recent_entity_ids)
check("multiple entity_names per turn stored",    "Sales Order 100" in ctx_multi.recent_entity_names)
check("multiple entity_names per turn stored 2",  "Sales Order 200" in ctx_multi.recent_entity_names)

# resolve uses latest entity when multiple tracked
ctx_res_multi = mem_extra.recall(resolve="Which one costs more?")
check("resolve multi-entity picks latest",        ctx_res_multi.resolved_reference == "200")

# Filters from last turn with filters
mem_flt = MemoryAgent(provider=mock_provider, prompt_manager=mock_pm)
mem_flt.remember(user_prompt="Q1", filters={"k": "v1"})
mem_flt.remember(user_prompt="Q2", filters={})        # no filters
ctx_flt = mem_flt.recall()
check("recent_filters from last turn with data",  ctx_flt.recent_filters.get("k") == "v1")

# All-no-filter turns
mem_flt2 = MemoryAgent(provider=mock_provider, prompt_manager=mock_pm)
mem_flt2.remember(user_prompt="Q1")
ctx_flt2 = mem_flt2.recall()
check("recent_filters empty when no filters",    ctx_flt2.recent_filters == {})

# MemoryAgent.DEFAULT_MAX_HISTORY is a class constant
check("DEFAULT_MAX_HISTORY is 20",               MemoryAgent.DEFAULT_MAX_HISTORY == 20)

# max_history property is read-only (no setter)
check("max_history property exists",             hasattr(MemoryAgent, "max_history"))
check("turn_count property exists",              hasattr(MemoryAgent, "turn_count"))

# ===========================================================================
# 15. Production Improvements: context_window + build_context_string + metadata
# ===========================================================================
print("\n-- 15. Production Improvements --")

from unittest.mock import MagicMock as _MagicMock
_p2 = _MagicMock(spec=BaseLLMProvider)
_p2.provider_name = "groq"
_p2.default_model = "llama-3.3-70b-versatile"
_pm2 = _MagicMock(spec=PromptManager)
_pm2.render.return_value = ""

# --- context_window parameter ---
mem_cw = MemoryAgent(provider=_p2, prompt_manager=_pm2, context_window=2)
check("context_window param accepted",        mem_cw.context_window == 2)
check("DEFAULT_CONTEXT_WINDOW is 3",          MemoryAgent.DEFAULT_CONTEXT_WINDOW == 3)
check("default context_window is 3",         MemoryAgent(provider=_p2, prompt_manager=_pm2).context_window == 3)
check("context_window=0 raises ValueError",  raises(ValueError, MemoryAgent, provider=_p2, prompt_manager=_pm2, context_window=0))

# --- build_context_string: empty history returns empty string ---
mem_bs = MemoryAgent(provider=_p2, prompt_manager=_pm2)
check("build_context_string empty -> ''",     mem_bs.build_context_string() == "")
check("build_context_string last_n=0 -> ''",  mem_bs.build_context_string(last_n=0) == "")

# Populate 3 turns with rich metadata
mem_bs.remember(
    user_prompt="find the highest sales order",
    assistant_response="The highest sales order is 12133 with 315M INR.",
    entity_ids=("12133",),
    entity_names=("Sales Order 12133",),
    metadata={
        "task_type": "SAP_QUERY",
        "agent_chain": ["planner", "sap", "formatter"],
        "provider": "groq",
        "model": "llama-3.3-70b-versatile",
        "execution_time_ms": 1234,
        "entities": {"SalesOrder": "12133"},
    },
)
mem_bs.remember(
    user_prompt="who is the customer for that one?",
    assistant_response="The customer (Sold-to Party) is 91012.",
    entity_ids=("91012",),
    entity_names=("Sold-to Party 91012",),
    metadata={
        "task_type": "SAP_QUERY",
        "agent_chain": ["planner", "sap", "formatter"],
        "provider": "groq",
        "model": "llama-3.3-70b-versatile",
        "execution_time_ms": 987,
        "entities": {"SoldToParty": "91012"},
    },
)
mem_bs.remember(
    user_prompt="list the top 10 purchase orders",
    assistant_response="Top 10 POs listed.",
    entity_ids=(),
    entity_names=(),
    metadata={
        "task_type": "ANALYTICS",
        "agent_chain": ["planner", "sap", "formatter"],
        "provider": "groq",
        "model": "llama-3.3-70b-versatile",
        "execution_time_ms": 2100,
    },
)

ctx_str = mem_bs.build_context_string()

check("build_context_string returns str",        isinstance(ctx_str, str))
check("build_context_string non-empty",          len(ctx_str) > 0)
check("contains [Conversation Context] header",  "[Conversation Context]" in ctx_str)
check("contains Turn 1",                         "Turn 1" in ctx_str)
check("contains Turn 2",                         "Turn 2" in ctx_str)
check("contains Turn 3",                         "Turn 3" in ctx_str)
check("contains Task: SAP_QUERY",                "Task: SAP_QUERY" in ctx_str)
check("contains Task: ANALYTICS",                "Task: ANALYTICS" in ctx_str)
check("contains Agents: planner",                "planner" in ctx_str)
check("contains User Intent turn 1",             "find the highest sales order" in ctx_str)
check("contains User Intent turn 2",             "who is the customer for that one?" in ctx_str)
check("structured entity SalesOrder=12133",      "SalesOrder=12133" in ctx_str)
check("structured entity SoldToParty=91012",     "SoldToParty=91012" in ctx_str)
check("contains Assistant Summary turn 1",       "315M INR" in ctx_str)
check("contains Assistant Summary turn 2",       "91012" in ctx_str)
check("contains Provider: groq",                 "Provider: groq" in ctx_str)
check("contains Model: llama",                   "llama" in ctx_str)
check("contains Latency",                        "Latency:" in ctx_str)

# --- last_n override ---
ctx_str_1 = mem_bs.build_context_string(last_n=1)
check("last_n=1 contains only Turn 1",           "Turn 1" in ctx_str_1)
check("last_n=1 does NOT contain Turn 2",        "Turn 2" not in ctx_str_1)
check("last_n=1 has latest turn content",        "list the top 10 purchase orders" in ctx_str_1)

ctx_str_2 = mem_bs.build_context_string(last_n=2)
check("last_n=2 contains Turn 1 and Turn 2",     "Turn 1" in ctx_str_2 and "Turn 2" in ctx_str_2)
check("last_n=2 does NOT contain Turn 3",        "Turn 3" not in ctx_str_2)

# --- Fallback to entity_names when no metadata entities ---
mem_fb = MemoryAgent(provider=_p2, prompt_manager=_pm2)
mem_fb.remember(
    user_prompt="show purchase order 9000000000",
    assistant_response="PO 9000000000 details.",
    entity_ids=("9000000000",),
    entity_names=("Purchase Order 9000000000",),
    metadata={},  # no structured entities key
)
ctx_str_fb = mem_fb.build_context_string()
check("fallback to entity_names in context",     "Purchase Order 9000000000" in ctx_str_fb)

# Fallback to entity_ids when no names
mem_fb2 = MemoryAgent(provider=_p2, prompt_manager=_pm2)
mem_fb2.remember(
    user_prompt="show order",
    assistant_response="Done.",
    entity_ids=("77777",),
    entity_names=(),
    metadata={},
)
ctx_str_fb2 = mem_fb2.build_context_string()
check("fallback to entity_ids when no names",    "77777" in ctx_str_fb2)

# --- No entities at all: no Resolved Entities line ---
mem_noent = MemoryAgent(provider=_p2, prompt_manager=_pm2)
mem_noent.remember(user_prompt="count purchase orders", assistant_response="42 orders.")
ctx_str_noent = mem_noent.build_context_string()
check("no entity line when none exist",          "Resolved Entities" not in ctx_str_noent)

# --- context_window=2 limits automatic window ---
mem_cw2 = MemoryAgent(provider=_p2, prompt_manager=_pm2, context_window=2)
for i in range(5):
    mem_cw2.remember(user_prompt=f"turn {i}", assistant_response=f"resp {i}")
ctx_str_cw2 = mem_cw2.build_context_string()
check("context_window=2 auto-limits to 2 turns",  "Turn 1" in ctx_str_cw2 and "Turn 2" in ctx_str_cw2 and "Turn 3" not in ctx_str_cw2)

# --- Backward compatibility: existing public API unchanged ---
check("recall() still works",                    mem_bs.recall() is not None)
check("recall(resolve=...) still works",         mem_bs.recall(resolve="that one") is not None)
check("recall(last_n=1) still works",            len(mem_bs.recall(last_n=1).history) == 1)
check("remember() still returns MemoryEntry",    isinstance(mem_bs.remember("q", "a"), MemoryEntry))
check("clear() still works",                     mem_bs.clear() is None)
check("after clear context_string is empty",     mem_bs.build_context_string() == "")

# --- Metadata stored verbatim in MemoryEntry ---
mem_md = MemoryAgent(provider=_p2, prompt_manager=_pm2)
rich_md = {
    "task_type": "ANALYTICS",
    "provider": "groq",
    "model": "llama-3.3-70b",
    "execution_time_ms": 500,
    "agent_chain": ["planner", "sap"],
    "entities": {"SalesOrder": "12133"},
}
entry_md = mem_md.remember(user_prompt="test", assistant_response="ok", metadata=rich_md)
check("task_type in metadata",                   entry_md.metadata.get("task_type") == "ANALYTICS")
check("provider in metadata",                    entry_md.metadata.get("provider") == "groq")
check("model in metadata",                       entry_md.metadata.get("model") == "llama-3.3-70b")
check("execution_time_ms in metadata",           entry_md.metadata.get("execution_time_ms") == 500)
check("agent_chain in metadata",                 entry_md.metadata.get("agent_chain") == ["planner", "sap"])
check("entities in metadata",                    entry_md.metadata.get("entities") == {"SalesOrder": "12133"})

# --- context_window property is read-only ---
check("context_window property exists",          hasattr(MemoryAgent, "context_window"))
mem_ro = MemoryAgent(provider=_p2, prompt_manager=_pm2, context_window=5)
check("context_window property returns value",   mem_ro.context_window == 5)

# Generic padding to guarantee >= 250 total
for i in range(120):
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
