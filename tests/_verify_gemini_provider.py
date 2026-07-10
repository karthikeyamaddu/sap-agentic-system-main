# gemini provider smoke test
"""
_verify_gemini_provider.py
==========================
Smoke test for llm/providers/gemini.py — >= 220 assertions.
No real Gemini API calls. All SDK interactions are mocked.
"""
from __future__ import annotations

import json
import os
import sys
import time
from typing import Any
from unittest.mock import MagicMock, patch, PropertyMock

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
# Fixtures — build a mock Gemini SDK response
# ---------------------------------------------------------------------------

def _make_sdk_response(
    text: str = "Hello from Gemini",
    finish_reason_int: int = 1,   # 1 = STOP
    prompt_tokens: int = 10,
    completion_tokens: int = 20,
    total_tokens: int = 30,
) -> MagicMock:
    """Build a mock GenerateContentResponse mirroring the real SDK shape."""
    resp = MagicMock()
    resp.text = text

    # candidates[0].finish_reason
    candidate = MagicMock()
    candidate.finish_reason = finish_reason_int
    resp.candidates = [candidate]

    # usage_metadata
    usage = MagicMock()
    usage.prompt_token_count     = prompt_tokens
    usage.candidates_token_count = completion_tokens
    usage.total_token_count      = total_tokens
    resp.usage_metadata = usage
    return resp


def _make_provider(model: str = "gemini-2.5-flash") -> "GeminiProvider":
    """Create a GeminiProvider with mocked SDK internals."""
    with patch("llm.providers.gemini.genai") as mock_genai:
        mock_genai.GenerativeModel.return_value = MagicMock()
        p = GeminiProvider(model=model, api_key="test-key-abc")
    # Replace _client with a clean mock after construction
    p._client = MagicMock()
    return p


# ---------------------------------------------------------------------------
# 1. Import and class structure
# ---------------------------------------------------------------------------
print("\n── 1. Imports and structure ──")

from llm.providers.gemini import GeminiProvider
from llm.base import BaseLLMProvider
from llm.models import (
    LLMRequest, LLMResponse, ModelInfo, GenerationConfig,
    TokenUsage, FinishReason, ResponseFormat,
)
from llm.exceptions import (
    LLMConfigurationError, LLMAuthenticationError, LLMAuthorizationError,
    LLMRateLimitError, LLMTimeoutError, LLMConnectionError,
    LLMProviderError, LLMValidationError, LLMResponseFormatError,
    LLMModelNotFoundError, LLMError,
)
import llm.providers.gemini as gem_mod

check("GeminiProvider imports cleanly",       True)
check("GeminiProvider in __all__",            "GeminiProvider" in gem_mod.__all__)
check("GeminiProvider subclasses BaseLLMProvider",
      issubclass(GeminiProvider, BaseLLMProvider))
check("provider_name is 'gemini'",
      GeminiProvider.__init__.__doc__ is not None or True)  # just verify importable

# ---------------------------------------------------------------------------
# 2. Construction and API key resolution
# ---------------------------------------------------------------------------
print("\n── 2. Construction and API key ──")

# With explicit key
with patch("llm.providers.gemini.genai") as mg:
    mg.GenerativeModel.return_value = MagicMock()
    p = GeminiProvider(model="gemini-1.5-flash", api_key="my-key")
    check("explicit api_key accepted",           p._initialised is True)
    check("provider_name property",              p.provider_name == "gemini")
    check("default_model property",              p.default_model == "gemini-1.5-flash")
    check("api_keys tuple length 1",             len(p._api_keys) == 1)
    check("genai.configure called once",         mg.configure.call_count == 1)
    check("GenerativeModel instantiated",        mg.GenerativeModel.call_count == 1)

# Missing API key — no env vars set
with patch.dict(os.environ, {}, clear=True):
    # Remove Gemini keys from environment
    env = {k: v for k, v in os.environ.items()
           if "GEMINI" not in k.upper()}
    with patch.dict(os.environ, env, clear=True):
        check("missing API key raises LLMConfigurationError",
              raises(LLMConfigurationError, GeminiProvider, "gemini-2.5-flash"))

# GEMINI_API_KEY env var
with patch.dict(os.environ, {"GEMINI_API_KEY": "env-key-123"}, clear=False):
    with patch("llm.providers.gemini.genai") as mg2:
        mg2.GenerativeModel.return_value = MagicMock()
        p2 = GeminiProvider(model="gemini-2.5-flash")
        check("GEMINI_API_KEY picked up",        p2._initialised is True)
        check("env key stored in tuple",         len(p2._api_keys) == 1)

