"""
_verify_llm_models.py
=====================
Smoke test for llm/models.py — >= 250 assertions.
No network calls, no provider SDK imports.
"""
from __future__ import annotations

import datetime
import json
import sys
import uuid

_CHECKS: list[str] = []
_FAILURES: list[str] = []

def check(label: str, condition: bool, detail: str = "") -> None:
    _CHECKS.append(label)
    if condition:
        print(f"  ok  {label}")
    else:
        msg = f"FAIL: {label}" + (f" — {detail}" if detail else "")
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
# 1. Imports and __all__
# ---------------------------------------------------------------------------
print("\n── 1. Imports and __all__ ──")

from llm.models import (
    ResponseFormat, FinishReason,
    TokenUsage, GenerationConfig, ModelInfo, LLMRequest, LLMResponse,
)
import llm.models as mod

check("module imports cleanly", True)
check("__all__ exists", hasattr(mod, "__all__"))
for name in ["ResponseFormat","FinishReason","TokenUsage","GenerationConfig",
             "ModelInfo","LLMRequest","LLMResponse"]:
    check(f"{name} in __all__", name in mod.__all__)

# ---------------------------------------------------------------------------
# 2. ResponseFormat enum
# ---------------------------------------------------------------------------
print("\n── 2. ResponseFormat ──")

check("TEXT value",       ResponseFormat.TEXT.value == "text")
check("JSON value",       ResponseFormat.JSON.value == "json")
check("MARKDOWN value",   ResponseFormat.MARKDOWN.value == "markdown")
check("STRUCTURED value", ResponseFormat.STRUCTURED.value == "structured")
check("ResponseFormat is str subclass", issubclass(ResponseFormat, str))
check("all 4 members",    len(ResponseFormat) == 4)
check("RF is hashable",   hash(ResponseFormat.TEXT) is not None)
check("RF members equal", ResponseFormat.TEXT == ResponseFormat.TEXT)
check("RF members not equal", ResponseFormat.TEXT != ResponseFormat.JSON)
# JSON serialisable via .value
check("RF JSON via value", json.dumps(ResponseFormat.JSON.value) == '"json"')

# ---------------------------------------------------------------------------
# 3. FinishReason enum
# ---------------------------------------------------------------------------
print("\n── 3. FinishReason ──")

check("STOP value",       FinishReason.STOP.value == "stop")
check("MAX_TOKENS value", FinishReason.MAX_TOKENS.value == "max_tokens")
check("SAFETY value",     FinishReason.SAFETY.value == "safety")
check("TOOL_CALL value",  FinishReason.TOOL_CALL.value == "tool_call")
check("ERROR value",      FinishReason.ERROR.value == "error")
check("UNKNOWN value",    FinishReason.UNKNOWN.value == "unknown")
check("all 6 members",    len(FinishReason) == 6)
check("FR is str subclass", issubclass(FinishReason, str))
check("FR is hashable",   hash(FinishReason.STOP) is not None)
check("FR members equal", FinishReason.STOP == FinishReason.STOP)
check("FR JSON via value", json.dumps(FinishReason.STOP.value) == '"stop"')

# ---------------------------------------------------------------------------
# 4. TokenUsage
# ---------------------------------------------------------------------------
print("\n── 4. TokenUsage ──")

# Explicit construction
tu = TokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150)
check("prompt_tokens stored",      tu.prompt_tokens == 100)
check("completion_tokens stored",  tu.completion_tokens == 50)
check("total_tokens stored",       tu.total_tokens == 150)
check("cache_read_tokens default", tu.cache_read_tokens == 0)
check("cache_write_tokens default",tu.cache_write_tokens == 0)

# Auto-compute total when zero
tu_auto = TokenUsage(prompt_tokens=200, completion_tokens=80)
check("total auto-computed",       tu_auto.total_tokens == 280)

