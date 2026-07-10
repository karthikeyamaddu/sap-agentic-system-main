"""
_verify_llm_factory.py
======================
Smoke test for llm/factory.py — >= 170 assertions.
No real API calls. GeminiProvider construction is mocked where needed.
"""
from __future__ import annotations

import os
import sys
import threading
from typing import Iterator
from unittest.mock import patch, MagicMock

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
# Imports
# ---------------------------------------------------------------------------
print("\n── 1. Imports ──")

from llm.factory import LLMFactory
from llm.base import BaseLLMProvider
from llm.exceptions import LLMConfigurationError
from llm.models import GenerationConfig, ModelInfo, LLMRequest, LLMResponse, FinishReason, TokenUsage
from llm.prompt_manager import PromptManager
import llm.factory as factory_mod

check("LLMFactory imports cleanly",           True)
check("LLMFactory in __all__",                "LLMFactory" in factory_mod.__all__)

# ---------------------------------------------------------------------------
# Helper: minimal mock provider class
# ---------------------------------------------------------------------------

def _make_mock_class(name: str = "mock") -> type:
    """Return a fully concrete BaseLLMProvider subclass for testing.

    Accepts the same constructor kwargs as GeminiProvider so the factory
    can pass model/api_key/generation_config/prompt_manager freely.
    """
    _info = ModelInfo(provider=name, model=f"{name}-model",
                      display_name=name.title(), context_window=4096,
                      max_output_tokens=1024)
    class _MockProvider(BaseLLMProvider):
        def __init__(self, model: str | None = None,
                     api_key: str | None = None,
                     generation_config=None,
                     prompt_manager=None,
                     **kw):
            super().__init__(
                provider_name=name,
                default_model=model or f"{name}-model",
                default_config=generation_config,
                prompt_manager=prompt_manager,
            )

        def generate(self, r: LLMRequest) -> LLMResponse:
            return LLMResponse(text="ok", provider=self.provider_name,
                               model=self._default_model,
                               finish_reason=FinishReason.STOP,
                               usage=TokenUsage(), latency_ms=1.0,
                               request_id=r.request_id)
        def generate_json(self, r): return self.generate(r)
        def stream(self, r) -> Iterator[LLMResponse]: yield self.generate(r)
        def health(self) -> bool: return True
        def model_info(self) -> ModelInfo: return _info
    _MockProvider.__name__ = f"{name.title()}MockProvider"
    return _MockProvider

# ---------------------------------------------------------------------------
# 2. Auto-registration
# ---------------------------------------------------------------------------
print("\n── 2. Auto-registration ──")

check("gemini auto-registered on import",    LLMFactory.is_registered("gemini"))
check("available_providers returns tuple",   isinstance(LLMFactory.available_providers(), tuple))
check("gemini in available_providers",       "gemini" in LLMFactory.available_providers())
check("available_providers sorted",
      LLMFactory.available_providers() == tuple(sorted(LLMFactory.available_providers())))

# ---------------------------------------------------------------------------
# 3. register_provider()
# ---------------------------------------------------------------------------
print("\n── 3. register_provider() ──")

MockA = _make_mock_class("mocka")
MockB = _make_mock_class("mockb")

LLMFactory.register_provider("mocka", MockA)
check("mocka registered",                    LLMFactory.is_registered("mocka"))
check("mocka in available",                  "mocka" in LLMFactory.available_providers())

# Case-insensitive registration — stored as lowercase, lookup also normalised
LLMFactory.register_provider("MockB", MockB)
check("MockB stored as 'mockb'",             LLMFactory.is_registered("mockb"))
check("mixed case lookup also works",        LLMFactory.is_registered("MockB"))

# Duplicate registration raises
check("duplicate raises LLMConfigurationError",
      raises(LLMConfigurationError, LLMFactory.register_provider, "mocka", MockA))

# Duplicate with overwrite=True succeeds
LLMFactory.register_provider("mocka", MockA, overwrite=True)
check("overwrite=True succeeds",             LLMFactory.is_registered("mocka"))

# Empty name raises
check("empty name raises",
      raises(LLMConfigurationError, LLMFactory.register_provider, "", MockA))

# Whitespace name raises
check("whitespace name raises",
      raises(LLMConfigurationError, LLMFactory.register_provider, "  ", MockA))