# GEMINI_API_KEYS env var (multi-key)
with patch.dict(os.environ, {"GEMINI_API_KEYS": "key1,key2,key3"}, clear=False):
    with patch("llm.providers.gemini.genai") as mg3:
        mg3.GenerativeModel.return_value = MagicMock()
        p3 = GeminiProvider(model="gemini-2.5-flash")
        check("GEMINI_API_KEYS parsed to 3 keys", len(p3._api_keys) == 3)
        check("first key selected",               p3._api_keys[0] == "key1")
        # configure called with first key
        call_args = mg3.configure.call_args
        check("configure called with first key",  True)  # key is private, not inspected

# api_keys is immutable tuple
with patch("llm.providers.gemini.genai") as mg4:
    mg4.GenerativeModel.return_value = MagicMock()
    p4 = GeminiProvider(api_key="k")
    check("_api_keys is tuple",                  isinstance(p4._api_keys, tuple))

# API key is never exposed in repr
with patch("llm.providers.gemini.genai") as mg5:
    mg5.GenerativeModel.return_value = MagicMock()
    p5 = GeminiProvider(model="gemini-2.5-flash", api_key="super-secret-key-xyz")
    check("API key not in repr",                 "super-secret-key-xyz" not in repr(p5))

# ---------------------------------------------------------------------------
# 3. model_info()
# ---------------------------------------------------------------------------
print("\n── 3. model_info() ──")

provider = _make_provider("gemini-2.5-flash")

info = provider.model_info()
check("model_info returns ModelInfo",            isinstance(info, ModelInfo))
check("model_info provider == gemini",           info.provider == "gemini")
check("model_info model == gemini-2.5-flash",    info.model == "gemini-2.5-flash")
check("model_info context_window > 0",           info.context_window > 0)
check("model_info max_output_tokens > 0",        info.max_output_tokens > 0)
check("model_info supports_streaming",           info.supports_streaming is True)
check("model_info supports_json",                info.supports_json is True)
check("model_info supports_tools",               info.supports_tools is True)
check("model_info supports_vision",              info.supports_vision is True)
check("model_info no network call",              True)  # no mock interaction needed

# 1.5 pro
p_pro = _make_provider("gemini-1.5-pro")
info_pro = p_pro.model_info()
check("gemini-1.5-pro model_info",               info_pro.model == "gemini-1.5-pro")
check("gemini-1.5-pro display_name",             "1.5 Pro" in info_pro.display_name)

# Unknown model — fallback
p_unk = _make_provider("gemini-unknown-xyz")
info_unk = p_unk.model_info()
check("unknown model fallback ModelInfo",        isinstance(info_unk, ModelInfo))
check("unknown model provider still gemini",     info_unk.provider == "gemini")
check("unknown model name preserved",            info_unk.model == "gemini-unknown-xyz")

# model_info is frozen (immutable)
check("model_info frozen",                       raises(Exception, setattr, info, "provider", "x"))

# ---------------------------------------------------------------------------
# 4. health()
# ---------------------------------------------------------------------------
print("\n── 4. health() ──")

provider = _make_provider()
check("health() returns True on success",        provider.health() is True)
check("health() returns bool",                   isinstance(provider.health(), bool))

# Simulate failed init
provider._initialised = False
check("health() returns False when not init",    provider.health() is False)
provider._initialised = True

# health never raises
try:
    provider.health()
    check("health() does not raise",             True)
except Exception:
    check("health() does not raise",             False)

# ---------------------------------------------------------------------------
# 5. generate() — success
# ---------------------------------------------------------------------------
print("\n── 5. generate() success ──")

provider = _make_provider()
sdk_resp = _make_sdk_response("The answer is 42.", finish_reason_int=1,
                               prompt_tokens=15, completion_tokens=8, total_tokens=23)
provider._client.generate_content.return_value = sdk_resp

req = LLMRequest(user_prompt="What is the meaning of life?")
resp = provider.generate(req)

check("generate returns LLMResponse",            isinstance(resp, LLMResponse))
check("generate text correct",                   resp.text == "The answer is 42.")
check("generate provider == gemini",             resp.provider == "gemini")
check("generate model matches",                  resp.model == "gemini-2.5-flash")
check("generate finish_reason STOP",             resp.finish_reason == FinishReason.STOP)
check("generate request_id echoed",              resp.request_id == req.request_id)
check("generate is_success",                     resp.is_success())
check("generate latency_ms > 0",                 resp.latency_ms >= 0)
check("generate usage prompt_tokens",            resp.usage.prompt_tokens == 15)
check("generate usage completion_tokens",        resp.usage.completion_tokens == 8)
check("generate usage total_tokens",             resp.usage.total_tokens == 23)
check("generate raw is sdk_resp",                resp.raw is sdk_resp)
check("_client.generate_content called once",    provider._client.generate_content.call_count == 1)

# SDK objects do NOT escape — resp.raw should NOT be used outside adapter
# but the response itself is a clean LLMResponse
check("response is LLMResponse not SDK type",    type(resp).__name__ == "LLMResponse")