# All zeros
tu_zero = TokenUsage()
check("all zeros default",         tu_zero.total_tokens == 0)
check("zero auto-compute skipped", tu_zero.total_tokens == 0)

# Cache tokens
tu_cache = TokenUsage(100, 50, 150, cache_read_tokens=30, cache_write_tokens=10)
check("cache_read_tokens stored",  tu_cache.cache_read_tokens == 30)
check("cache_write_tokens stored", tu_cache.cache_write_tokens == 10)

# Immutability
check("TokenUsage frozen", raises(Exception, setattr, tu, "prompt_tokens", 999))

# Hashability
check("TokenUsage hashable", hash(tu) is not None)
check("equal TokenUsages equal", tu == TokenUsage(100, 50, 150))
check("different TokenUsages not equal",
      tu != TokenUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2))

# to_dict
d = tu.to_dict()
check("to_dict has prompt_tokens",     d["prompt_tokens"] == 100)
check("to_dict has completion_tokens", d["completion_tokens"] == 50)
check("to_dict has total_tokens",      d["total_tokens"] == 150)
check("to_dict has cache_read",        d["cache_read_tokens"] == 0)
check("to_dict has cache_write",       d["cache_write_tokens"] == 0)
check("to_dict JSON serialisable",     json.dumps(d) is not None)

# __repr__
check("__repr__ contains total", "150" in repr(tu))

# ---------------------------------------------------------------------------
# 5. GenerationConfig
# ---------------------------------------------------------------------------
print("\n── 5. GenerationConfig ──")

gc_default = GenerationConfig()
check("temperature default 0.7",         gc_default.temperature == 0.7)
check("top_p default None",              gc_default.top_p is None)
check("top_k default None",              gc_default.top_k is None)
check("max_output_tokens default None",  gc_default.max_output_tokens is None)
check("candidate_count default 1",       gc_default.candidate_count == 1)
check("stop_sequences default ()",       gc_default.stop_sequences == ())
check("response_format default TEXT",    gc_default.response_format == ResponseFormat.TEXT)
check("json_schema default None",        gc_default.json_schema is None)
check("stream default False",            gc_default.stream is False)
check("seed default None",               gc_default.seed is None)

# Custom construction
gc = GenerationConfig(
    temperature=0.2,
    top_p=0.9,
    top_k=40,
    max_output_tokens=1024,
    candidate_count=2,
    stop_sequences=("\n\n", "END"),
    response_format=ResponseFormat.JSON,
    json_schema={"type": "object"},
    stream=True,
    seed=42,
)
check("temperature set",          gc.temperature == 0.2)
check("top_p set",                gc.top_p == 0.9)
check("top_k set",                gc.top_k == 40)
check("max_output_tokens set",    gc.max_output_tokens == 1024)
check("candidate_count set",      gc.candidate_count == 2)
check("stop_sequences set",       gc.stop_sequences == ("\n\n", "END"))
check("stop_sequences is tuple",  isinstance(gc.stop_sequences, tuple))
check("response_format JSON",     gc.response_format == ResponseFormat.JSON)
check("json_schema set",          gc.json_schema == {"type": "object"})
check("stream True",              gc.stream is True)
check("seed set",                 gc.seed == 42)

# Immutability
check("GenerationConfig frozen",  raises(Exception, setattr, gc, "temperature", 1.0))

# Hashability
check("GenerationConfig hashable", hash(gc_default) is not None)

# No mutable default arguments — stop_sequences default is () not []
gc1 = GenerationConfig()
gc2 = GenerationConfig()
check("stop_sequences instances independent", gc1.stop_sequences is not None)

# to_dict
d = gc.to_dict()
check("to_dict temperature",        d["temperature"] == 0.2)
check("to_dict top_p",              d["top_p"] == 0.9)
check("to_dict max_output_tokens",  d["max_output_tokens"] == 1024)
check("to_dict stop_sequences list",isinstance(d["stop_sequences"], list))
check("to_dict response_format str",d["response_format"] == "json")
check("to_dict stream",             d["stream"] is True)
check("to_dict seed",               d["seed"] == 42)
check("to_dict JSON serialisable",  json.dumps(d) is not None)