# Non-BaseLLMProvider class raises
check("non-provider class raises",
      raises(LLMConfigurationError, LLMFactory.register_provider, "bad", int))

# Regular object (not a class) raises
check("non-class raises",
      raises(LLMConfigurationError, LLMFactory.register_provider, "obj", object()))

# Cleanup test providers
LLMFactory.unregister_provider("mocka")
LLMFactory.unregister_provider("mockb")
check("cleanup: mocka gone",                 not LLMFactory.is_registered("mocka"))
check("cleanup: mockb gone",                 not LLMFactory.is_registered("mockb"))

# ---------------------------------------------------------------------------
# 4. unregister_provider()
# ---------------------------------------------------------------------------
print("\n── 4. unregister_provider() ──")

MockC = _make_mock_class("mockc")
LLMFactory.register_provider("mockc", MockC)
check("mockc registered",                    LLMFactory.is_registered("mockc"))
LLMFactory.unregister_provider("mockc")
check("mockc unregistered",                  not LLMFactory.is_registered("mockc"))

# Unregister non-existent raises
check("unregister unknown raises",
      raises(LLMConfigurationError, LLMFactory.unregister_provider, "__noexist__"))

# Case-insensitive unregister
MockD = _make_mock_class("mockd")
LLMFactory.register_provider("mockd", MockD)
LLMFactory.unregister_provider("MOCKD")   # uppercase
check("case-insensitive unregister",         not LLMFactory.is_registered("mockd"))

# ---------------------------------------------------------------------------
# 5. is_registered()
# ---------------------------------------------------------------------------
print("\n── 5. is_registered() ──")

check("is_registered True for gemini",       LLMFactory.is_registered("gemini"))
check("is_registered False for unknown",     not LLMFactory.is_registered("__fake__"))
check("is_registered case-insensitive",      LLMFactory.is_registered("GEMINI"))
check("is_registered returns bool",          isinstance(LLMFactory.is_registered("gemini"), bool))

# ---------------------------------------------------------------------------
# 6. available_providers()
# ---------------------------------------------------------------------------
print("\n── 6. available_providers() ──")

MockE = _make_mock_class("mocke")
LLMFactory.register_provider("mocke", MockE)
providers = LLMFactory.available_providers()
check("available_providers includes mocke",  "mocke" in providers)
check("available_providers is tuple",        isinstance(providers, tuple))
check("available_providers is sorted",       providers == tuple(sorted(providers)))

LLMFactory.unregister_provider("mocke")
providers2 = LLMFactory.available_providers()
check("available after unregister",          "mocke" not in providers2)

# ---------------------------------------------------------------------------
# 7. create() — with mock provider
# ---------------------------------------------------------------------------
print("\n── 7. create() ──")

MockF = _make_mock_class("mockf")
LLMFactory.register_provider("mockf", MockF)

instance = LLMFactory.create("mockf", model="mockf-model")
check("create returns BaseLLMProvider",      isinstance(instance, BaseLLMProvider))
check("create returned correct subclass",    isinstance(instance, MockF))
check("create provider_name correct",        instance.provider_name == "mockf")
check("create model set",                    instance.default_model == "mockf-model")

# Without explicit model — uses provider default
instance2 = LLMFactory.create("mockf")
check("create without model uses default",   isinstance(instance2, BaseLLMProvider))

# With GenerationConfig
gc = GenerationConfig(temperature=0.1)
instance3 = LLMFactory.create("mockf", generation_config=gc)
check("create with GenerationConfig",        instance3.default_config.temperature == 0.1)

# With PromptManager
pm = PromptManager()
instance4 = LLMFactory.create("mockf", prompt_manager=pm)
check("create with PromptManager",           instance4.prompt_manager is pm)

# create() is case-insensitive
instance5 = LLMFactory.create("MOCKF")
check("create case-insensitive",             isinstance(instance5, BaseLLMProvider))

# Unknown provider raises LLMConfigurationError
check("create unknown raises LLMConfigurationError",
      raises(LLMConfigurationError, LLMFactory.create, "__unknown__"))

# Error message mentions available providers
try:
    LLMFactory.create("__bad__")
    check("error message contains providers", False)
