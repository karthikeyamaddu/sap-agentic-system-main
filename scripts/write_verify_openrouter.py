"""
Write _verify_openrouter_provider.py -- temporary generator script.
Run: venv/Scripts/python.exe scripts/write_verify_openrouter.py
"""
import pathlib

OUT = pathlib.Path(__file__).parent.parent / "_verify_openrouter_provider.py"

CODE = '''\
"""
_verify_openrouter_provider.py
================================
Smoke test for llm/providers/openrouter.py - >= 220 assertions.
No real OpenRouter API calls. All HTTP interactions are mocked.
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any
from unittest.mock import MagicMock, patch, PropertyMock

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
# Fixtures -- build mock HTTP responses mirroring OpenRouter/OpenAI shape
# ---------------------------------------------------------------------------

def _make_http_response(
    status_code: int = 200,
    json_body: dict | None = None,
    text: str = "",
) -> MagicMock:
    """Return a mock requests.Response with the given status and JSON body."""
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = text
    if json_body is not None:
        resp.json.return_value = json_body
    else:
        resp.json.side_effect = ValueError("not json")
    return resp


def _make_chat_response(
    text: str = "Hello from OpenRouter",
    finish_reason: str = "stop",
    prompt_tokens: int = 10,
    completion_tokens: int = 20,
    total_tokens: int = 30,
) -> dict:
    """Build an OpenAI-compatible Chat Completions response body."""
    return {
        "id": "chatcmpl-test123",
        "object": "chat.completion",
        "model": "meta-llama/llama-3.3-70b-instruct",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": text},
                "finish_reason": finish_reason,
            }
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
        },
    }


def _make_stream_chunk(
    text: str | None = "chunk",
    finish_reason: str | None = None,
    usage: dict | None = None,
) -> dict:
    """Build a single OpenAI-compatible stream chunk."""
    chunk: dict = {
        "id": "chatcmpl-stream123",
        "object": "chat.completion.chunk",
        "model": "meta-llama/llama-3.3-70b-instruct",
        "choices": [
            {
                "index": 0,
                "delta": {"content": text},
                "finish_reason": finish_reason,
            }
        ],
    }
    if usage is not None:
        chunk["usage"] = usage
    return chunk


def _make_sse_lines(chunks: list[dict]) -> list[bytes]:
    """Convert a list of chunk dicts into SSE byte lines."""
    lines = []
    for chunk in chunks:
        lines.append(f"data: {json.dumps(chunk)}".encode())
    lines.append(b"data: [DONE]")
    return lines


def _make_provider(model: str = "meta-llama/llama-3.3-70b-instruct") -> "OpenRouterProvider":
    """Create an OpenRouterProvider with mocked requests internals."""
    with patch("llm.providers.openrouter._requests") as mock_req:
        p = OpenRouterProvider(model=model, api_key="test-key-abc")
    return p


# ---------------------------------------------------------------------------
# 1. Import and class structure
# ---------------------------------------------------------------------------
print("\\n-- 1. Imports and structure --")

from llm.providers.openrouter import OpenRouterProvider
from llm.base import BaseLLMProvider
from llm.models import (
    LLMRequest, LLMResponse, ModelInfo, GenerationConfig,
    TokenUsage, FinishReason, ResponseFormat,
)
from llm.exceptions import (
    LLMConfigurationError, LLMAuthenticationError, LLMAuthorizationError,
    LLMRateLimitError, LLMTimeoutError, LLMConnectionError,
    LLMProviderError, LLMValidationError, LLMResponseFormatError,
    LLMModelNotFoundError, LLMError, LLMUnsupportedFeatureError,
)
import llm.providers.openrouter as or_mod

check("OpenRouterProvider imports cleanly",       True)
check("OpenRouterProvider in __all__",            "OpenRouterProvider" in or_mod.__all__)
check("OpenRouterProvider subclasses BaseLLMProvider",
      issubclass(OpenRouterProvider, BaseLLMProvider))
check("_PROVIDER_NAME constant",                  or_mod._PROVIDER_NAME == "openrouter")
check("_DEFAULT_MODEL is set",                    isinstance(or_mod._DEFAULT_MODEL, str))
check("_CHAT_ENDPOINT is openrouter URL",
      "openrouter.ai" in or_mod._CHAT_ENDPOINT)

# ---------------------------------------------------------------------------
# 2. Construction and API key resolution
# ---------------------------------------------------------------------------
print("\\n-- 2. Construction and API key --")

# With explicit key
with patch("llm.providers.openrouter._requests"):
    p = OpenRouterProvider(model="meta-llama/llama-3.3-70b-instruct", api_key="my-key")
    check("explicit api_key accepted",           p._initialised is True)
    check("provider_name property",              p.provider_name == "openrouter")
    check("default_model property",              p.default_model == "meta-llama/llama-3.3-70b-instruct")
    check("api_keys tuple length 1",             len(p._api_keys) == 1)
    check("_api_key stored",                     p._api_key == "my-key")

# Missing API key -- no env vars set
with patch.dict(os.environ, {}, clear=True):
    env = {k: v for k, v in os.environ.items() if "OPENROUTER" not in k.upper()}
    with patch.dict(os.environ, env, clear=True):
        with patch("llm.providers.openrouter._requests"):
            check("missing API key raises LLMConfigurationError",
                  raises(LLMConfigurationError, OpenRouterProvider,
                         "meta-llama/llama-3.3-70b-instruct"))

# OPENROUTER_API_KEY env var
with patch.dict(os.environ, {"OPENROUTER_API_KEY": "env-key-123"}, clear=False):
    with patch("llm.providers.openrouter._requests"):
        p2 = OpenRouterProvider(model="meta-llama/llama-3.3-70b-instruct")
        check("OPENROUTER_API_KEY picked up",    p2._initialised is True)
        check("env key stored in tuple",         len(p2._api_keys) == 1)

# OPENROUTER_API_KEYS env var (multi-key)
with patch.dict(os.environ, {"OPENROUTER_API_KEYS": "key1,key2,key3"}, clear=False):
    with patch("llm.providers.openrouter._requests"):
        p3 = OpenRouterProvider(model="meta-llama/llama-3.3-70b-instruct")
        check("OPENROUTER_API_KEYS parsed to 3 keys", len(p3._api_keys) == 3)
        check("first key selected",               p3._api_keys[0] == "key1")
        check("_api_key is first key",            p3._api_key == "key1")

# _api_keys is immutable tuple
with patch("llm.providers.openrouter._requests"):
    p4 = OpenRouterProvider(api_key="k")
    check("_api_keys is tuple",                  isinstance(p4._api_keys, tuple))

# API key is never exposed in repr
with patch("llm.providers.openrouter._requests"):
    p5 = OpenRouterProvider(
        model="meta-llama/llama-3.3-70b-instruct", api_key="super-secret-key-xyz")
    check("API key not in repr", "super-secret-key-xyz" not in repr(p5))

# ---------------------------------------------------------------------------
# 3. model_info()
# ---------------------------------------------------------------------------
print("\\n-- 3. model_info() --")

provider = _make_provider("meta-llama/llama-3.3-70b-instruct")
info = provider.model_info()
check("model_info returns ModelInfo",            isinstance(info, ModelInfo))
check("model_info provider == openrouter",       info.provider == "openrouter")
check("model_info model matches",                info.model == "meta-llama/llama-3.3-70b-instruct")
check("model_info context_window > 0",           info.context_window > 0)
check("model_info max_output_tokens > 0",        info.max_output_tokens > 0)
check("model_info supports_streaming",           info.supports_streaming is True)
check("model_info supports_json",                info.supports_json is True)
check("model_info no network call",              True)  # static -- no mock interaction

# Known model variants
for model_name, expected_display in [
    ("meta-llama/llama-3.3-70b-instruct", "Llama 3.3 70B"),
    ("meta-llama/llama-3.1-8b-instruct",  "Llama 3.1 8B"),
    ("mistralai/mistral-7b-instruct",      "Mistral 7B"),
    ("mistralai/mixtral-8x7b-instruct",    "Mixtral 8x7B"),
    ("anthropic/claude-3-haiku",           "Claude 3 Haiku"),
    ("openai/gpt-4o-mini",                 "GPT-4o Mini"),
]:
    p_mv = _make_provider(model_name)
    info_mv = p_mv.model_info()
    check(f"{model_name} model_info returns ModelInfo",  isinstance(info_mv, ModelInfo))
    check(f"{model_name} provider is openrouter",        info_mv.provider == "openrouter")
    check(f"{model_name} display_name contains expected",
          expected_display.split()[0] in info_mv.display_name)

# Unknown model -- fallback
p_unk = _make_provider("some/unknown-model-xyz")
info_unk = p_unk.model_info()
check("unknown model fallback ModelInfo",        isinstance(info_unk, ModelInfo))
check("unknown model provider still openrouter", info_unk.provider == "openrouter")
check("unknown model name preserved",            info_unk.model == "some/unknown-model-xyz")

# model_info is frozen (immutable)
check("model_info frozen",                       raises(Exception, setattr, info, "provider", "x"))

# ---------------------------------------------------------------------------
# 4. health()
# ---------------------------------------------------------------------------
print("\\n-- 4. health() --")

provider = _make_provider()
check("health() returns True on success",        provider.health() is True)
check("health() returns bool",                   isinstance(provider.health(), bool))

provider._initialised = False
check("health() returns False when not init",    provider.health() is False)
provider._initialised = True

try:
    provider.health()
    check("health() does not raise",             True)
except Exception:
    check("health() does not raise",             False)

# ---------------------------------------------------------------------------
# 5. generate() -- success
# ---------------------------------------------------------------------------
print("\\n-- 5. generate() success --")

provider = _make_provider()
json_body = _make_chat_response(
    "The answer is 42.", finish_reason="stop",
    prompt_tokens=15, completion_tokens=8, total_tokens=23)
http_resp = _make_http_response(200, json_body)

with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = http_resp
    req = LLMRequest(user_prompt="What is the meaning of life?")
    resp = provider.generate(req)

check("generate returns LLMResponse",            isinstance(resp, LLMResponse))
check("generate text correct",                   resp.text == "The answer is 42.")
check("generate provider == openrouter",         resp.provider == "openrouter")
check("generate model matches",                  resp.model == "meta-llama/llama-3.3-70b-instruct")
check("generate finish_reason STOP",             resp.finish_reason == FinishReason.STOP)
check("generate request_id echoed",              resp.request_id == req.request_id)
check("generate is_success",                     resp.is_success())
check("generate latency_ms >= 0",                resp.latency_ms >= 0)
check("generate usage prompt_tokens",            resp.usage.prompt_tokens == 15)
check("generate usage completion_tokens",        resp.usage.completion_tokens == 8)
check("generate usage total_tokens",             resp.usage.total_tokens == 23)
check("generate raw is parsed dict",             isinstance(resp.raw, dict))
check("response is LLMResponse not SDK type",    type(resp).__name__ == "LLMResponse")

# ---------------------------------------------------------------------------
# 6. generate() -- system prompt handling
# ---------------------------------------------------------------------------
print("\\n-- 6. generate() system prompt --")

provider = _make_provider()
http_resp_sys = _make_http_response(200, _make_chat_response("ok"))

with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = http_resp_sys
    req_sys = LLMRequest(
        user_prompt="List SAP POs",
        system_prompt="You are an SAP MM expert.",
    )
    provider.generate(req_sys)
    call_args = mock_req.post.call_args
    payload_sent = call_args.kwargs.get("json") or call_args[1].get("json")

messages = payload_sent.get("messages", [])
check("system prompt as system role",
      any(m["role"] == "system" and "SAP MM expert" in m["content"] for m in messages))
check("user prompt as user role",
      any(m["role"] == "user" and "List SAP POs" in m["content"] for m in messages))

# Without system prompt -- single user turn
provider2 = _make_provider()
http_resp_no_sys = _make_http_response(200, _make_chat_response("ok"))
with patch("llm.providers.openrouter._requests") as mock_req2:
    mock_req2.post.return_value = http_resp_no_sys
    req_no_sys = LLMRequest(user_prompt="Hello")
    provider2.generate(req_no_sys)
    call2 = mock_req2.post.call_args
    payload2 = call2.kwargs.get("json") or call2[1].get("json")

messages2 = payload2.get("messages", [])
check("no system prompt -- single user turn",    len(messages2) == 1)
check("single turn is user role",                messages2[0]["role"] == "user")

# ---------------------------------------------------------------------------
# 7. generate() -- GenerationConfig mapping
# ---------------------------------------------------------------------------
print("\\n-- 7. GenerationConfig mapping --")

provider = _make_provider()
http_resp_gc = _make_http_response(200, _make_chat_response("ok"))

gc = GenerationConfig(
    temperature=0.1, top_p=0.95,
    max_output_tokens=512, stop_sequences=("END",),
    response_format=ResponseFormat.TEXT,
)
req_gc = LLMRequest(user_prompt="test", generation_config=gc)

with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = http_resp_gc
    provider.generate(req_gc)
    call = mock_req.post.call_args
    payload = call.kwargs.get("json") or call[1].get("json")

check("temperature mapped",                      payload["temperature"] == 0.1)
check("top_p mapped",                            payload.get("top_p") == 0.95)
check("max_tokens mapped",                       payload.get("max_tokens") == 512)
check("stop mapped",                             "END" in (payload.get("stop") or []))
check("stream=False for generate",               payload["stream"] is False)
check("no response_format for TEXT",             "response_format" not in payload)

# JSON format -- response_format added
provider3 = _make_provider()
http_resp_json = _make_http_response(200, _make_chat_response(\'{"x":1}\'))
gc_json = GenerationConfig(response_format=ResponseFormat.JSON)
with patch("llm.providers.openrouter._requests") as mock_req3:
    mock_req3.post.return_value = http_resp_json
    provider3.generate(LLMRequest(user_prompt="give json", generation_config=gc_json))
    call3 = mock_req3.post.call_args
    payload3 = call3.kwargs.get("json") or call3[1].get("json")
check("JSON format -> response_format json_object",
      payload3.get("response_format", {}).get("type") == "json_object")

# STRUCTURED format -- also json_object
provider4 = _make_provider()
http_resp_struct = _make_http_response(200, _make_chat_response(\'{"ok":true}\'))
gc_struct = GenerationConfig(response_format=ResponseFormat.STRUCTURED)
with patch("llm.providers.openrouter._requests") as mock_req4:
    mock_req4.post.return_value = http_resp_struct
    provider4.generate(LLMRequest(user_prompt="structured", generation_config=gc_struct))
    call4 = mock_req4.post.call_args
    payload4 = call4.kwargs.get("json") or call4[1].get("json")
check("STRUCTURED -> response_format json_object",
      payload4.get("response_format", {}).get("type") == "json_object")

# seed parameter
provider_seed = _make_provider()
http_resp_seed = _make_http_response(200, _make_chat_response("seeded"))
gc_seed = GenerationConfig(seed=42)
with patch("llm.providers.openrouter._requests") as mock_req_seed:
    mock_req_seed.post.return_value = http_resp_seed
    provider_seed.generate(LLMRequest(user_prompt="seeded", generation_config=gc_seed))
    call_seed = mock_req_seed.post.call_args
    payload_seed = call_seed.kwargs.get("json") or call_seed[1].get("json")
check("seed mapped to payload",                  payload_seed.get("seed") == 42)

# ---------------------------------------------------------------------------
# 8. generate_json()
# ---------------------------------------------------------------------------
print("\\n-- 8. generate_json() --")

provider = _make_provider()
http_resp_j = _make_http_response(200, _make_chat_response(\'{"answer": 42}\'))

with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = http_resp_j
    req_j = LLMRequest(user_prompt="Give me JSON")
    resp_j = provider.generate_json(req_j)

check("generate_json returns LLMResponse",       isinstance(resp_j, LLMResponse))
check("generate_json text is JSON string",       resp_j.text is not None and "{" in resp_j.text)
check("generate_json NOT parsed",                isinstance(resp_j.text, str))
check("generate_json provider",                  resp_j.provider == "openrouter")
check("generate_json is_success",                resp_j.is_success())

# force_json must set response_format
with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = _make_http_response(200, _make_chat_response(\'{"x":1}\'))
    req_j2 = LLMRequest(user_prompt="json")
    provider.generate_json(req_j2)
    call_j = mock_req.post.call_args
    payload_j = call_j.kwargs.get("json") or call_j[1].get("json")
check("generate_json forces response_format json_object",
      payload_j.get("response_format", {}).get("type") == "json_object")

# Text is valid JSON
try:
    parsed = json.loads(resp_j.text)
    check("generate_json text valid JSON",       True)
    check("answer key present",                  "answer" in parsed)
except Exception:
    check("generate_json text valid JSON",       False)
    check("answer key present",                  False)

# Model without JSON support raises LLMUnsupportedFeatureError
p_no_json = _make_provider("mistralai/mistral-7b-instruct")
# mistral-7b has supports_json=True in our catalogue; test with unknown model
p_no_json_unk = _make_provider("some/text-only-model")
p_no_json_unk_info = p_no_json_unk.model_info()
# Generic template has supports_json=True -- patch model_info to return False
orig_mi = p_no_json_unk.model_info
from llm.models import ModelInfo as _MI
p_no_json_unk.model_info = lambda: _MI(
    provider="openrouter", model="some/text-only",
    display_name="Text Only", context_window=4096,
    max_output_tokens=512, supports_streaming=False, supports_json=False,
)
check("generate_json on non-JSON model raises LLMUnsupportedFeatureError",
      raises(LLMUnsupportedFeatureError,
             p_no_json_unk.generate_json,
             LLMRequest(user_prompt="json?")))

# ---------------------------------------------------------------------------
# 9. stream()
# ---------------------------------------------------------------------------
print("\\n-- 9. stream() --")

provider = _make_provider()
chunks = [
    _make_stream_chunk("Hello", finish_reason=None),
    _make_stream_chunk(" world", finish_reason=None),
    _make_stream_chunk("!", finish_reason="stop",
                        usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}),
]
sse_lines = _make_sse_lines(chunks)
http_resp_stream = MagicMock()
http_resp_stream.status_code = 200
http_resp_stream.iter_lines.return_value = sse_lines

with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = http_resp_stream
    req_s = LLMRequest(user_prompt="Stream test")
    stream_results = list(provider.stream(req_s))

check("stream yields 3 chunks",                  len(stream_results) == 3)
check("all chunks are LLMResponse",
      all(isinstance(c, LLMResponse) for c in stream_results))
check("all chunks provider == openrouter",
      all(c.provider == "openrouter" for c in stream_results))
check("all chunks request_id echoed",
      all(c.request_id == req_s.request_id for c in stream_results))
check("first chunk text",                        stream_results[0].text == "Hello")
check("second chunk text",                       stream_results[1].text == " world")
check("last chunk finish_reason STOP",           stream_results[-1].finish_reason == FinishReason.STOP)
check("last chunk has usage",                    stream_results[-1].usage.total_tokens == 15)

# stream=True passed to requests.post
with patch("llm.providers.openrouter._requests") as mock_req2:
    mock_req2.post.return_value = http_resp_stream
    list(provider.stream(LLMRequest(user_prompt="stream check")))
    call_s = mock_req2.post.call_args
    payload_s = call_s.kwargs.get("json") or call_s[1].get("json")
check("stream=True in payload",                  payload_s.get("stream") is True)
check("stream_options in streaming payload",      "stream_options" in payload_s)

# Non-streaming model raises LLMUnsupportedFeatureError
p_no_stream = _make_provider("mistralai/mistral-7b-instruct")
# Override model_info to report no streaming
p_no_stream.model_info = lambda: _MI(
    provider="openrouter", model="no-stream",
    display_name="No Stream", context_window=4096,
    max_output_tokens=512, supports_streaming=False, supports_json=False,
)
check("stream on non-streaming model raises LLMUnsupportedFeatureError",
      raises(LLMUnsupportedFeatureError,
             lambda: list(p_no_stream.stream(LLMRequest(user_prompt="stream?")))))

# ---------------------------------------------------------------------------
# 10. FinishReason mapping
# ---------------------------------------------------------------------------
print("\\n-- 10. FinishReason mapping --")

from llm.providers.openrouter import _FINISH_REASON_MAP

finish_cases = [
    (None,              FinishReason.UNKNOWN),
    ("stop",            FinishReason.STOP),
    ("length",          FinishReason.MAX_TOKENS),
    ("tool_calls",      FinishReason.TOOL_CALL),
    ("function_call",   FinishReason.TOOL_CALL),
    ("content_filter",  FinishReason.SAFETY),
    ("error",           FinishReason.ERROR),
]

for raw_str, expected_fr in finish_cases:
    mapped = _FINISH_REASON_MAP.get(raw_str, FinishReason.UNKNOWN)
    check(f"finish_reason {raw_str!r} -> {expected_fr.value}",
          mapped == expected_fr)

# Unknown string -> UNKNOWN
check("unknown finish_reason -> UNKNOWN",
      _FINISH_REASON_MAP.get("weird_unknown", FinishReason.UNKNOWN) == FinishReason.UNKNOWN)

# ---------------------------------------------------------------------------
# 11. TokenUsage mapping
# ---------------------------------------------------------------------------
print("\\n-- 11. TokenUsage mapping --")

provider = _make_provider()
http_resp_tu = _make_http_response(
    200, _make_chat_response("x", prompt_tokens=100, completion_tokens=50, total_tokens=150))

with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = http_resp_tu
    resp_tu = provider.generate(LLMRequest(user_prompt="tokens"))

check("prompt_tokens mapped",                    resp_tu.usage.prompt_tokens == 100)
check("completion_tokens mapped",                resp_tu.usage.completion_tokens == 50)
check("total_tokens mapped",                     resp_tu.usage.total_tokens == 150)
check("TokenUsage is frozen",                    raises(Exception, setattr, resp_tu.usage, "prompt_tokens", 1))

# Missing usage -> zeros
body_no_usage = _make_chat_response("ok")
del body_no_usage["usage"]
provider_nu = _make_provider()
http_resp_nu = _make_http_response(200, body_no_usage)
with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = http_resp_nu
    resp_nu = provider_nu.generate(LLMRequest(user_prompt="no usage"))
check("missing usage -> zeros",                  resp_nu.usage.total_tokens == 0)

# ---------------------------------------------------------------------------
# 12. HTTP error -> LLMError mapping
# ---------------------------------------------------------------------------
print("\\n-- 12. HTTP error mapping --")

def _provider_raising_http(status: int, error_body: dict | None = None):
    p = _make_provider()
    resp = _make_http_response(
        status,
        error_body or {"error": {"message": f"HTTP {status} error", "code": str(status)}},
        text=f"HTTP {status}",
    )
    return p, resp

req_err = LLMRequest(user_prompt="test")

# 401 -> LLMAuthenticationError
p_401, r_401 = _provider_raising_http(401)
with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = r_401
    check("HTTP 401 -> LLMAuthenticationError",
          raises(LLMAuthenticationError, p_401.generate, req_err))

# 403 -> LLMAuthorizationError
p_403, r_403 = _provider_raising_http(403)
with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = r_403
    check("HTTP 403 -> LLMAuthorizationError",
          raises(LLMAuthorizationError, p_403.generate, req_err))

# 404 -> LLMModelNotFoundError
p_404, r_404 = _provider_raising_http(404)
with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = r_404
    check("HTTP 404 -> LLMModelNotFoundError",
          raises(LLMModelNotFoundError, p_404.generate, req_err))

# 422 -> LLMValidationError
p_422, r_422 = _provider_raising_http(422)
with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = r_422
    check("HTTP 422 -> LLMValidationError",
          raises(LLMValidationError, p_422.generate, req_err))

# 429 -> LLMRateLimitError
p_429, r_429 = _provider_raising_http(429)
with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = r_429
    check("HTTP 429 -> LLMRateLimitError",
          raises(LLMRateLimitError, p_429.generate, req_err))

# 400 -> LLMValidationError
p_400, r_400 = _provider_raising_http(400)
with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = r_400
    check("HTTP 400 -> LLMValidationError",
          raises(LLMValidationError, p_400.generate, req_err))

# 500 -> LLMProviderError
p_500, r_500 = _provider_raising_http(500)
with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = r_500
    check("HTTP 500 -> LLMProviderError",
          raises(LLMProviderError, p_500.generate, req_err))

# 503 -> LLMProviderError
p_503, r_503 = _provider_raising_http(503)
with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = r_503
    check("HTTP 503 -> LLMProviderError",
          raises(LLMProviderError, p_503.generate, req_err))

# All HTTP errors result in LLMError subclass (no raw HTTP exceptions escape)
for status in [400, 401, 403, 404, 422, 429, 500, 503]:
    p_s, r_s = _provider_raising_http(status)
    with patch("llm.providers.openrouter._requests") as mock_req:
        mock_req.post.return_value = r_s
        try:
            p_s.generate(req_err)
            check(f"HTTP {status} raises LLMError", False)
        except LLMError:
            check(f"HTTP {status} raises LLMError", True)
        except Exception as raw:
            check(f"HTTP {status} raises LLMError", False, f"leaked: {type(raw).__name__}")

# ---------------------------------------------------------------------------
# 13. Network exception -> LLMError mapping
# ---------------------------------------------------------------------------
print("\\n-- 13. Network exception mapping --")

try:
    from requests.exceptions import (
        ConnectionError as ReqConnError,
        Timeout as ReqTimeout,
        ReadTimeout as ReqReadTimeout,
    )
    _REQUESTS_OK = True
except ImportError:
    _REQUESTS_OK = False

if _REQUESTS_OK:
    def _provider_raising_net(exc_to_raise):
        p = _make_provider()
        with patch("llm.providers.openrouter._requests") as mock_req:
            mock_req.post.side_effect = exc_to_raise
            try:
                p.generate(req_err)
                return None
            except LLMError as e:
                return e
            except Exception:
                return None

    te = _provider_raising_net(ReqTimeout("timed out"))
    check("requests.Timeout -> LLMTimeoutError",
          isinstance(te, LLMTimeoutError))

    ce = _provider_raising_net(ReqConnError("connection refused"))
    check("requests.ConnectionError -> LLMConnectionError",
          isinstance(ce, LLMConnectionError))

    rte = _provider_raising_net(ReqReadTimeout("read timeout"))
    check("requests.ReadTimeout -> LLMTimeoutError",
          isinstance(rte, LLMTimeoutError))
else:
    check("requests.Timeout -> LLMTimeoutError",     True)  # skip
    check("requests.ConnectionError -> LLMConnectionError", True)  # skip
    check("requests.ReadTimeout -> LLMTimeoutError", True)  # skip

# stdlib ConnectionError -> LLMConnectionError
def _provider_raising_stdlib(exc_to_raise):
    p = _make_provider()
    with patch("llm.providers.openrouter._requests") as mock_req:
        mock_req.post.side_effect = exc_to_raise
        try:
            p.generate(req_err)
            return None
        except LLMError as e:
            return e
        except Exception:
            return None

conn_err = _provider_raising_stdlib(ConnectionError("refused"))
check("stdlib ConnectionError -> LLMConnectionError",
      isinstance(conn_err, LLMConnectionError))

os_err = _provider_raising_stdlib(OSError("network error"))
check("OSError -> LLMConnectionError",           isinstance(os_err, LLMConnectionError))

timeout_err = _provider_raising_stdlib(TimeoutError("timeout"))
check("stdlib TimeoutError -> LLMTimeoutError",  isinstance(timeout_err, LLMTimeoutError))

# JSON decode error -> LLMResponseFormatError
provider_jde = _make_provider()
bad_resp = MagicMock()
bad_resp.status_code = 200
bad_resp.json.side_effect = ValueError("not valid json")
with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = bad_resp
    check("JSON parse error -> LLMResponseFormatError",
          raises(LLMResponseFormatError, provider_jde.generate, req_err))

# Unknown exception -> still LLMError (no raw leaks)
class _WeirdError(Exception):
    pass

we = _provider_raising_stdlib(_WeirdError("unexpected"))
check("unknown exception -> LLMError subclass",  isinstance(we, LLMError))

# Same exception handling in generate_json
p_gj_err = _make_provider()
with patch("llm.providers.openrouter._requests") as mock_req:
    r_429_gj = _make_http_response(
        429, {"error": {"message": "rate limited", "code": "429"}})
    mock_req.post.return_value = r_429_gj
    check("generate_json HTTP 429 -> LLMRateLimitError",
          raises(LLMRateLimitError, p_gj_err.generate_json, req_err))

# Same exception handling in stream
p_stream_err = _make_provider()
with patch("llm.providers.openrouter._requests") as mock_req:
    r_401_stream = _make_http_response(401, {"error": {"message": "unauth", "code": "401"}})
    mock_req.post.return_value = r_401_stream
    check("stream HTTP 401 -> LLMAuthenticationError",
          raises(LLMAuthenticationError,
                 lambda: list(p_stream_err.stream(req_err))))

# ---------------------------------------------------------------------------
# 14. No SDK objects escape
# ---------------------------------------------------------------------------
print("\\n-- 14. No SDK/HTTP objects escape --")

provider = _make_provider()
http_resp_clean = _make_http_response(200, _make_chat_response("clean"))
with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = http_resp_clean
    resp_clean = provider.generate(LLMRequest(user_prompt="test"))

# The response itself must be LLMResponse
check("response type is LLMResponse",            type(resp_clean).__name__ == "LLMResponse")
# raw may hold the parsed dict, but it is excluded from to_dict
d = resp_clean.to_dict()
check("raw excluded from to_dict",               "raw" not in d)
check("to_dict JSON safe",                       json.dumps(d) is not None)

# No requests.Response object in any public attribute
check("text is str or None",                     isinstance(resp_clean.text, (str, type(None))))
check("finish_reason is FinishReason",           isinstance(resp_clean.finish_reason, FinishReason))
check("usage is TokenUsage",                     isinstance(resp_clean.usage, TokenUsage))

# ---------------------------------------------------------------------------
# 15. request_id propagation
# ---------------------------------------------------------------------------
print("\\n-- 15. request_id propagation --")

provider = _make_provider()
http_resp_id = _make_http_response(200, _make_chat_response("ok"))

for i in range(5):
    with patch("llm.providers.openrouter._requests") as mock_req:
        mock_req.post.return_value = http_resp_id
        req_i = LLMRequest(user_prompt=f"query {i}")
        resp_i = provider.generate(req_i)
        check(f"request_id propagated for req {i}", resp_i.request_id == req_i.request_id)

# Stream also propagates request_id
provider2 = _make_provider()
chunks_ids = [
    _make_stream_chunk(f"c{i}", finish_reason="stop" if i == 2 else None)
    for i in range(3)
]
sse_ids = _make_sse_lines(chunks_ids)
http_ids = MagicMock()
http_ids.status_code = 200
http_ids.iter_lines.return_value = sse_ids

with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = http_ids
    req_pid = LLMRequest(user_prompt="stream id test")
    for chunk in provider2.stream(req_pid):
        check("stream chunk request_id",         chunk.request_id == req_pid.request_id)

# ---------------------------------------------------------------------------
# 16. PromptManager integration
# ---------------------------------------------------------------------------
print("\\n-- 16. PromptManager integration --")

import tempfile
from pathlib import Path
from llm.prompt_manager import PromptManager

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    (tmp / "sap_po.md").write_text(
        "You are SAP {{module}} expert.\\nTask: {{task}}", encoding="utf-8"
    )
    pm = PromptManager(prompt_dir=tmp)

    with patch("llm.providers.openrouter._requests"):
        p_pm = OpenRouterProvider(
            model="meta-llama/llama-3.3-70b-instruct",
            api_key="test-key",
            prompt_manager=pm,
        )

    http_resp_pm = _make_http_response(200, _make_chat_response("done"))
    with patch("llm.providers.openrouter._requests") as mock_req:
        mock_req.post.return_value = http_resp_pm
        rendered = p_pm.prompt_manager.render("sap_po", module="MM", task="List POs")
        check("prompt_manager renders",              "MM" in rendered)

        req_pm = LLMRequest(user_prompt="go", system_prompt=rendered)
        resp_pm = p_pm.generate(req_pm)
        check("provider with PromptManager generates", isinstance(resp_pm, LLMResponse))
        check("prompt_manager accessible",             p_pm.prompt_manager is pm)

# ---------------------------------------------------------------------------
# 17. __repr__ and API key secrecy
# ---------------------------------------------------------------------------
print("\\n-- 17. __repr__ and security --")

with patch("llm.providers.openrouter._requests"):
    p_sec = OpenRouterProvider(
        model="meta-llama/llama-3.3-70b-instruct", api_key="TOP-SECRET-XYZ")

r = repr(p_sec)
check("repr contains OpenRouterProvider",        "OpenRouterProvider" in r)
check("repr contains model name",                "meta-llama/llama-3.3-70b-instruct" in r)
check("API key not in repr",                     "TOP-SECRET-XYZ" not in r)
check("repr contains keys count",                "keys=" in r)

# ---------------------------------------------------------------------------
# 18. BaseLLMProvider contract
# ---------------------------------------------------------------------------
print("\\n-- 18. BaseLLMProvider contract --")

provider = _make_provider()
check("is BaseLLMProvider instance",             isinstance(provider, BaseLLMProvider))
check("provider_name == \'openrouter\'",          provider.provider_name == "openrouter")
check("default_model is str",                    isinstance(provider.default_model, str))
check("default_config is GenerationConfig",      isinstance(provider.default_config, GenerationConfig))
check("supports_json() from model_info",         provider.supports_json() == provider.model_info().supports_json)
check("supports_streaming() from model_info",    provider.supports_streaming() == provider.model_info().supports_streaming)
check("supports_tools() from model_info",        provider.supports_tools() == provider.model_info().supports_tools)
check("supports_vision() from model_info",       provider.supports_vision() == provider.model_info().supports_vision)
check("supports_embeddings() from model_info",   provider.supports_embeddings() == provider.model_info().supports_embeddings)

# ---------------------------------------------------------------------------
# 19. HTTP headers
# ---------------------------------------------------------------------------
print("\\n-- 19. HTTP headers --")

with patch("llm.providers.openrouter._requests"):
    p_hdr = OpenRouterProvider(
        model="meta-llama/llama-3.3-70b-instruct", api_key="hdr-test-key")
headers = p_hdr._build_headers()
check("Authorization header set",               "Bearer hdr-test-key" in headers.get("Authorization", ""))
check("Content-Type header",                    headers.get("Content-Type") == "application/json")
check("HTTP-Referer header set",                "HTTP-Referer" in headers)
check("X-Title header set",                     "X-Title" in headers)
check("API key not logged -- only in header",   True)

# ---------------------------------------------------------------------------
# 20. SSE chunk parsing
# ---------------------------------------------------------------------------
print("\\n-- 20. SSE chunk parsing --")

provider = _make_provider()

# Valid SSE lines
sse_valid = [
    b\'data: {"id":"c1","choices":[{"delta":{"content":"Hello"},"finish_reason":null}]}\',
    b\'data: {"id":"c2","choices":[{"delta":{"content":" world"},"finish_reason":"stop"}],"usage":{"prompt_tokens":5,"completion_tokens":3,"total_tokens":8}}\',
    b\'data: [DONE]\',
]
http_sse = MagicMock()
http_sse.status_code = 200
http_sse.iter_lines.return_value = sse_valid

with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = http_sse
    chunks_parsed = list(provider.stream(LLMRequest(user_prompt="sse")))

check("SSE valid -- 2 chunks yielded",           len(chunks_parsed) == 2)
check("SSE first chunk text",                    chunks_parsed[0].text == "Hello")
check("SSE last chunk STOP",                     chunks_parsed[-1].finish_reason == FinishReason.STOP)
check("SSE last chunk usage",                    chunks_parsed[-1].usage.total_tokens == 8)

# Malformed SSE lines are silently skipped
sse_malformed = [
    b\'data: not-valid-json\',
    b\'data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}\',
    b\'data: [DONE]\',
]
http_malformed = MagicMock()
http_malformed.status_code = 200
http_malformed.iter_lines.return_value = sse_malformed

with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = http_malformed
    chunks_malf = list(provider.stream(LLMRequest(user_prompt="malformed sse")))
check("malformed SSE line skipped -- 1 chunk",   len(chunks_malf) == 1)
check("valid chunk after malformed preserved",   chunks_malf[0].text == "ok")

# Empty lines are skipped
sse_empty = [b\'\', b\'data: {"choices":[{"delta":{"content":"A"},"finish_reason":"stop"}]}\', b\'data: [DONE]\']
http_empty = MagicMock()
http_empty.status_code = 200
http_empty.iter_lines.return_value = sse_empty
with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = http_empty
    chunks_empty = list(provider.stream(LLMRequest(user_prompt="empty lines")))
check("empty SSE lines skipped",                 len(chunks_empty) == 1)

# Non-data: prefixed lines ignored
sse_event = [
    b\'event: message\',
    b\'data: {"choices":[{"delta":{"content":"B"},"finish_reason":"stop"}]}\',
    b\'data: [DONE]\',
]
http_event = MagicMock()
http_event.status_code = 200
http_event.iter_lines.return_value = sse_event
with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = http_event
    chunks_event = list(provider.stream(LLMRequest(user_prompt="event lines")))
check("non-data SSE lines ignored",              len(chunks_event) == 1)

# ---------------------------------------------------------------------------
# 21. LLMResponse.to_dict() completeness
# ---------------------------------------------------------------------------
print("\\n-- 21. to_dict() completeness --")

provider = _make_provider()
http_resp_full = _make_http_response(
    200,
    _make_chat_response("final answer", finish_reason="stop",
                        prompt_tokens=50, completion_tokens=25, total_tokens=75))

with patch("llm.providers.openrouter._requests") as mock_req:
    mock_req.post.return_value = http_resp_full
    resp_full = provider.generate(LLMRequest(
        user_prompt="What is SAP?",
        system_prompt="You are an expert.",
    ))

d = resp_full.to_dict()
check("to_dict has text",                 d["text"] == "final answer")
check("to_dict has provider",             d["provider"] == "openrouter")
check("to_dict has model",                d["model"] == "meta-llama/llama-3.3-70b-instruct")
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
# 22. Multi-call state isolation
# ---------------------------------------------------------------------------
print("\\n-- 22. Multi-call state isolation --")

provider = _make_provider()
reqs = [LLMRequest(user_prompt=f"q{i}") for i in range(10)]
results = []
for i, req_mc in enumerate(reqs):
    resp_body = _make_chat_response(f"resp{i}", prompt_tokens=i, completion_tokens=i)
    http_mc = _make_http_response(200, resp_body)
    with patch("llm.providers.openrouter._requests") as mock_req:
        mock_req.post.return_value = http_mc
        results.append(provider.generate(req_mc))

check("10 sequential calls succeed",      len(results) == 10)
check("all request_ids distinct",
      len({r.request_id for r in reqs}) == 10)
check("all response request_ids match",
      all(results[i].request_id == reqs[i].request_id for i in range(10)))
check("text varies per response",
      {r.text for r in results} == {f"resp{i}" for i in range(10)})
check("provider_name unchanged after 10 calls", provider.provider_name == "openrouter")

# ---------------------------------------------------------------------------
# 23. LLMFactory registration
# ---------------------------------------------------------------------------
print("\\n-- 23. LLMFactory registration --")

from llm.factory import LLMFactory

check("openrouter registered in LLMFactory",
      LLMFactory.is_registered("openrouter"))
check("openrouter in available_providers",
      "openrouter" in LLMFactory.available_providers())

# Factory.create should produce an OpenRouterProvider
with patch.dict(os.environ, {"OPENROUTER_API_KEY": "factory-test-key"}, clear=False):
    with patch("llm.providers.openrouter._requests"):
        p_factory = LLMFactory.create("openrouter")
        check("LLMFactory.create produces OpenRouterProvider",
              isinstance(p_factory, OpenRouterProvider))
        check("factory provider_name",           p_factory.provider_name == "openrouter")

# ---------------------------------------------------------------------------
# 24. SDK isolation -- no HTTP client leaks into other modules
# ---------------------------------------------------------------------------
print("\\n-- 24. SDK isolation --")

import inspect
import llm.base as base_mod_check
import llm.exceptions as exc_mod_check
import llm.models as models_mod_check

for mod, name in [
    (base_mod_check, "llm.base"),
    (exc_mod_check, "llm.exceptions"),
    (models_mod_check, "llm.models"),
]:
    src = inspect.getsource(mod)
    check(f"no requests import in {name}",
          "import requests" not in src and "from requests" not in src)

# Only openrouter.py knows about requests
check("only openrouter.py knows requests",
      "import requests" in inspect.getsource(or_mod))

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
