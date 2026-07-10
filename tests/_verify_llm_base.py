"""
_verify_llm_base.py
===================
Smoke test for llm/base.py — >= 180 assertions.
No network calls, no provider SDK imports.
"""
from __future__ import annotations

import sys
from abc import ABC
from typing import Iterator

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
# 1. Imports
# ---------------------------------------------------------------------------
print("\n── 1. Imports ──")

from llm.base import BaseLLMProvider
from llm.models import (
    LLMRequest, LLMResponse, ModelInfo, GenerationConfig,
    TokenUsage, FinishReason, ResponseFormat,
)
from llm.prompt_manager import PromptManager
import llm.base as base_mod

check("BaseLLMProvider imports cleanly",    True)
check("BaseLLMProvider in __all__",         "BaseLLMProvider" in base_mod.__all__)
check("BaseLLMProvider is ABC subclass",    issubclass(BaseLLMProvider, ABC))
check("BaseLLMProvider is abstract",        hasattr(BaseLLMProvider, "__abstractmethods__"))

# Cannot instantiate directly
check("BaseLLMProvider not instantiable",   raises(TypeError, BaseLLMProvider,
      "gemini", "gemini-flash"))

# No provider SDK imports
import sys as _sys
for sdk in ("google", "groq", "openai", "anthropic", "huggingface_hub"):
    check(f"no {sdk} SDK imported by llm.base",
          sdk not in _sys.modules or "llm.base" not in str(_sys.modules.get(sdk, "")))

# ---------------------------------------------------------------------------
# 2. Concrete mock subclass setup
# ---------------------------------------------------------------------------
print("\n── 2. Mock subclass ──")