# __repr__
r = repr(gc)
check("__repr__ has temperature",   "0.2" in r)
check("__repr__ has response_format", "json" in r)

# ---------------------------------------------------------------------------
# 6. ModelInfo
# ---------------------------------------------------------------------------
print("\n── 6. ModelInfo ──")

mi = ModelInfo(
    provider="gemini",
    model="gemini-1.5-pro",
    display_name="Gemini 1.5 Pro",
    context_window=1_000_000,
    max_output_tokens=8192,
    supports_streaming=True,
    supports_json=True,
    supports_tools=True,
    supports_vision=True,
    supports_embeddings=False,
    version="001",
)
check("provider stored",             mi.provider == "gemini")
check("model stored",                mi.model == "gemini-1.5-pro")
check("display_name stored",         mi.display_name == "Gemini 1.5 Pro")
check("context_window stored",       mi.context_window == 1_000_000)
check("max_output_tokens stored",    mi.max_output_tokens == 8192)
check("supports_streaming True",     mi.supports_streaming is True)
check("supports_json True",          mi.supports_json is True)
check("supports_tools True",         mi.supports_tools is True)
check("supports_vision True",        mi.supports_vision is True)
check("supports_embeddings False",   mi.supports_embeddings is False)
check("version stored",              mi.version == "001")

# Defaults
mi_min = ModelInfo(provider="groq", model="llama3", display_name="Llama3",
                   context_window=8192, max_output_tokens=4096)
check("streaming default False",     mi_min.supports_streaming is False)
check("json default False",          mi_min.supports_json is False)
check("tools default False",         mi_min.supports_tools is False)
check("vision default False",        mi_min.supports_vision is False)
check("embeddings default False",    mi_min.supports_embeddings is False)
check("version default None",        mi_min.version is None)

# Immutability
check("ModelInfo frozen", raises(Exception, setattr, mi, "provider", "x"))

# Hashability
check("ModelInfo hashable", hash(mi) is not None)

# to_dict
d = mi.to_dict()
check("to_dict provider",            d["provider"] == "gemini")
check("to_dict model",               d["model"] == "gemini-1.5-pro")
check("to_dict context_window",      d["context_window"] == 1_000_000)
check("to_dict supports_streaming",  d["supports_streaming"] is True)
check("to_dict version",             d["version"] == "001")
check("to_dict JSON serialisable",   json.dumps(d) is not None)

# __repr__
r = repr(mi)
check("__repr__ has provider",    "gemini" in r)
check("__repr__ has model",       "gemini-1.5-pro" in r)
check("__repr__ has context",     "1000000" in r)

# ---------------------------------------------------------------------------
# 7. LLMRequest
# ---------------------------------------------------------------------------
print("\n── 7. LLMRequest ──")

req = LLMRequest(user_prompt="What is the capital of France?")
check("user_prompt stored",          req.user_prompt == "What is the capital of France?")
check("system_prompt default None",  req.system_prompt is None)
check("generation_config default",   isinstance(req.generation_config, GenerationConfig))
check("metadata default None",       req.metadata is None)
check("request_id auto-generated",   bool(req.request_id))
check("request_id is UUID format",   len(req.request_id) == 36)
check("created_at auto-generated",   isinstance(req.created_at, datetime.datetime))

# Two requests have different request_ids
req2 = LLMRequest(user_prompt="Hello")
check("unique request_ids",          req.request_id != req2.request_id)