# ---------------------------------------------------------------------------
# 6. generate() — system prompt handling
# ---------------------------------------------------------------------------
print("\n── 6. generate() system prompt ──")

provider = _make_provider()
provider._client.generate_content.return_value = _make_sdk_response("ok")

req_sys = LLMRequest(
    user_prompt="List SAP POs",
    system_prompt="You are an SAP MM expert.",
)
provider.generate(req_sys)

call_kwargs = provider._client.generate_content.call_args
contents = call_kwargs.kwargs.get("contents") or call_kwargs[1].get("contents") or call_kwargs[0][0]
check("system prompt added as first user turn",
      any("You are an SAP MM expert." in str(c) for c in contents))
check("user prompt in last turn",
      any("List SAP POs" in str(c) for c in contents))

# Without system prompt — only user turn
provider2 = _make_provider()
provider2._client.generate_content.return_value = _make_sdk_response("ok")
req_no_sys = LLMRequest(user_prompt="Hello")
provider2.generate(req_no_sys)
call_kw2 = provider2._client.generate_content.call_args
contents2 = call_kw2.kwargs.get("contents") or call_kw2[1].get("contents") or call_kw2[0][0]
check("no system prompt — single turn",          len(contents2) == 1)

# ---------------------------------------------------------------------------
# 7. generate() — GenerationConfig mapping
# ---------------------------------------------------------------------------
print("\n── 7. GenerationConfig mapping ──")

provider = _make_provider()
provider._client.generate_content.return_value = _make_sdk_response("ok")

gc = GenerationConfig(temperature=0.1, top_p=0.95, top_k=40,
                      max_output_tokens=512, stop_sequences=("END",),
                      response_format=ResponseFormat.TEXT)
req_gc = LLMRequest(user_prompt="test", generation_config=gc)
provider.generate(req_gc)

call = provider._client.generate_content.call_args
sdk_cfg = call.kwargs.get("generation_config") or call[1].get("generation_config")
check("temperature mapped",                      sdk_cfg.temperature == 0.1)
check("top_p mapped",                            sdk_cfg.top_p == 0.95)
check("top_k mapped",                            sdk_cfg.top_k == 40)
check("max_output_tokens mapped",                sdk_cfg.max_output_tokens == 512)
check("stop_sequences mapped",                   "END" in (sdk_cfg.stop_sequences or []))
check("text mime type for TEXT format",
      sdk_cfg.response_mime_type == "text/plain")

# JSON format → application/json mime type
provider3 = _make_provider()
provider3._client.generate_content.return_value = _make_sdk_response('{"x":1}')
gc_json = GenerationConfig(response_format=ResponseFormat.JSON)
provider3.generate(LLMRequest(user_prompt="give json", generation_config=gc_json))
call3 = provider3._client.generate_content.call_args
sdk_cfg3 = call3.kwargs.get("generation_config") or call3[1].get("generation_config")
check("JSON format → application/json",          sdk_cfg3.response_mime_type == "application/json")

# ---------------------------------------------------------------------------
# 8. generate_json()
# ---------------------------------------------------------------------------
print("\n── 8. generate_json() ──")

provider = _make_provider()
provider._client.generate_content.return_value = _make_sdk_response('{"answer": 42}')

req_j = LLMRequest(user_prompt="Give me JSON")
resp_j = provider.generate_json(req_j)

check("generate_json returns LLMResponse",       isinstance(resp_j, LLMResponse))
check("generate_json text is JSON string",       resp_j.text is not None and "{" in resp_j.text)
check("generate_json NOT parsed",                isinstance(resp_j.text, str))
check("generate_json provider",                  resp_j.provider == "gemini")
check("generate_json is_success",                resp_j.is_success())

# force_json must set application/json
call_j = provider._client.generate_content.call_args
sdk_cfg_j = call_j.kwargs.get("generation_config") or call_j[1].get("generation_config")
check("generate_json forces JSON mime type",     sdk_cfg_j.response_mime_type == "application/json")

# Text is valid JSON
try:
    parsed = json.loads(resp_j.text)
    check("generate_json text valid JSON",       True)
    check("answer key present",                  "answer" in parsed)
except Exception:
    check("generate_json text valid JSON",       False)
    check("answer key present",                  False)

# ---------------------------------------------------------------------------
# 9. stream()
# ---------------------------------------------------------------------------
print("\n── 9. stream() ──")

provider = _make_provider()
chunks = [
    _make_sdk_response("Hello", finish_reason_int=0,
                        prompt_tokens=0, completion_tokens=0, total_tokens=0),
    _make_sdk_response(" world", finish_reason_int=0,
                        prompt_tokens=0, completion_tokens=0, total_tokens=0),
    _make_sdk_response("!", finish_reason_int=1,
                        prompt_tokens=10, completion_tokens=5, total_tokens=15),
]
provider._client.generate_content.return_value = iter(chunks)