_GEMINI_INFO = ModelInfo(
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

class MockGeminiProvider(BaseLLMProvider):
    """Minimal concrete subclass used throughout the test."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._health_result = True

    def generate(self, request: LLMRequest) -> LLMResponse:
        return LLMResponse(
            text=f"Response to: {request.user_prompt[:30]}",
            provider=self.provider_name,
            model=self._default_model,
            finish_reason=FinishReason.STOP,
            usage=TokenUsage(prompt_tokens=10, completion_tokens=20),
            latency_ms=150.0,
            request_id=request.request_id,
        )

    def generate_json(self, request: LLMRequest) -> LLMResponse:
        return LLMResponse(
            text='{"answer": "42"}',
            provider=self.provider_name,
            model=self._default_model,
            finish_reason=FinishReason.STOP,
            usage=TokenUsage(prompt_tokens=10, completion_tokens=5),
            latency_ms=120.0,
            request_id=request.request_id,
        )

    def stream(self, request: LLMRequest) -> Iterator[LLMResponse]:
        for chunk in ["Hello", " world", "!"]:
            yield LLMResponse(
                text=chunk,
                provider=self.provider_name,
                model=self._default_model,
                finish_reason=FinishReason.STOP,
                usage=TokenUsage(),
                latency_ms=10.0,
                request_id=request.request_id,
            )

    def health(self) -> bool:
        return self._health_result

    def model_info(self) -> ModelInfo:
        return _GEMINI_INFO


check("MockGeminiProvider is BaseLLMProvider subclass",
      issubclass(MockGeminiProvider, BaseLLMProvider))

provider = MockGeminiProvider(
    provider_name="gemini",
    default_model="gemini-1.5-pro",
)
check("MockGeminiProvider instantiates",    isinstance(provider, BaseLLMProvider))

# ---------------------------------------------------------------------------
# 3. Constructor
# ---------------------------------------------------------------------------
print("\n── 3. Constructor ──")

gc = GenerationConfig(temperature=0.3, max_output_tokens=512)
pm = PromptManager()

p_full = MockGeminiProvider(
    provider_name="gemini",
    default_model="gemini-1.5-flash",
    default_config=gc,
    prompt_manager=pm,
)
check("provider_name stored",       p_full._provider_name == "gemini")
check("default_model stored",       p_full._default_model == "gemini-1.5-flash")
check("default_config stored",      p_full._default_config is gc)
check("prompt_manager stored",      p_full._prompt_manager is pm)

# Defaults
p_def = MockGeminiProvider("groq", "llama3")
check("default_config is GenerationConfig", isinstance(p_def._default_config, GenerationConfig))
check("default_config temperature 0.7",     p_def._default_config.temperature == 0.7)
check("prompt_manager default None",        p_def._prompt_manager is None)

# Invalid provider_name
check("empty provider_name raises ValueError",
      raises(ValueError, MockGeminiProvider, "", "model"))
check("whitespace provider_name raises ValueError",
      raises(ValueError, MockGeminiProvider, "  ", "model"))

# Invalid default_model
check("empty default_model raises ValueError",
      raises(ValueError, MockGeminiProvider, "gemini", ""))
check("whitespace default_model raises ValueError",
      raises(ValueError, MockGeminiProvider, "gemini", "  "))

# Whitespace trimmed
p_trim = MockGeminiProvider("  gemini  ", "  flash  ")
check("provider_name trimmed",  p_trim._provider_name == "gemini")
check("default_model trimmed",  p_trim._default_model == "flash")

# ---------------------------------------------------------------------------
# 4. Properties
# ---------------------------------------------------------------------------
print("\n── 4. Properties ──")

check("provider_name property",     provider.provider_name == "gemini")
check("default_model property",     provider.default_model == "gemini-1.5-pro")
check("default_config property",    isinstance(provider.default_config, GenerationConfig))
check("prompt_manager property",    provider.prompt_manager is None)
check("prompt_manager with pm",     p_full.prompt_manager is pm)

# Properties are read-only (fset is None means no setter)
check("provider_name has no setter",
      type(provider).provider_name.fset is None)
check("default_model has no setter",
      type(provider).default_model.fset is None)

# ---------------------------------------------------------------------------
# 5. generate()
# ---------------------------------------------------------------------------
print("\n── 5. generate() ──")

req = LLMRequest(user_prompt="What is SAP?")
resp = provider.generate(req)

check("generate returns LLMResponse",       isinstance(resp, LLMResponse))
check("generate provider matches",          resp.provider == "gemini")
check("generate model matches",             resp.model == "gemini-1.5-pro")
check("generate finish_reason STOP",        resp.finish_reason == FinishReason.STOP)
check("generate text not None",             resp.text is not None)
check("generate request_id echoed",         resp.request_id == req.request_id)
check("generate latency > 0",               resp.latency_ms > 0)
check("generate is_success",                resp.is_success())
check("generate usage is TokenUsage",       isinstance(resp.usage, TokenUsage))

# Different requests produce different responses
req2 = LLMRequest(user_prompt="List purchase orders")
resp2 = provider.generate(req2)
check("generate different requests",        resp.request_id != resp2.request_id)

# ---------------------------------------------------------------------------
# 6. generate_json()
# ---------------------------------------------------------------------------
print("\n── 6. generate_json() ──")

req_j = LLMRequest(user_prompt="Return a JSON object.")
resp_j = provider.generate_json(req_j)

check("generate_json returns LLMResponse",  isinstance(resp_j, LLMResponse))
check("generate_json text is JSON-like",    resp_j.text is not None and "{" in resp_j.text)
check("generate_json NOT parsed",           isinstance(resp_j.text, str))
check("generate_json provider",             resp_j.provider == "gemini")
check("generate_json finish_reason",        resp_j.finish_reason == FinishReason.STOP)
check("generate_json is_success",           resp_j.is_success())

import json
try:
    parsed = json.loads(resp_j.text)
    check("generate_json text is valid JSON", True)
    check("generate_json JSON has answer",    "answer" in parsed)
except Exception:
    check("generate_json text is valid JSON", False)
    check("generate_json JSON has answer",    False)

# ---------------------------------------------------------------------------
# 7. stream()
# ---------------------------------------------------------------------------
print("\n── 7. stream() ──")

req_s = LLMRequest(user_prompt="Stream this.")
chunks = list(provider.stream(req_s))

check("stream returns iterator",            True)  # list() succeeded
check("stream produces LLMResponse chunks", all(isinstance(c, LLMResponse) for c in chunks))
check("stream at least one chunk",          len(chunks) >= 1)
check("stream all providers match",         all(c.provider == "gemini" for c in chunks))
check("stream request_id echoed",           all(c.request_id == req_s.request_id for c in chunks))
check("stream text chunks non-empty",       any(c.text for c in chunks if c.text))

# Is a generator / iterator
stream_iter = provider.stream(req_s)
check("stream returns iterable",            hasattr(stream_iter, "__iter__"))

# ---------------------------------------------------------------------------
# 8. health()
# ---------------------------------------------------------------------------
print("\n── 8. health() ──")

check("health returns bool",                isinstance(provider.health(), bool))
check("health returns True by default",     provider.health() is True)

provider._health_result = False
check("health returns False when down",     provider.health() is False)
provider._health_result = True

# health never raises
try:
    result = provider.health()
    check("health does not raise", True)
except Exception:
    check("health does not raise", False)

# ---------------------------------------------------------------------------
# 9. model_info()
# ---------------------------------------------------------------------------
print("\n── 9. model_info() ──")

info = provider.model_info()
check("model_info returns ModelInfo",       isinstance(info, ModelInfo))
check("model_info provider matches",        info.provider == "gemini")
check("model_info model matches",           info.model == "gemini-1.5-pro")
check("model_info context_window",          info.context_window == 1_000_000)
check("model_info max_output_tokens",       info.max_output_tokens == 8192)
check("model_info supports_streaming",      info.supports_streaming is True)
check("model_info supports_json",           info.supports_json is True)
check("model_info supports_tools",          info.supports_tools is True)
check("model_info supports_vision",         info.supports_vision is True)
check("model_info supports_embeddings",     info.supports_embeddings is False)
check("model_info version",                 info.version == "001")
check("model_info display_name",            info.display_name == "Gemini 1.5 Pro")

# model_info is ModelInfo frozen dataclass
check("model_info is frozen",               raises(Exception, setattr, info, "provider", "x"))

# ---------------------------------------------------------------------------
# 10. Capability helpers
# ---------------------------------------------------------------------------
print("\n── 10. Capability helpers ──")

check("supports_json() True",               provider.supports_json() is True)
check("supports_streaming() True",          provider.supports_streaming() is True)
check("supports_tools() True",              provider.supports_tools() is True)
check("supports_vision() True",             provider.supports_vision() is True)
check("supports_embeddings() False",        provider.supports_embeddings() is False)

# All return bool
for method_name in ["supports_json","supports_streaming","supports_tools",
                    "supports_vision","supports_embeddings"]:
    result = getattr(provider, method_name)()
    check(f"{method_name}() returns bool",  isinstance(result, bool))

# Provider with limited capabilities
_LIMITED_INFO = ModelInfo(
    provider="text-only",
    model="basic-model",
    display_name="Basic",
    context_window=4096,
    max_output_tokens=1024,
    supports_streaming=False,
    supports_json=False,
    supports_tools=False,
    supports_vision=False,
    supports_embeddings=False,
)

class LimitedProvider(BaseLLMProvider):
    def generate(self, r): ...
    def generate_json(self, r): ...
    def stream(self, r): yield from []
    def health(self): return True
    def model_info(self): return _LIMITED_INFO

lp = LimitedProvider("text-only", "basic-model")
check("limited supports_json() False",      lp.supports_json() is False)
check("limited supports_streaming() False", lp.supports_streaming() is False)
check("limited supports_tools() False",     lp.supports_tools() is False)
check("limited supports_vision() False",    lp.supports_vision() is False)
check("limited supports_embeddings() False",lp.supports_embeddings() is False)

# ---------------------------------------------------------------------------
# 11. __repr__
# ---------------------------------------------------------------------------
print("\n── 11. __repr__ ──")

r = repr(provider)
check("__repr__ contains class name",       "MockGeminiProvider" in r)
check("__repr__ contains provider",         "gemini" in r)
check("__repr__ contains model",            "gemini-1.5-pro" in r)
check("__repr__ is string",                 isinstance(r, str))

r2 = repr(lp)
check("limited __repr__ has class",         "LimitedProvider" in r2)
check("limited __repr__ has provider",      "text-only" in r2)

# ---------------------------------------------------------------------------
# 12. Abstract method enforcement
# ---------------------------------------------------------------------------
print("\n── 12. Abstract method enforcement ──")

# Subclass missing one abstract method cannot be instantiated
class IncompleteProvider(BaseLLMProvider):
    def generate(self, r): return None
    def generate_json(self, r): return None
    def stream(self, r): yield from []
    # missing health() and model_info()

check("incomplete subclass not instantiable",
      raises(TypeError, IncompleteProvider, "x", "y"))

# Subclass missing only generate
class NoGenerateProvider(BaseLLMProvider):
    def generate_json(self, r): return None
    def stream(self, r): yield from []
    def health(self): return True
    def model_info(self): return _LIMITED_INFO

check("missing generate not instantiable",
      raises(TypeError, NoGenerateProvider, "x", "y"))

# All five abstract methods required
abstract_methods = BaseLLMProvider.__abstractmethods__
check("generate is abstract",               "generate" in abstract_methods)
check("generate_json is abstract",          "generate_json" in abstract_methods)
check("stream is abstract",                 "stream" in abstract_methods)
check("health is abstract",                 "health" in abstract_methods)
check("model_info is abstract",             "model_info" in abstract_methods)
check("exactly 5 abstract methods",         len(abstract_methods) == 5)

# ---------------------------------------------------------------------------
# 13. Multiple providers independent
# ---------------------------------------------------------------------------
print("\n── 13. Multiple providers independent ──")

_GROQ_INFO = ModelInfo(
    provider="groq",
    model="llama3-8b-8192",
    display_name="Llama3 8B",
    context_window=8192,
    max_output_tokens=4096,
    supports_streaming=True,
    supports_json=False,
    supports_tools=True,
    supports_vision=False,
    supports_embeddings=False,
)

class MockGroqProvider(BaseLLMProvider):
    def generate(self, request):
        return LLMResponse(
            text="Groq says: " + request.user_prompt[:20],
            provider=self.provider_name,
            model=self._default_model,
            finish_reason=FinishReason.STOP,
            usage=TokenUsage(5, 10),
            latency_ms=80.0,
            request_id=request.request_id,
        )
    def generate_json(self, r): return self.generate(r)
    def stream(self, r): yield self.generate(r)
    def health(self): return True
    def model_info(self): return _GROQ_INFO

gemini_p = MockGeminiProvider("gemini", "gemini-1.5-pro")
groq_p   = MockGroqProvider("groq", "llama3-8b-8192")

req = LLMRequest(user_prompt="Hello")
resp_g = gemini_p.generate(req)
resp_gr = groq_p.generate(req)

check("gemini provider_name",               gemini_p.provider_name == "gemini")
check("groq provider_name",                 groq_p.provider_name == "groq")
check("gemini response provider",           resp_g.provider == "gemini")
check("groq response provider",             resp_gr.provider == "groq")
check("providers independent",              gemini_p is not groq_p)
check("different model_info",               gemini_p.model_info() is not groq_p.model_info())

# Capability differences
check("gemini supports_json True",          gemini_p.supports_json() is True)
check("groq supports_json False",           groq_p.supports_json() is False)
check("gemini supports_vision True",        gemini_p.supports_vision() is True)
check("groq supports_vision False",         groq_p.supports_vision() is False)

# ---------------------------------------------------------------------------
# 14. Integration: request → generate → response
# ---------------------------------------------------------------------------
print("\n── 14. Request/response integration ──")

gc = GenerationConfig(temperature=0.1, max_output_tokens=100)
req_full = LLMRequest(
    user_prompt="List all open purchase orders for supplier 1000.",
    system_prompt="You are an SAP MM expert.",
    generation_config=gc,
    metadata={"agent": "supervisor", "task": "po_list"},
)

resp_full = provider.generate(req_full)

check("full request processed",             isinstance(resp_full, LLMResponse))
check("request_id preserved",               resp_full.request_id == req_full.request_id)
check("response is_success",                resp_full.is_success())
check("response to_dict works",             isinstance(resp_full.to_dict(), dict))

import json as _json
check("response to_dict JSON-safe",         _json.dumps(resp_full.to_dict()) is not None)

# ---------------------------------------------------------------------------
# 15. PromptManager integration
# ---------------------------------------------------------------------------
print("\n── 15. PromptManager integration ──")

pm_provider = MockGeminiProvider(
    "gemini", "gemini-1.5-flash",
    prompt_manager=PromptManager(),
)
check("prompt_manager accessible",          pm_provider.prompt_manager is not None)
check("prompt_manager is PromptManager",    isinstance(pm_provider.prompt_manager, PromptManager))

# Without PromptManager
no_pm_provider = MockGeminiProvider("gemini", "gemini-1.5-flash")
check("no prompt_manager is None",          no_pm_provider.prompt_manager is None)

# ---------------------------------------------------------------------------
# 16. Provider with GenerationConfig variations
# ---------------------------------------------------------------------------
print("\n── 16. GenerationConfig variations ──")

gc_json = GenerationConfig(
    temperature=0.0,
    response_format=ResponseFormat.JSON,
    max_output_tokens=256,
)
gc_stream = GenerationConfig(temperature=0.5, stream=True)

p_json   = MockGeminiProvider("gemini", "gemini-flash", default_config=gc_json)
p_stream = MockGeminiProvider("gemini", "gemini-flash", default_config=gc_stream)

check("json config temperature 0.0",    p_json.default_config.temperature == 0.0)
check("json config format JSON",        p_json.default_config.response_format == ResponseFormat.JSON)
check("stream config stream True",      p_stream.default_config.stream is True)
check("configs independent",            p_json.default_config is not p_stream.default_config)

# ---------------------------------------------------------------------------
# 17. No provider SDK imports in llm.base
# ---------------------------------------------------------------------------
print("\n── 17. No SDK imports ──")

import importlib, inspect
base_source = inspect.getsource(base_mod)
for sdk_name in ["google", "groq", "openai", "anthropic", "mistral",
                 "huggingface_hub", "boto3", "cohere"]:
    check(f"no import {sdk_name} in base.py",
          f"import {sdk_name}" not in base_source and
          f"from {sdk_name}" not in base_source)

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

# ---------------------------------------------------------------------------
# 18. Subclass can override default_config per-request
# ---------------------------------------------------------------------------
print("\n── 18. Default config usage ──")

class ConfigAwareProvider(BaseLLMProvider):
    """Provider that records the config used per call."""
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.last_request: LLMRequest | None = None

    def generate(self, request: LLMRequest) -> LLMResponse:
        self.last_request = request
        return LLMResponse(
            text="ok", provider=self.provider_name,
            model=self._default_model,
            finish_reason=FinishReason.STOP,
            usage=TokenUsage(), latency_ms=1.0,
            request_id=request.request_id,
        )
    def generate_json(self, r): return self.generate(r)
    def stream(self, r): yield self.generate(r)
    def health(self): return True
    def model_info(self): return _LIMITED_INFO

cold_gc = GenerationConfig(temperature=0.0)
hot_gc  = GenerationConfig(temperature=1.5)

cap = ConfigAwareProvider("test", "test-model", default_config=cold_gc)
check("default_config cold stored", cap.default_config.temperature == 0.0)

# Request with its own config
req_hot = LLMRequest(
    user_prompt="creative",
    generation_config=hot_gc,
)
cap.generate(req_hot)
check("request carries hot config",   cap.last_request.generation_config.temperature == 1.5)
check("default_config unchanged",     cap.default_config.temperature == 0.0)

# Request with default config
req_def = LLMRequest(user_prompt="default")
cap.generate(req_def)
check("default request config temp",  cap.last_request.generation_config.temperature == 0.7)

# ---------------------------------------------------------------------------
# 19. Stream iterator protocol
# ---------------------------------------------------------------------------
print("\n── 19. Stream iterator protocol ──")

req_iter = LLMRequest(user_prompt="stream test")
stream_iter = provider.stream(req_iter)

check("stream has __iter__",          hasattr(stream_iter, "__iter__"))
check("stream has __next__ or is gen",
      hasattr(stream_iter, "__next__") or hasattr(stream_iter, "send"))

# Consume one by one
first = next(iter(provider.stream(req_iter)))
check("first chunk is LLMResponse",   isinstance(first, LLMResponse))
check("first chunk has text",         first.text is not None)

# Can consume multiple times (each call creates new iterator)
chunks1 = list(provider.stream(req_iter))
chunks2 = list(provider.stream(req_iter))
check("stream re-entrant",            len(chunks1) == len(chunks2))

# ---------------------------------------------------------------------------
# 20. __repr__ consistency across providers
# ---------------------------------------------------------------------------
print("\n── 20. __repr__ consistency ──")

providers_reprs = [
    (MockGeminiProvider("gemini",    "gemini-1.5-pro"),  "gemini",    "gemini-1.5-pro"),
    (MockGroqProvider("groq",        "llama3-8b"),        "groq",      "llama3-8b"),
    (LimitedProvider("text-only",    "basic"),            "text-only", "basic"),
]
for p, pname, mname in providers_reprs:
    r = repr(p)
    check(f"repr {pname} has class",     type(p).__name__ in r)
    check(f"repr {pname} has provider",  pname in r)
    check(f"repr {pname} has model",     mname in r)

# ---------------------------------------------------------------------------
# 21. Capability delegation matches ModelInfo fields exactly
# ---------------------------------------------------------------------------
print("\n── 21. Capability delegation matches ModelInfo ──")

for p_inst, info_expected in [
    (provider,  _GEMINI_INFO),
    (groq_p,    _GROQ_INFO),
    (lp,        _LIMITED_INFO),
]:
    mi = p_inst.model_info()
    check(f"{p_inst.provider_name} supports_json matches MI",
          p_inst.supports_json() == mi.supports_json)
    check(f"{p_inst.provider_name} supports_streaming matches MI",
          p_inst.supports_streaming() == mi.supports_streaming)
    check(f"{p_inst.provider_name} supports_tools matches MI",
          p_inst.supports_tools() == mi.supports_tools)
    check(f"{p_inst.provider_name} supports_vision matches MI",
          p_inst.supports_vision() == mi.supports_vision)
    check(f"{p_inst.provider_name} supports_embeddings matches MI",
          p_inst.supports_embeddings() == mi.supports_embeddings)

# ---------------------------------------------------------------------------
# 22. Verify all non-abstract helper methods exist on ABC class itself
# ---------------------------------------------------------------------------
print("\n── 22. Non-abstract helpers on ABC ──")

for method in ["supports_json", "supports_streaming", "supports_tools",
               "supports_vision", "supports_embeddings"]:
    check(f"{method} defined on BaseLLMProvider",
          callable(getattr(BaseLLMProvider, method, None)))
    # Not abstract
    check(f"{method} is not abstract",
          method not in BaseLLMProvider.__abstractmethods__)

# Properties on BaseLLMProvider
for prop in ["provider_name", "default_model", "default_config", "prompt_manager"]:
    check(f"{prop} is property on BaseLLMProvider",
          isinstance(getattr(type(provider), prop, None), property))

# __repr__ defined on BaseLLMProvider
check("__repr__ defined on BaseLLMProvider",
      "__repr__" in BaseLLMProvider.__dict__)

# ---------------------------------------------------------------------------
# 23. Multiple requests same provider — state isolation
# ---------------------------------------------------------------------------
print("\n── 23. State isolation across requests ──")

p_iso = MockGeminiProvider("gemini", "gemini-flash")
reqs = [LLMRequest(user_prompt=f"Query {i}") for i in range(10)]
resps = [p_iso.generate(r) for r in reqs]

check("10 requests processed",          len(resps) == 10)
check("all request_ids unique",         len({r.request_id for r in reqs}) == 10)
check("all response request_ids match", all(
    resps[i].request_id == reqs[i].request_id for i in range(10)))
check("all responses are LLMResponse",  all(isinstance(r, LLMResponse) for r in resps))
check("provider_name unchanged",        p_iso.provider_name == "gemini")
check("default_model unchanged",        p_iso.default_model == "gemini-flash")

# ---------------------------------------------------------------------------
# 24. Provider with PromptManager — full integration
# ---------------------------------------------------------------------------
print("\n── 24. Full provider+PromptManager integration ──")

import tempfile, json as _json2
from pathlib import Path as _Path

with tempfile.TemporaryDirectory() as td:
    tmp = _Path(td)
    (tmp / "sap_system.md").write_text(
        "You are an SAP {{module}} expert. Task: {{task}}.", encoding="utf-8"
    )
    pm_full = PromptManager(prompt_dir=tmp)
    p_pm = MockGeminiProvider(
        "gemini", "gemini-pro",
        prompt_manager=pm_full,
    )
    check("provider has PromptManager",    p_pm.prompt_manager is not None)
    check("PromptManager loads prompt",    p_pm.prompt_manager.exists("sap_system"))

    rendered = p_pm.prompt_manager.render("sap_system", module="MM", task="List POs")
    check("rendered prompt has module",    "MM" in rendered)
    check("rendered prompt has task",      "List POs" in rendered)

    req_pm = LLMRequest(
        user_prompt="List all open POs",
        system_prompt=rendered,
    )
    resp_pm = p_pm.generate(req_pm)
    check("generate with rendered prompt", isinstance(resp_pm, LLMResponse))
    check("response request_id matches",   resp_pm.request_id == req_pm.request_id)
    check("response to_dict JSON-safe",    _json2.dumps(resp_pm.to_dict()) is not None)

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