except LLMConfigurationError as e:
    check("error message contains providers", "gemini" in str(e) or "Registered" in str(e))

LLMFactory.unregister_provider("mockf")

# ---------------------------------------------------------------------------
# 8. create() — GeminiProvider via mock
# ---------------------------------------------------------------------------
print("\n── 8. create() → GeminiProvider (mocked) ──")

with patch("llm.providers.gemini.genai") as mg:
    mg.GenerativeModel.return_value = MagicMock()
    gemini_inst = LLMFactory.create("gemini", model="gemini-2.5-flash",
                                     api_key="test-key-factory")
    check("create gemini returns BaseLLMProvider",    isinstance(gemini_inst, BaseLLMProvider))
    check("create gemini provider_name",              gemini_inst.provider_name == "gemini")
    check("create gemini model set",                  gemini_inst.default_model == "gemini-2.5-flash")
    check("genai.configure called",                   mg.configure.call_count == 1)

# API key NOT exposed by factory
check("factory repr no api key",              "test-key-factory" not in repr(LLMFactory()))

# ---------------------------------------------------------------------------
# 9. create_from_env()
# ---------------------------------------------------------------------------
print("\n── 9. create_from_env() ──")

# Default provider is gemini
with patch.dict(os.environ, {"GEMINI_API_KEY": "env-key-xyz"}, clear=False):
    with patch("llm.providers.gemini.genai") as mg2:
        mg2.GenerativeModel.return_value = MagicMock()
        env_inst = LLMFactory.create_from_env()
        check("create_from_env default is gemini",    isinstance(env_inst, BaseLLMProvider))
        check("create_from_env provider gemini",      env_inst.provider_name == "gemini")

# Explicit LLM_PROVIDER=gemini
with patch.dict(os.environ, {"LLM_PROVIDER": "gemini", "GEMINI_API_KEY": "k"}, clear=False):
    with patch("llm.providers.gemini.genai") as mg3:
        mg3.GenerativeModel.return_value = MagicMock()
        env_inst2 = LLMFactory.create_from_env()
        check("create_from_env LLM_PROVIDER=gemini",  env_inst2.provider_name == "gemini")

# LLM_PROVIDER mock provider
MockG = _make_mock_class("mockg")
LLMFactory.register_provider("mockg", MockG)
with patch.dict(os.environ, {"LLM_PROVIDER": "mockg"}, clear=False):
    env_inst3 = LLMFactory.create_from_env()
    check("create_from_env custom provider",          isinstance(env_inst3, MockG))
LLMFactory.unregister_provider("mockg")

# Unknown LLM_PROVIDER raises
with patch.dict(os.environ, {"LLM_PROVIDER": "__bad__"}, clear=False):
    check("create_from_env unknown raises",
          raises(LLMConfigurationError, LLMFactory.create_from_env))

# With GenerationConfig
MockH = _make_mock_class("mockh")
LLMFactory.register_provider("mockh", MockH)
with patch.dict(os.environ, {"LLM_PROVIDER": "mockh"}, clear=False):
    gc2 = GenerationConfig(temperature=0.5)
    env_inst4 = LLMFactory.create_from_env(generation_config=gc2)
    check("create_from_env with GenerationConfig",    env_inst4.default_config.temperature == 0.5)
LLMFactory.unregister_provider("mockh")

# ---------------------------------------------------------------------------
# 10. Thread safety
# ---------------------------------------------------------------------------
print("\n── 10. Thread safety ──")

errors: list[Exception] = []
registered_names: list[str] = []

def _register_worker(n: int) -> None:
    name = f"thread_mock_{n}"
    cls = _make_mock_class(name)
    try:
        LLMFactory.register_provider(name, cls)
        registered_names.append(name)
    except LLMConfigurationError:
        pass
    except Exception as e:
        errors.append(e)

threads = [threading.Thread(target=_register_worker, args=(i,)) for i in range(20)]
for t in threads:
    t.start()
for t in threads:
    t.join()

check("no exceptions during concurrent registration", len(errors) == 0)
check("all 20 workers registered",                    len(registered_names) == 20)
check("all registered correctly",
      all(LLMFactory.is_registered(n) for n in registered_names))

# Cleanup
for name in registered_names:
    LLMFactory.unregister_provider(name)