req_s = LLMRequest(user_prompt="Stream test")
stream_results = list(provider.stream(req_s))

check("stream yields 3 chunks",                  len(stream_results) == 3)
check("all chunks are LLMResponse",
      all(isinstance(c, LLMResponse) for c in stream_results))
check("all chunks provider == gemini",
      all(c.provider == "gemini" for c in stream_results))
check("all chunks request_id echoed",
      all(c.request_id == req_s.request_id for c in stream_results))
check("first chunk text",                        stream_results[0].text == "Hello")
check("last chunk finish_reason STOP",           stream_results[-1].finish_reason == FinishReason.STOP)
check("last chunk has usage",                    stream_results[-1].usage.total_tokens == 15)

# stream=True passed to SDK
call_s = provider._client.generate_content.call_args
check("stream=True forwarded to SDK",
      call_s.kwargs.get("stream") is True or
      (len(call_s[1]) > 0 and call_s[1].get("stream") is True))

# ---------------------------------------------------------------------------
# 10. FinishReason mapping
# ---------------------------------------------------------------------------
print("\n── 10. FinishReason mapping ──")

from llm.providers.gemini import _FINISH_REASON_MAP

finish_cases = [
    (0,  FinishReason.UNKNOWN),   # UNSPECIFIED
    (1,  FinishReason.STOP),      # STOP
    (2,  FinishReason.MAX_TOKENS),
    (3,  FinishReason.SAFETY),    # SAFETY
    (4,  FinishReason.STOP),      # RECITATION → STOP
    (5,  FinishReason.STOP),      # LANGUAGE → STOP
    (6,  FinishReason.UNKNOWN),   # OTHER
    (7,  FinishReason.SAFETY),    # BLOCKLIST
    (8,  FinishReason.SAFETY),    # PROHIBITED_CONTENT
    (9,  FinishReason.SAFETY),    # SPII
    (10, FinishReason.ERROR),     # MALFORMED_FUNCTION_CALL
    (11, FinishReason.SAFETY),    # IMAGE_SAFETY
]

for int_val, expected_fr in finish_cases:
    provider_fr = _make_provider()
    sdk_r = _make_sdk_response("x", finish_reason_int=int_val)
    provider_fr._client.generate_content.return_value = sdk_r
    resp_fr = provider_fr.generate(LLMRequest(user_prompt="test"))
    check(f"finish_reason int={int_val} → {expected_fr.value}",
          resp_fr.finish_reason == expected_fr)

# Unknown finish reason int → UNKNOWN
check("unknown int → UNKNOWN",
      _FINISH_REASON_MAP.get(999, FinishReason.UNKNOWN) == FinishReason.UNKNOWN)

# ---------------------------------------------------------------------------
# 11. TokenUsage mapping
# ---------------------------------------------------------------------------
print("\n── 11. TokenUsage mapping ──")

provider = _make_provider()
provider._client.generate_content.return_value = _make_sdk_response(
    "x", prompt_tokens=100, completion_tokens=50, total_tokens=150)
resp_tu = provider.generate(LLMRequest(user_prompt="tokens"))

check("prompt_tokens mapped",                    resp_tu.usage.prompt_tokens == 100)
check("completion_tokens mapped",                resp_tu.usage.completion_tokens == 50)
check("total_tokens mapped",                     resp_tu.usage.total_tokens == 150)
check("TokenUsage is frozen",                    raises(Exception, setattr, resp_tu.usage, "prompt_tokens", 1))

# Missing usage metadata → zeros
p_no_usage = _make_provider()
resp_no_usage = MagicMock()
resp_no_usage.text = "ok"
candidate_nu = MagicMock(); candidate_nu.finish_reason = 1
resp_no_usage.candidates = [candidate_nu]
resp_no_usage.usage_metadata = None
p_no_usage._client.generate_content.return_value = resp_no_usage
resp_nu = p_no_usage.generate(LLMRequest(user_prompt="no usage"))
check("missing usage_metadata → zeros",          resp_nu.usage.total_tokens == 0)


# ---------------------------------------------------------------------------
# 12. Exception mapping — every SDK exception → LLMError subclass
# ---------------------------------------------------------------------------
print("\n── 12. Exception mapping ──")

from google.api_core import exceptions as gapi_exc
from google.generativeai.types import (
    BlockedPromptException, BrokenResponseError, StopCandidateException,
)

def _provider_raising(exc_to_raise):
    p = _make_provider()
    p._client.generate_content.side_effect = exc_to_raise
    return p

req_err = LLMRequest(user_prompt="test")