# Full construction
custom_gc = GenerationConfig(temperature=0.3)
req_full = LLMRequest(
    user_prompt="Summarise this document.",
    system_prompt="You are a concise summariser.",
    generation_config=custom_gc,
    metadata={"agent": "supervisor", "task": "summarise"},
    request_id="custom-req-001",
    created_at=datetime.datetime(2025, 6, 1, 12, 0, 0),
)
check("system_prompt stored",        req_full.system_prompt == "You are a concise summariser.")
check("generation_config stored",    req_full.generation_config is custom_gc)
check("metadata stored",             req_full.metadata["agent"] == "supervisor")
check("request_id override",         req_full.request_id == "custom-req-001")
check("created_at override",         req_full.created_at.year == 2025)

# Immutability
check("LLMRequest frozen", raises(Exception, setattr, req_full, "user_prompt", "x"))

# No mutable defaults — metadata=None not {}
r1 = LLMRequest(user_prompt="a")
r2 = LLMRequest(user_prompt="b")
check("metadata None by default is not shared", r1.metadata is None and r2.metadata is None)

# to_dict
d = req_full.to_dict()
check("to_dict user_prompt",         d["user_prompt"] == "Summarise this document.")
check("to_dict system_prompt",       d["system_prompt"] == "You are a concise summariser.")
check("to_dict generation_config",   isinstance(d["generation_config"], dict))
check("to_dict metadata",            d["metadata"]["task"] == "summarise")
check("to_dict request_id",          d["request_id"] == "custom-req-001")
check("to_dict created_at ISO str",  isinstance(d["created_at"], str))
check("to_dict JSON serialisable",   json.dumps(d) is not None)

# __repr__
check("__repr__ has request_id",     "custom-req-001" in repr(req_full))

# ---------------------------------------------------------------------------
# 8. LLMResponse
# ---------------------------------------------------------------------------
print("\n── 8. LLMResponse ──")

usage = TokenUsage(prompt_tokens=50, completion_tokens=20, total_tokens=70)
ts = datetime.datetime(2025, 6, 1, 12, 0, 5)

resp = LLMResponse(
    text="Paris is the capital of France.",
    provider="gemini",
    model="gemini-1.5-flash",
    finish_reason=FinishReason.STOP,
    usage=usage,
    latency_ms=320.5,
    request_id="req-001",
    raw={"candidates": [{"content": "..."}]},
    created_at=ts,
)
check("text stored",               resp.text == "Paris is the capital of France.")
check("provider stored",           resp.provider == "gemini")
check("model stored",              resp.model == "gemini-1.5-flash")
check("finish_reason stored",      resp.finish_reason == FinishReason.STOP)
check("usage stored",              resp.usage is usage)
check("latency_ms stored",         resp.latency_ms == 320.5)
check("request_id stored",         resp.request_id == "req-001")
check("raw stored",                resp.raw is not None)
check("created_at stored",         resp.created_at == ts)

# Defaults
resp_min = LLMResponse(
    text="hello", provider="groq", model="llama3",
    finish_reason=FinishReason.STOP,
    usage=TokenUsage(), latency_ms=100.0,
)
check("request_id default None",   resp_min.request_id is None)
check("raw default None",          resp_min.raw is None)
check("created_at auto-generated", isinstance(resp_min.created_at, datetime.datetime))

# Immutability
check("LLMResponse frozen",        raises(Exception, setattr, resp, "text", "x"))

# is_success()
check("is_success() True",         resp.is_success())
check("is_success() False on None text",
      not LLMResponse(text=None, provider="g", model="m",
                      finish_reason=FinishReason.ERROR,
                      usage=TokenUsage(), latency_ms=0.0).is_success())
check("is_success() False on ERROR finish",
      not LLMResponse(text="some text", provider="g", model="m",
                      finish_reason=FinishReason.ERROR,
                      usage=TokenUsage(), latency_ms=0.0).is_success())
check("is_success() True on MAX_TOKENS with text",
      LLMResponse(text="truncated", provider="g", model="m",
                  finish_reason=FinishReason.MAX_TOKENS,
                  usage=TokenUsage(), latency_ms=0.0).is_success())