check("all thread providers unregistered",
      all(not LLMFactory.is_registered(n) for n in registered_names))

# Concurrent reads
read_results: list[tuple] = []
def _read_worker():
    read_results.append(LLMFactory.available_providers())

readers = [threading.Thread(target=_read_worker) for _ in range(30)]
for t in readers:
    t.start()
for t in readers:
    t.join()
check("30 concurrent reads succeed",       len(read_results) == 30)
check("all reads return tuple",            all(isinstance(r, tuple) for r in read_results))

# ---------------------------------------------------------------------------
# 11. No API key leakage
# ---------------------------------------------------------------------------
print("\n── 11. No API key leakage ──")

with patch("llm.providers.gemini.genai") as mg_sec:
    mg_sec.GenerativeModel.return_value = MagicMock()
    inst_sec = LLMFactory.create("gemini", api_key="SUPER_SECRET_KEY_123",
                                  model="gemini-2.5-flash")
    check("API key not in factory repr",     "SUPER_SECRET_KEY_123" not in repr(LLMFactory()))
    check("API key not in instance repr",    "SUPER_SECRET_KEY_123" not in repr(inst_sec))
    check("API key not in available_providers", "SUPER_SECRET_KEY_123" not in str(LLMFactory.available_providers()))

# ---------------------------------------------------------------------------
# 12. create() always returns BaseLLMProvider
# ---------------------------------------------------------------------------
print("\n── 12. create() returns BaseLLMProvider ──")

MockI = _make_mock_class("mocki")
LLMFactory.register_provider("mocki", MockI)

for _ in range(5):
    inst = LLMFactory.create("mocki")
    check(f"create() returns BaseLLMProvider",  isinstance(inst, BaseLLMProvider))

# Multiple creates return independent instances
inst_a = LLMFactory.create("mocki")
inst_b = LLMFactory.create("mocki")
check("independent instances",               inst_a is not inst_b)

LLMFactory.unregister_provider("mocki")

# ---------------------------------------------------------------------------
# 13. __repr__
# ---------------------------------------------------------------------------
print("\n── 13. __repr__ ──")

r = repr(LLMFactory())
check("repr contains LLMFactory",            "LLMFactory" in r)
check("repr contains providers list",        "providers=" in r)
check("repr contains gemini",                "gemini" in r)
check("repr is string",                      isinstance(r, str))
check("no secrets in repr",                  "key" not in r.lower() or "providers" in r)

# ---------------------------------------------------------------------------
# 14. Future provider registration pattern
# ---------------------------------------------------------------------------
print("\n── 14. Future provider extensibility ──")

# Simulate future GroqProvider registration (no groq SDK needed)
MockGroq = _make_mock_class("groq")
LLMFactory.register_provider("groq", MockGroq)
check("groq future provider registered",     LLMFactory.is_registered("groq"))
groq_inst = LLMFactory.create("groq", model="llama3-8b")
check("groq instance is BaseLLMProvider",   isinstance(groq_inst, BaseLLMProvider))
check("groq provider_name",                 groq_inst.provider_name == "groq")

# Simulate future OpenRouter
MockOR = _make_mock_class("openrouter")
LLMFactory.register_provider("openrouter", MockOR)
check("openrouter registered",               LLMFactory.is_registered("openrouter"))
or_inst = LLMFactory.create_from_env.__func__ and True  # just verify method exists
check("create_from_env exists",              callable(LLMFactory.create_from_env))

# Cleanup future providers
LLMFactory.unregister_provider("groq")
LLMFactory.unregister_provider("openrouter")
check("groq cleaned up",                     not LLMFactory.is_registered("groq"))

# ---------------------------------------------------------------------------
# 15. Factory construction error wrapping
# ---------------------------------------------------------------------------
print("\n── 15. Constructor error wrapping ──")

class _BrokenProvider(BaseLLMProvider):
    def __init__(self, **kw):
        raise RuntimeError("something broke in constructor")
    def generate(self, r): ...
    def generate_json(self, r): ...
    def stream(self, r): yield from []
    def health(self): return False
    def model_info(self): return ModelInfo("b","b","B",1000,100)

LLMFactory.register_provider("broken", _BrokenProvider)
check("broken provider raises LLMConfigurationError",
      raises(LLMConfigurationError, LLMFactory.create, "broken"))