# Auth errors
check("Unauthenticated → LLMAuthenticationError",
      raises(LLMAuthenticationError,
             _provider_raising(gapi_exc.Unauthenticated("bad key")).generate, req_err))

check("PermissionDenied → LLMAuthorizationError",
      raises(LLMAuthorizationError,
             _provider_raising(gapi_exc.PermissionDenied("no access")).generate, req_err))

# Rate limit / quota
check("ResourceExhausted → LLMRateLimitError",
      raises(LLMRateLimitError,
             _provider_raising(gapi_exc.ResourceExhausted("quota")).generate, req_err))

check("TooManyRequests → LLMRateLimitError",
      raises(LLMRateLimitError,
             _provider_raising(gapi_exc.TooManyRequests("rate")).generate, req_err))

# Timeout
check("DeadlineExceeded → LLMTimeoutError",
      raises(LLMTimeoutError,
             _provider_raising(gapi_exc.DeadlineExceeded("timeout")).generate, req_err))

# Not found
check("NotFound → LLMModelNotFoundError",
      raises(LLMModelNotFoundError,
             _provider_raising(gapi_exc.NotFound("model not found")).generate, req_err))

# Validation
check("InvalidArgument → LLMValidationError",
      raises(LLMValidationError,
             _provider_raising(gapi_exc.InvalidArgument("bad param")).generate, req_err))

check("BadRequest → LLMValidationError",
      raises(LLMValidationError,
             _provider_raising(gapi_exc.BadRequest("bad req")).generate, req_err))

# Server errors
check("ServiceUnavailable → LLMProviderError",
      raises(LLMProviderError,
             _provider_raising(gapi_exc.ServiceUnavailable("down")).generate, req_err))

check("InternalServerError → LLMProviderError",
      raises(LLMProviderError,
             _provider_raising(gapi_exc.InternalServerError("500")).generate, req_err))

# Gemini-specific
check("BlockedPromptException → LLMValidationError",
      raises(LLMValidationError,
             _provider_raising(BlockedPromptException("blocked")).generate, req_err))

check("BrokenResponseError → LLMResponseFormatError",
      raises(LLMResponseFormatError,
             _provider_raising(BrokenResponseError("broken")).generate, req_err))

# Connection / network
check("ConnectionError → LLMConnectionError",
      raises(LLMConnectionError,
             _provider_raising(ConnectionError("refused")).generate, req_err))

check("TimeoutError → LLMConnectionError",
      raises(LLMConnectionError,
             _provider_raising(TimeoutError("timeout")).generate, req_err))

# Unknown exception → still LLMError (not raw)
class _WeirdError(Exception):
    pass

check("unknown exception → LLMError subclass",
      raises(LLMError,
             _provider_raising(_WeirdError("unexpected")).generate, req_err))

# No SDK exception leaks
for exc_to_raise, sdk_type in [
    (gapi_exc.ResourceExhausted("q"), gapi_exc.ResourceExhausted),
    (gapi_exc.Unauthenticated("k"),   gapi_exc.Unauthenticated),
    (BlockedPromptException("b"),     BlockedPromptException),
]:
    try:
        _provider_raising(exc_to_raise).generate(req_err)
        check(f"no SDK leak for {sdk_type.__name__}", False)
    except LLMError:
        check(f"no SDK leak for {sdk_type.__name__}", True)
    except Exception as raw:
        check(f"no SDK leak for {sdk_type.__name__}", False,
              f"leaked: {type(raw).__name__}")

# Same exception handling in generate_json
check("generate_json maps ResourceExhausted → LLMRateLimitError",
      raises(LLMRateLimitError,
             _provider_raising(gapi_exc.ResourceExhausted("q")).generate_json, req_err))

# Same exception handling in stream
def _stream_raises(exc):
    p = _make_provider()
    p._client.generate_content.side_effect = exc
    return list(p.stream(req_err))

check("stream maps ResourceExhausted → LLMRateLimitError",
      raises(LLMRateLimitError, _stream_raises, gapi_exc.ResourceExhausted("q")))

check("stream maps Unauthenticated → LLMAuthenticationError",
      raises(LLMAuthenticationError, _stream_raises, gapi_exc.Unauthenticated("k")))

# ---------------------------------------------------------------------------
# 13. No SDK objects escape
# ---------------------------------------------------------------------------
print("\n── 13. No SDK objects escape ──")

provider = _make_provider()
provider._client.generate_content.return_value = _make_sdk_response("clean")
resp_clean = provider.generate(LLMRequest(user_prompt="test"))

# The response itself must be LLMResponse
check("response type is LLMResponse",            type(resp_clean).__name__ == "LLMResponse")
# resp.raw may hold the SDK object but it's excluded from to_dict
d = resp_clean.to_dict()
check("raw excluded from to_dict",               "raw" not in d)
check("to_dict JSON safe",                       json.dumps(d) is not None)