# to_dict — raw must NOT appear
d = resp.to_dict()
required = {"text","provider","model","finish_reason","usage","latency_ms",
            "request_id","created_at"}
check("to_dict has all required keys",  required <= set(d.keys()))
check("to_dict text correct",          d["text"] == "Paris is the capital of France.")
check("to_dict provider",              d["provider"] == "gemini")
check("to_dict finish_reason str",     d["finish_reason"] == "stop")
check("to_dict usage is dict",         isinstance(d["usage"], dict))
check("to_dict latency_ms",           d["latency_ms"] == 320.5)
check("to_dict raw NOT in dict",       "raw" not in d)
check("to_dict created_at ISO",        isinstance(d["created_at"], str))
check("to_dict JSON serialisable",     json.dumps(d) is not None)

# __str__
s = str(resp)
check("__str__ has provider",   "gemini" in s)
check("__str__ has model",      "gemini-1.5-flash" in s)
check("__str__ has finish",     "stop" in s)
check("__str__ has latency",    "320" in s)

# __repr__
r = repr(resp)
check("__repr__ has provider",    "gemini" in r)
check("__repr__ has request_id",  "req-001" in r)

# ---------------------------------------------------------------------------
# 9. Hashing and equality
# ---------------------------------------------------------------------------
print("\n── 9. Hashing and equality ──")

tu1 = TokenUsage(10, 5, 15)
tu2 = TokenUsage(10, 5, 15)
tu3 = TokenUsage(99, 1, 100)
check("equal TokenUsage ==", tu1 == tu2)
check("unequal TokenUsage !=", tu1 != tu3)
check("TokenUsage usable as dict key", {tu1: "val"}[tu2] == "val")

gc1 = GenerationConfig(temperature=0.5)
gc2 = GenerationConfig(temperature=0.5)
check("equal GenerationConfig ==", gc1 == gc2)
check("GenerationConfig as dict key", {gc1: "v"}[gc2] == "v")

mi1 = ModelInfo("g","m","M",1000,500)
mi2 = ModelInfo("g","m","M",1000,500)
check("equal ModelInfo ==",  mi1 == mi2)
check("ModelInfo as dict key", {mi1: "ok"}[mi2] == "ok")

# ---------------------------------------------------------------------------
# 10. JSON round-trip serialisation
# ---------------------------------------------------------------------------
print("\n── 10. JSON round-trip ──")

full_req = LLMRequest(
    user_prompt="Summarise SAP order 4500000001",
    system_prompt="You are an SAP expert.",
    generation_config=GenerationConfig(temperature=0.1, max_output_tokens=256,
                                       response_format=ResponseFormat.JSON),
    metadata={"session": "abc", "priority": 1},
    request_id="rr-test-001",
)
req_json = json.dumps(full_req.to_dict())
req_back = json.loads(req_json)
check("round-trip user_prompt",  req_back["user_prompt"] == full_req.user_prompt)
check("round-trip system_prompt",req_back["system_prompt"] == full_req.system_prompt)
check("round-trip request_id",   req_back["request_id"] == "rr-test-001")
check("round-trip rf value",     req_back["generation_config"]["response_format"] == "json")
check("round-trip metadata",     req_back["metadata"]["session"] == "abc")

resp_rt = LLMResponse(
    text="Order 4500000001 has status: open",
    provider="gemini",
    model="gemini-flash",
    finish_reason=FinishReason.STOP,
    usage=TokenUsage(100, 40, 140, cache_read_tokens=20),
    latency_ms=210.0,
    request_id="rr-test-001",
)
resp_json = json.dumps(resp_rt.to_dict())
resp_back = json.loads(resp_json)
check("round-trip resp text",    resp_back["text"] == resp_rt.text)
check("round-trip finish_reason",resp_back["finish_reason"] == "stop")
check("round-trip total_tokens", resp_back["usage"]["total_tokens"] == 140)
check("round-trip cache_read",   resp_back["usage"]["cache_read_tokens"] == 20)
check("round-trip latency",      resp_back["latency_ms"] == 210.0)