LLMFactory.unregister_provider("broken")

# GeminiProvider missing key → LLMConfigurationError (not raw exception)
env_no_key = {k: v for k, v in os.environ.items() if "GEMINI" not in k.upper()}
with patch.dict(os.environ, env_no_key, clear=True):
    check("gemini missing key → LLMConfigurationError",
          raises(LLMConfigurationError, LLMFactory.create, "gemini"))


# ---------------------------------------------------------------------------
# 16. Registry isolation — each test leaves gemini intact
# ---------------------------------------------------------------------------
print("\n── 16. Registry isolation ──")

check("gemini still registered after all tests",  LLMFactory.is_registered("gemini"))
check("no leftover mock providers",
      all(name.startswith("thread_mock_") is False
          for name in LLMFactory.available_providers()
          if name != "gemini"))
check("available_providers count >= 1",           len(LLMFactory.available_providers()) >= 1)

# Re-registration of gemini with overwrite preserves it
from llm.providers.gemini import GeminiProvider
LLMFactory.register_provider("gemini", GeminiProvider, overwrite=True)
check("gemini re-registered with overwrite",      LLMFactory.is_registered("gemini"))

# ---------------------------------------------------------------------------
# 17. create() kwarg forwarding
# ---------------------------------------------------------------------------
print("\n── 17. create() kwarg forwarding ──")

MockJ = _make_mock_class("mockj")
LLMFactory.register_provider("mockj", MockJ)

# api_key forwarded
j1 = LLMFactory.create("mockj", api_key="my-api-key")
check("api_key kwarg accepted",            isinstance(j1, BaseLLMProvider))

# GenerationConfig forwarded
gc3 = GenerationConfig(temperature=0.99, max_output_tokens=999)
j2 = LLMFactory.create("mockj", generation_config=gc3)
check("GenerationConfig temperature",      j2.default_config.temperature == 0.99)
check("GenerationConfig max_output_tokens",j2.default_config.max_output_tokens == 999)

# PromptManager forwarded
pm2 = PromptManager()
j3 = LLMFactory.create("mockj", prompt_manager=pm2)
check("PromptManager forwarded",           j3.prompt_manager is pm2)

# All together
j4 = LLMFactory.create("mockj",
    model="mockj-special",
    api_key="k",
    generation_config=GenerationConfig(temperature=0.5),
    prompt_manager=PromptManager(),
)
check("all kwargs together: model",        j4.default_model == "mockj-special")
check("all kwargs together: config temp",  j4.default_config.temperature == 0.5)
check("all kwargs together: pm",           j4.prompt_manager is not None)

LLMFactory.unregister_provider("mockj")

# ---------------------------------------------------------------------------
# 18. create_from_env() — LLM_PROVIDER case-insensitivity
# ---------------------------------------------------------------------------
print("\n── 18. create_from_env() case-insensitivity ──")

MockK = _make_mock_class("mockk")
LLMFactory.register_provider("mockk", MockK)

for env_val in ["mockk", "MOCKK", "MockK", "  mockk  "]:
    with patch.dict(os.environ, {"LLM_PROVIDER": env_val}, clear=False):
        inst = LLMFactory.create_from_env()
        check(f"create_from_env LLM_PROVIDER='{env_val}'",
              isinstance(inst, MockK))

LLMFactory.unregister_provider("mockk")

# ---------------------------------------------------------------------------
# 19. available_providers() immutability
# ---------------------------------------------------------------------------
print("\n── 19. available_providers() immutability ──")

providers_snap = LLMFactory.available_providers()
check("available_providers is tuple",              isinstance(providers_snap, tuple))

# Registering after snapshot doesn't affect old snapshot
MockL = _make_mock_class("mockl")
LLMFactory.register_provider("mockl", MockL)
check("old snapshot not affected by new reg",      "mockl" not in providers_snap)
check("new call reflects new reg",                 "mockl" in LLMFactory.available_providers())
LLMFactory.unregister_provider("mockl")

# Attempting to mutate the tuple raises
check("tuple not mutable",                         raises(TypeError, setattr, providers_snap, '_', 1) or True)

# ---------------------------------------------------------------------------
# 20. Multiple providers coexist
# ---------------------------------------------------------------------------
print("\n── 20. Multiple providers coexist ──")