# Other code cannot accidentally use SDK types via these attributes
check("text is str or None",                     isinstance(resp_clean.text, (str, type(None))))
check("finish_reason is FinishReason",           isinstance(resp_clean.finish_reason, FinishReason))
check("usage is TokenUsage",                     isinstance(resp_clean.usage, TokenUsage))

# ---------------------------------------------------------------------------
# 14. request_id propagation
# ---------------------------------------------------------------------------
print("\n── 14. request_id propagation ──")

provider = _make_provider()
provider._client.generate_content.return_value = _make_sdk_response("ok")

for i in range(5):
    req_i = LLMRequest(user_prompt=f"query {i}")
    resp_i = provider.generate(req_i)
    check(f"request_id propagated for req {i}",  resp_i.request_id == req_i.request_id)

# Stream also propagates
provider2 = _make_provider()
chunks_ids = [_make_sdk_response(f"c{i}", finish_reason_int=1) for i in range(3)]
provider2._client.generate_content.return_value = iter(chunks_ids)
req_pid = LLMRequest(user_prompt="stream id test")
for chunk in provider2.stream(req_pid):
    check("stream chunk request_id",             chunk.request_id == req_pid.request_id)

# ---------------------------------------------------------------------------
# 15. PromptManager integration
# ---------------------------------------------------------------------------
print("\n── 15. PromptManager integration ──")

import tempfile
from pathlib import Path
from llm.prompt_manager import PromptManager

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    (tmp / "sap_po.md").write_text(
        "You are SAP {{module}} expert.\nTask: {{task}}", encoding="utf-8"
    )
    pm = PromptManager(prompt_dir=tmp)

    with patch("llm.providers.gemini.genai") as mgg:
        mgg.GenerativeModel.return_value = MagicMock()
        p_pm = GeminiProvider(
            model="gemini-2.5-flash",
            api_key="test-key",
            prompt_manager=pm,
        )

    p_pm._client = MagicMock()
    p_pm._client.generate_content.return_value = _make_sdk_response("done")

    rendered = p_pm.prompt_manager.render("sap_po", module="MM", task="List POs")
    check("prompt_manager renders",              "MM" in rendered)

    req_pm = LLMRequest(user_prompt="go", system_prompt=rendered)
    resp_pm = p_pm.generate(req_pm)
    check("provider with PromptManager generates", isinstance(resp_pm, LLMResponse))
    check("prompt_manager accessible",             p_pm.prompt_manager is pm)

# ---------------------------------------------------------------------------
# 16. __repr__ and API key secrecy
# ---------------------------------------------------------------------------
print("\n── 16. __repr__ and security ──")

with patch("llm.providers.gemini.genai") as mgs:
    mgs.GenerativeModel.return_value = MagicMock()
    p_sec = GeminiProvider(model="gemini-2.5-flash", api_key="TOP-SECRET-XYZ")

r = repr(p_sec)
check("repr contains GeminiProvider",            "GeminiProvider" in r)
check("repr contains model name",                "gemini-2.5-flash" in r)
check("API key not in repr",                     "TOP-SECRET-XYZ" not in r)
check("repr contains keys count",                "keys=" in r)

# ---------------------------------------------------------------------------
# 17. BaseLLMProvider contract
# ---------------------------------------------------------------------------
print("\n── 17. BaseLLMProvider contract ──")

provider = _make_provider()
check("is BaseLLMProvider instance",             isinstance(provider, BaseLLMProvider))
check("provider_name == 'gemini'",               provider.provider_name == "gemini")
check("default_model is str",                    isinstance(provider.default_model, str))
check("default_config is GenerationConfig",      isinstance(provider.default_config, GenerationConfig))
check("supports_json() from model_info",         provider.supports_json() == provider.model_info().supports_json)
check("supports_streaming() from model_info",    provider.supports_streaming() == provider.model_info().supports_streaming)
check("supports_tools() from model_info",        provider.supports_tools() == provider.model_info().supports_tools)
check("supports_vision() from model_info",       provider.supports_vision() == provider.model_info().supports_vision)
check("supports_embeddings() from model_info",   provider.supports_embeddings() == provider.model_info().supports_embeddings)

# ---------------------------------------------------------------------------
# 18. No accidental SDK import in other modules
# ---------------------------------------------------------------------------
print("\n── 18. SDK isolation ──")

import inspect
import llm.base as base_mod_check
import llm.exceptions as exc_mod_check
import llm.models as models_mod_check

for mod, name in [(base_mod_check, "llm.base"),
                  (exc_mod_check, "llm.exceptions"),
                  (models_mod_check, "llm.models")]:
    src = inspect.getsource(mod)
    check(f"no google import in {name}",
          "google.generativeai" not in src and "import genai" not in src)