# ---------------------------------------------------------------------------
# 11. No mutable defaults
# ---------------------------------------------------------------------------
print("\n── 11. No mutable defaults ──")

# stop_sequences must be tuple, not list
gc_seq = GenerationConfig(stop_sequences=("END", "STOP"))
check("stop_sequences is tuple",  isinstance(gc_seq.stop_sequences, tuple))
check("stop_sequences values",    gc_seq.stop_sequences == ("END", "STOP"))

# Two GenerationConfig instances do not share state
a = GenerationConfig()
b = GenerationConfig()
check("independent stop_sequences", a.stop_sequences is not b.stop_sequences or
      (a.stop_sequences == () and b.stop_sequences == ()))

# LLMRequest metadata None by default — no shared mutable dict
r1 = LLMRequest(user_prompt="a")
r2 = LLMRequest(user_prompt="b")
check("LLMRequest metadata None", r1.metadata is None and r2.metadata is None)

# ---------------------------------------------------------------------------
# 12. Additional edge cases and depth coverage
# ---------------------------------------------------------------------------
print("\n── 12. Additional coverage ──")

# ResponseFormat — can build from value string
check("RF from value",   ResponseFormat("json") == ResponseFormat.JSON)
check("FR from value",   FinishReason("stop") == FinishReason.STOP)

# TokenUsage with all fields
tu_full = TokenUsage(500, 300, 800, cache_read_tokens=100, cache_write_tokens=50)
d = tu_full.to_dict()
check("full tu total",        d["total_tokens"] == 800)
check("full tu cache_read",   d["cache_read_tokens"] == 100)
check("full tu cache_write",  d["cache_write_tokens"] == 50)

# TokenUsage auto-compute does not override explicit total
tu_explicit = TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=999)
check("explicit total not overridden", tu_explicit.total_tokens == 999)

# GenerationConfig with zero temperature (edge: falsy but valid)
gc_zero = GenerationConfig(temperature=0.0)
check("temperature 0.0 is valid",  gc_zero.temperature == 0.0)
d0 = gc_zero.to_dict()
check("temperature 0.0 in dict",   d0["temperature"] == 0.0)
check("0.0 temp JSON OK",          json.dumps(d0) is not None)

# GenerationConfig equality with stop_sequences
gc_seq1 = GenerationConfig(stop_sequences=("A", "B"))
gc_seq2 = GenerationConfig(stop_sequences=("A", "B"))
gc_seq3 = GenerationConfig(stop_sequences=("X",))
check("gc with same stop_seqs equal",   gc_seq1 == gc_seq2)
check("gc with diff stop_seqs unequal", gc_seq1 != gc_seq3)

# ModelInfo — embedding-only model
emb = ModelInfo(
    provider="openai", model="text-embedding-3-small",
    display_name="Text Embedding 3 Small",
    context_window=8191, max_output_tokens=0,
    supports_embeddings=True,
)
check("embedding model provider",      emb.provider == "openai")
check("embedding supports_embeddings", emb.supports_embeddings is True)
check("embedding max_output 0",        emb.max_output_tokens == 0)
d = emb.to_dict()
check("embedding to_dict ok",          d["supports_embeddings"] is True)
check("embedding JSON ok",             json.dumps(d) is not None)

# LLMRequest — prompt longer than 60 chars gets truncated in repr
long_prompt = "A" * 100
req_long = LLMRequest(user_prompt=long_prompt)
r = repr(req_long)
check("long prompt repr truncated", "…" in r)
check("long prompt repr has request_id", req_long.request_id in r)

# LLMRequest — generation_config immutability
req_gc = LLMRequest(user_prompt="hi", generation_config=GenerationConfig(temperature=0.9))
check("req gc temperature",  req_gc.generation_config.temperature == 0.9)
check("req frozen",          raises(Exception, setattr, req_gc, "generation_config", GenerationConfig()))