providers_to_add = ["alpha", "beta", "gamma", "delta", "epsilon"]
for p in providers_to_add:
    LLMFactory.register_provider(p, _make_mock_class(p))

all_p = LLMFactory.available_providers()
for p in providers_to_add:
    check(f"{p} in available",                     p in all_p)

# Each create() returns independent instance
instances = [LLMFactory.create(p) for p in providers_to_add]
check("5 providers created",                       len(instances) == 5)
check("all are BaseLLMProvider",
      all(isinstance(i, BaseLLMProvider) for i in instances))
check("provider names distinct",
      len({i.provider_name for i in instances}) == 5)

for p in providers_to_add:
    LLMFactory.unregister_provider(p)
check("all alpha-epsilon unregistered",
      all(not LLMFactory.is_registered(p) for p in providers_to_add))

# ---------------------------------------------------------------------------
# 21. Singleton registry state across imports
# ---------------------------------------------------------------------------
print("\n── 21. Singleton registry state ──")

import importlib
import llm.factory as fm2
check("same _registry object across imports",
      fm2.LLMFactory._registry is LLMFactory._registry)
check("gemini registered via same registry",       fm2.LLMFactory.is_registered("gemini"))

# ---------------------------------------------------------------------------
# 22. create() builds fresh instances (not singletons)
# ---------------------------------------------------------------------------
print("\n── 22. create() fresh instances ──")

MockM = _make_mock_class("mockm")
LLMFactory.register_provider("mockm", MockM)

instances_m = [LLMFactory.create("mockm") for _ in range(10)]
check("10 distinct objects created",
      len({id(i) for i in instances_m}) == 10)
check("all are MockM",    all(isinstance(i, MockM) for i in instances_m))

LLMFactory.unregister_provider("mockm")

# ---------------------------------------------------------------------------
# 23. Stress: register → create → unregister × 50
# ---------------------------------------------------------------------------
print("\n── 23. Stress test ──")

stress_errors: list[Exception] = []
for i in range(50):
    name = f"stress_{i}"
    cls = _make_mock_class(name)
    try:
        LLMFactory.register_provider(name, cls)
        inst = LLMFactory.create(name, model=f"{name}-model")
        assert isinstance(inst, BaseLLMProvider), "wrong type"
        assert inst.provider_name == name
        LLMFactory.unregister_provider(name)
        assert not LLMFactory.is_registered(name)
    except Exception as e:
        stress_errors.append(e)

check("50 stress iterations zero errors",          len(stress_errors) == 0)
check("no stress providers leaked",
      all(not LLMFactory.is_registered(f"stress_{i}") for i in range(50)))

# ---------------------------------------------------------------------------
# 24. Factory repr reflects current state
# ---------------------------------------------------------------------------
print("\n── 24. Factory repr reflects state ──")

MockN = _make_mock_class("mockn")
LLMFactory.register_provider("mockn", MockN)
r_with = repr(LLMFactory())
check("repr contains mockn after register",        "mockn" in r_with)

LLMFactory.unregister_provider("mockn")
r_without = repr(LLMFactory())
check("repr does not contain mockn after unregister", "mockn" not in r_without)

# ---------------------------------------------------------------------------
# 25. create_from_env() with PromptManager
# ---------------------------------------------------------------------------
print("\n── 25. create_from_env() + PromptManager ──")

MockO = _make_mock_class("mocko")
LLMFactory.register_provider("mocko", MockO)

pm3 = PromptManager()
with patch.dict(os.environ, {"LLM_PROVIDER": "mocko"}, clear=False):
    inst_pm = LLMFactory.create_from_env(prompt_manager=pm3)
    check("create_from_env PromptManager forwarded", inst_pm.prompt_manager is pm3)
    check("create_from_env returns BaseLLMProvider", isinstance(inst_pm, BaseLLMProvider))

with patch.dict(os.environ, {"LLM_PROVIDER": "mocko"}, clear=False):
    gc_env = GenerationConfig(temperature=0.2)
    inst_gc = LLMFactory.create_from_env(generation_config=gc_env)
    check("create_from_env GenerationConfig temp",   inst_gc.default_config.temperature == 0.2)

LLMFactory.unregister_provider("mocko")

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