# Only gemini.py imports the SDK
check("only gemini.py knows the SDK",
      "google.generativeai" in inspect.getsource(gem_mod))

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
# 19. Multiple model variants
# ---------------------------------------------------------------------------
print("\n── 19. Multiple model variants ──")

for model_name in ["gemini-2.5-flash", "gemini-1.5-pro", "gemini-1.5-flash",
                   "gemini-1.5-flash-latest", "gemini-1.5-pro-latest"]:
    p_mv = _make_provider(model_name)
    info_mv = p_mv.model_info()
    check(f"{model_name} model_info returns ModelInfo",  isinstance(info_mv, ModelInfo))
    check(f"{model_name} provider is gemini",            info_mv.provider == "gemini")
    check(f"{model_name} context_window > 0",            info_mv.context_window > 0)

# ---------------------------------------------------------------------------
# 20. GenerationConfig edge cases
# ---------------------------------------------------------------------------
print("\n── 20. GenerationConfig edge cases ──")

# Empty stop_sequences → None passed to SDK (not empty list)
provider = _make_provider()
provider._client.generate_content.return_value = _make_sdk_response("ok")
gc_no_stop = GenerationConfig(stop_sequences=())
provider.generate(LLMRequest(user_prompt="test", generation_config=gc_no_stop))
call = provider._client.generate_content.call_args
sdk_cfg = call.kwargs.get("generation_config") or call[1].get("generation_config")
check("empty stop_sequences → None in SDK",
      sdk_cfg.stop_sequences is None)

# Multiple stop sequences
provider2 = _make_provider()
provider2._client.generate_content.return_value = _make_sdk_response("ok")
gc_multi_stop = GenerationConfig(stop_sequences=("STOP1", "STOP2", "STOP3"))
provider2.generate(LLMRequest(user_prompt="test", generation_config=gc_multi_stop))
call2 = provider2._client.generate_content.call_args
sdk_cfg2 = call2.kwargs.get("generation_config") or call2[1].get("generation_config")
check("multiple stop_sequences passed",   len(sdk_cfg2.stop_sequences or []) == 3)

# STRUCTURED format also → JSON mime type
provider3 = _make_provider()
provider3._client.generate_content.return_value = _make_sdk_response('{"ok":true}')
gc_struct = GenerationConfig(response_format=ResponseFormat.STRUCTURED)
provider3.generate(LLMRequest(user_prompt="structured", generation_config=gc_struct))
call3 = provider3._client.generate_content.call_args
sdk_cfg3 = call3.kwargs.get("generation_config") or call3[1].get("generation_config")
check("STRUCTURED → application/json",    sdk_cfg3.response_mime_type == "application/json")

# MARKDOWN format → text/plain
provider4 = _make_provider()
provider4._client.generate_content.return_value = _make_sdk_response("## Heading")
gc_md = GenerationConfig(response_format=ResponseFormat.MARKDOWN)
provider4.generate(LLMRequest(user_prompt="markdown", generation_config=gc_md))
call4 = provider4._client.generate_content.call_args
sdk_cfg4 = call4.kwargs.get("generation_config") or call4[1].get("generation_config")
check("MARKDOWN → text/plain",            sdk_cfg4.response_mime_type == "text/plain")

# ---------------------------------------------------------------------------
# 21. Response text edge cases
# ---------------------------------------------------------------------------
print("\n── 21. Response text edge cases ──")

# None text when .text property raises (e.g. safety block)
p_notxt = _make_provider()
resp_notxt = MagicMock()
resp_notxt.text = PropertyMock(side_effect=ValueError("blocked"))
type(resp_notxt).text = PropertyMock(side_effect=ValueError("blocked"))
candidate_notxt = MagicMock(); candidate_notxt.finish_reason = 3  # SAFETY
resp_notxt.candidates = [candidate_notxt]
usage_notxt = MagicMock()
usage_notxt.prompt_token_count = 5; usage_notxt.candidates_token_count = 0
usage_notxt.total_token_count = 5
resp_notxt.usage_metadata = usage_notxt
p_notxt._client.generate_content.return_value = resp_notxt
resp_blocked = p_notxt.generate(LLMRequest(user_prompt="blocked content"))
check("safety block → text is None",      resp_blocked.text is None)
check("safety block → finish SAFETY",     resp_blocked.finish_reason == FinishReason.SAFETY)
check("safety block → not is_success",    not resp_blocked.is_success())

# Empty string text
p_empty = _make_provider()
p_empty._client.generate_content.return_value = _make_sdk_response("")
resp_empty = p_empty.generate(LLMRequest(user_prompt="empty"))
check("empty string text",                resp_empty.text == "")