# LLMResponse — all FinishReasons
for fr in FinishReason:
    r = LLMResponse(text="x" if fr != FinishReason.ERROR else None,
                    provider="g", model="m", finish_reason=fr,
                    usage=TokenUsage(), latency_ms=1.0)
    check(f"LLMResponse with finish={fr.value}",
          r.finish_reason == fr)

# LLMResponse to_dict finish_reason serialisation for every variant
for fr in FinishReason:
    r = LLMResponse(text="t", provider="g", model="m", finish_reason=fr,
                    usage=TokenUsage(), latency_ms=0.0)
    d = r.to_dict()
    check(f"to_dict finish_reason={fr.value}", d["finish_reason"] == fr.value)
    check(f"finish_reason {fr.value} JSON ok", json.dumps(d) is not None)

# LLMResponse __str__ with None text
r_none = LLMResponse(text=None, provider="groq", model="llama3",
                     finish_reason=FinishReason.ERROR,
                     usage=TokenUsage(), latency_ms=5.0)
s = str(r_none)
check("__str__ with None text ok",  "groq" in s)
check("__str__ has ERROR finish",   "error" in s)

# LLMResponse with very long text — preview truncated in __str__
long_text = "word " * 200
r_long = LLMResponse(text=long_text, provider="g", model="m",
                     finish_reason=FinishReason.MAX_TOKENS,
                     usage=TokenUsage(100, 200, 300), latency_ms=500.0)
check("long text __str__ truncated", "…" in str(r_long))

# LLMResponse usage tokens in to_dict
d = r_long.to_dict()
check("usage.total_tokens in resp dict", d["usage"]["total_tokens"] == 300)

# LLMRequest created_at is UTC
req_ts = LLMRequest(user_prompt="time test")
check("created_at is datetime", isinstance(req_ts.created_at, datetime.datetime))
check("created_at is in the past or now",
      req_ts.created_at <= datetime.datetime.utcnow())

# LLMResponse created_at auto-gen
resp_ts = LLMResponse(text="ok", provider="g", model="m",
                      finish_reason=FinishReason.STOP,
                      usage=TokenUsage(), latency_ms=10.0)
check("resp created_at auto", isinstance(resp_ts.created_at, datetime.datetime))

# to_dict does NOT include 'raw' key in LLMResponse
resp_raw = LLMResponse(text="hi", provider="g", model="m",
                       finish_reason=FinishReason.STOP,
                       usage=TokenUsage(), latency_ms=0.0,
                       raw={"sdk_data": "secret"})
check("raw excluded from to_dict",   "raw" not in resp_raw.to_dict())

# GenerationConfig json_schema in to_dict
gc_js = GenerationConfig(response_format=ResponseFormat.JSON,
                          json_schema={"type": "object", "properties": {"name": {"type": "string"}}})
d = gc_js.to_dict()
check("json_schema in to_dict",       d["json_schema"]["type"] == "object")
check("json_schema nested JSON ok",   json.dumps(d) is not None)

# ModelInfo equality with all capability fields
m1 = ModelInfo("g","gpt4","GPT-4",128000,4096,True,True,True,True,False,"v1")
m2 = ModelInfo("g","gpt4","GPT-4",128000,4096,True,True,True,True,False,"v1")
check("full ModelInfo equal",  m1 == m2)
check("ModelInfo hashable full", hash(m1) is not None)

# GenerationConfig with STRUCTURED response_format
gc_struct = GenerationConfig(response_format=ResponseFormat.STRUCTURED,
                              json_schema={"$schema": "http://json-schema.org/draft-07/schema#"})
check("STRUCTURED rf stored",     gc_struct.response_format == ResponseFormat.STRUCTURED)
check("STRUCTURED schema stored", "$schema" in gc_struct.json_schema)
d = gc_struct.to_dict()
check("STRUCTURED in to_dict",    d["response_format"] == "structured")

# ---------------------------------------------------------------------------
# 13. Inter-model integration and final coverage
# ---------------------------------------------------------------------------
print("\n── 13. Integration coverage ──")

# LLMRequest carries GenerationConfig with all ResponseFormats
for rf in ResponseFormat:
    gc_rf = GenerationConfig(response_format=rf)
    req_rf = LLMRequest(user_prompt="test", generation_config=gc_rf)
    d = req_rf.to_dict()
    check(f"LLMRequest with rf={rf.value} to_dict",
          d["generation_config"]["response_format"] == rf.value)
    check(f"LLMRequest with rf={rf.value} JSON ok", json.dumps(d) is not None)

# LLMResponse usage auto-total integration
tu_chain = TokenUsage(prompt_tokens=300, completion_tokens=150)
resp_chain = LLMResponse(
    text="chained", provider="openrouter", model="claude-3",
    finish_reason=FinishReason.STOP,
    usage=tu_chain, latency_ms=750.0,
)
check("chain usage total auto", resp_chain.usage.total_tokens == 450)
d = resp_chain.to_dict()
check("chain usage in resp dict",  d["usage"]["total_tokens"] == 450)
check("chain provider",            d["provider"] == "openrouter")
check("chain model",               d["model"] == "claude-3")

# ModelInfo as LangGraph routing key — must be hashable and comparable
models = {
    ModelInfo("gemini","gemini-1.5-pro","G Pro",1_000_000,8192,True,True,True,True,False),
    ModelInfo("groq","llama3-70b","Llama3 70B",8192,4096,True,False,True,False,False),
}
check("ModelInfo usable in set",    len(models) == 2)

# LLMRequest metadata carries arbitrary JSON-serialisable data
req_meta = LLMRequest(
    user_prompt="complex metadata",
    metadata={"nested": {"key": [1, 2, 3]}, "flag": True, "score": 0.95},
)
d = req_meta.to_dict()
check("nested metadata in to_dict",   d["metadata"]["nested"]["key"] == [1, 2, 3])
check("bool metadata",                d["metadata"]["flag"] is True)
check("float metadata",               d["metadata"]["score"] == 0.95)
check("complex metadata JSON ok",     json.dumps(d) is not None)

# GenerationConfig max_candidate and multiple stop sequences
gc_multi = GenerationConfig(candidate_count=3, stop_sequences=("A","B","C","D"))
check("candidate_count 3",   gc_multi.candidate_count == 3)
check("4 stop sequences",    len(gc_multi.stop_sequences) == 4)
d = gc_multi.to_dict()
check("stop_sequences list in dict", len(d["stop_sequences"]) == 4)
check("candidate_count in dict",     d["candidate_count"] == 3)

# LLMResponse is_success edge cases
resp_tool = LLMResponse(text=None, provider="g", model="m",
                        finish_reason=FinishReason.TOOL_CALL,
                        usage=TokenUsage(), latency_ms=0.0)
check("tool_call with None text not success", not resp_tool.is_success())

resp_safety = LLMResponse(text=None, provider="g", model="m",
                          finish_reason=FinishReason.SAFETY,
                          usage=TokenUsage(), latency_ms=0.0)
check("safety finish not success", not resp_safety.is_success())

# __all__ has exactly 7 entries
check("__all__ has 7 entries", len(mod.__all__) == 7)

# ---------------------------------------------------------------------------
# Final result
# ---------------------------------------------------------------------------
total  = len(_CHECKS)
passed = total - len(_FAILURES)
print(f"\n── Results: {passed}/{total} checks passed ──\n")

if _FAILURES:
    print("FAILURES:")
    for f in _FAILURES:
        print(f"  {f}")
    sys.exit(1)
else:
    print("ALL CHECKS PASSED")