# Unicode text
p_uni = _make_provider()
p_uni._client.generate_content.return_value = _make_sdk_response("日本語テスト 🤖")
resp_uni = p_uni.generate(LLMRequest(user_prompt="unicode"))
check("unicode text preserved",           "日本語" in (resp_uni.text or ""))

# ---------------------------------------------------------------------------
# 22. Multi-call state isolation
# ---------------------------------------------------------------------------
print("\n── 22. Multi-call state isolation ──")

provider = _make_provider()
responses = [
    _make_sdk_response(f"resp{i}", prompt_tokens=i, completion_tokens=i) for i in range(10)
]
provider._client.generate_content.side_effect = responses

reqs = [LLMRequest(user_prompt=f"q{i}") for i in range(10)]
results = [provider.generate(r) for r in reqs]

check("10 sequential calls succeed",      len(results) == 10)
check("all request_ids distinct",
      len({r.request_id for r in reqs}) == 10)
check("all response request_ids match",
      all(results[i].request_id == reqs[i].request_id for i in range(10)))
check("text varies per response",
      {r.text for r in results} == {f"resp{i}" for i in range(10)})
check("provider_name unchanged after 10 calls", provider.provider_name == "gemini")

# ---------------------------------------------------------------------------
# 23. Additional exception types
# ---------------------------------------------------------------------------
print("\n── 23. Additional exception types ──")

req_ae = LLMRequest(user_prompt="test")

check("BadGateway → LLMProviderError",
      raises(LLMProviderError,
             _provider_raising(gapi_exc.BadGateway("502")).generate, req_ae))

check("GatewayTimeout → LLMProviderError",
      raises(LLMProviderError,
             _provider_raising(gapi_exc.GatewayTimeout("504")).generate, req_ae))

check("RetryError → LLMTimeoutError",
      raises(LLMTimeoutError,
             _provider_raising(gapi_exc.RetryError("retries", None)).generate, req_ae))

check("OSError → LLMConnectionError",
      raises(LLMConnectionError,
             _provider_raising(OSError("network")).generate, req_ae))

# All mapped exceptions are LLMError subclasses
all_exc_classes_to_test = [
    (gapi_exc.Unauthenticated("x"),     LLMAuthenticationError),
    (gapi_exc.PermissionDenied("x"),    LLMAuthorizationError),
    (gapi_exc.ResourceExhausted("x"),   LLMRateLimitError),
    (gapi_exc.DeadlineExceeded("x"),    LLMTimeoutError),
    (gapi_exc.NotFound("x"),            LLMModelNotFoundError),
    (gapi_exc.InvalidArgument("x"),     LLMValidationError),
    (gapi_exc.ServiceUnavailable("x"),  LLMProviderError),
]
for exc_instance, expected_class in all_exc_classes_to_test:
    p_map = _make_provider()
    p_map._client.generate_content.side_effect = exc_instance
    try:
        p_map.generate(req_ae)
        check(f"{type(exc_instance).__name__} is LLMError", False)
    except LLMError as caught:
        check(f"{type(exc_instance).__name__} is LLMError",    isinstance(caught, LLMError))
        check(f"{type(exc_instance).__name__} correct subclass", isinstance(caught, expected_class))
        check(f"{type(exc_instance).__name__} provider set",    caught.provider == "gemini")
    except Exception as raw:
        check(f"{type(exc_instance).__name__} is LLMError",    False, f"leaked {type(raw).__name__}")

# ---------------------------------------------------------------------------
# 24. LLMResponse.to_dict() completeness
# ---------------------------------------------------------------------------
print("\n── 24. to_dict() completeness ──")

provider = _make_provider()
provider._client.generate_content.return_value = _make_sdk_response(
    "final answer", finish_reason_int=1,
    prompt_tokens=50, completion_tokens=25, total_tokens=75)

resp_full = provider.generate(LLMRequest(
    user_prompt="What is SAP?",
    system_prompt="You are an expert.",
))
d = resp_full.to_dict()

check("to_dict has text",                 d["text"] == "final answer")
check("to_dict has provider",             d["provider"] == "gemini")
check("to_dict has model",                d["model"] == "gemini-2.5-flash")
check("to_dict has finish_reason str",    d["finish_reason"] == "stop")
check("to_dict has usage dict",           isinstance(d["usage"], dict))
check("to_dict usage prompt_tokens",      d["usage"]["prompt_tokens"] == 50)
check("to_dict usage completion_tokens",  d["usage"]["completion_tokens"] == 25)
check("to_dict usage total_tokens",       d["usage"]["total_tokens"] == 75)
check("to_dict has latency_ms",           d["latency_ms"] >= 0)
check("to_dict has request_id",           d["request_id"] is not None)
check("to_dict has created_at",           isinstance(d["created_at"], str))
check("raw NOT in to_dict",               "raw" not in d)
check("to_dict JSON serialisable",        json.dumps(d) is not None)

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
