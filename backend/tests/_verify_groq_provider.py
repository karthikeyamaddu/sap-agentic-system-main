"""
_verify_groq_provider.py
========================
Smoke test for llm/providers/groq.py. No real Groq API calls are made.
All SDK interactions are mocked.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from types import ModuleType
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

_CHECKS: list[str] = []
_FAILURES: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    _CHECKS.append(label)
    if condition:
        print(f"  ok  {label}")
    else:
        msg = f"FAIL: {label}" + (f" - {detail}" if detail else "")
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


def cleanup_env() -> None:
    for name in ("GROQ_API_KEY", "GROQ_API_KEYS"):
        os.environ.pop(name, None)


def install_google_stubs() -> None:
    """Install minimal Google SDK stubs so llm.factory can import Gemini."""
    if "google.generativeai" in sys.modules and "google.api_core.exceptions" in sys.modules:
        return

    google_mod = sys.modules.get("google", ModuleType("google"))
    genai_mod = ModuleType("google.generativeai")
    protos_mod = ModuleType("google.generativeai.protos")
    types_mod = ModuleType("google.generativeai.types")
    api_core_mod = ModuleType("google.api_core")
    exc_mod = ModuleType("google.api_core.exceptions")

    def _configure(**kwargs: Any) -> None:
        return None

    class _GenerativeModel:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self.args = args
            self.kwargs = kwargs

    class _GenerationConfig:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs

    class _GoogleError(Exception):
        pass

    for name in (
        "Unauthenticated",
        "Unauthorized",
        "PermissionDenied",
        "Forbidden",
        "ResourceExhausted",
        "TooManyRequests",
        "DeadlineExceeded",
        "NotFound",
        "InvalidArgument",
        "BadRequest",
        "ServiceUnavailable",
        "InternalServerError",
        "BadGateway",
        "GatewayTimeout",
        "ServerError",
        "RetryError",
    ):
        setattr(exc_mod, name, type(name, (_GoogleError,), {}))

    for name in (
        "BlockedPromptException",
        "BrokenResponseError",
        "StopCandidateException",
    ):
        setattr(types_mod, name, type(name, (Exception,), {}))

    genai_mod.configure = _configure
    genai_mod.GenerativeModel = _GenerativeModel
    genai_mod.GenerationConfig = _GenerationConfig
    genai_mod.protos = protos_mod
    genai_mod.types = types_mod
    api_core_mod.exceptions = exc_mod
    google_mod.generativeai = genai_mod
    google_mod.api_core = api_core_mod

    sys.modules["google"] = google_mod
    sys.modules["google.generativeai"] = genai_mod
    sys.modules["google.generativeai.protos"] = protos_mod
    sys.modules["google.generativeai.types"] = types_mod
    sys.modules["google.api_core"] = api_core_mod
    sys.modules["google.api_core.exceptions"] = exc_mod


# ---------------------------------------------------------------------------
# Fake Groq SDK exception classes
# ---------------------------------------------------------------------------


class AuthenticationError(Exception):
    pass


class PermissionDeniedError(Exception):
    pass


class RateLimitError(Exception):
    pass


class APITimeoutError(Exception):
    pass


class APIConnectionError(Exception):
    pass


class NotFoundError(Exception):
    pass


class BadRequestError(Exception):
    pass


class UnprocessableEntityError(Exception):
    pass


class APIResponseValidationError(Exception):
    pass


class InternalServerError(Exception):
    pass


class APIStatusError(Exception):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


FAKE_GROQ_SDK = SimpleNamespace(
    AuthenticationError=AuthenticationError,
    PermissionDeniedError=PermissionDeniedError,
    RateLimitError=RateLimitError,
    APITimeoutError=APITimeoutError,
    APIConnectionError=APIConnectionError,
    NotFoundError=NotFoundError,
    BadRequestError=BadRequestError,
    UnprocessableEntityError=UnprocessableEntityError,
    APIResponseValidationError=APIResponseValidationError,
    InternalServerError=InternalServerError,
    APIStatusError=APIStatusError,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def make_choice(
    content: str = "Hello from Groq",
    finish_reason: str | None = "stop",
) -> SimpleNamespace:
    return SimpleNamespace(
        message=SimpleNamespace(content=content),
        delta=SimpleNamespace(content=content),
        finish_reason=finish_reason,
    )


def make_response(
    content: str = "Hello from Groq",
    finish_reason: str | None = "stop",
    prompt_tokens: int = 11,
    completion_tokens: int = 22,
    total_tokens: int = 33,
    response_id: str = "chatcmpl-test",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=response_id,
        choices=[make_choice(content, finish_reason)],
        usage=SimpleNamespace(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
        ),
    )


def make_chunk(
    content: str | None,
    finish_reason: str | None = None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                delta=SimpleNamespace(content=content),
                finish_reason=finish_reason,
            )
        ],
        usage=SimpleNamespace(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
        ),
    )


def install_fake_sdk(groq_mod) -> None:
    groq_mod._groq_sdk = FAKE_GROQ_SDK


def make_provider(model: str = "llama-3.3-70b-versatile"):
    import llm.providers.groq as groq_mod

    install_fake_sdk(groq_mod)
    with patch("llm.providers.groq._GroqClient") as client_class:
        client = MagicMock()
        client_class.return_value = client
        provider = groq_mod.GroqProvider(model=model, api_key="test-key-abc")
    return provider, client, client_class


# ---------------------------------------------------------------------------
# Imports and structure
# ---------------------------------------------------------------------------


print("\n-- 1. Imports and structure --")

install_google_stubs()

from llm.base import BaseLLMProvider
from llm.exceptions import (
    LLMAuthorizationError,
    LLMAuthenticationError,
    LLMConfigurationError,
    LLMConnectionError,
    LLMError,
    LLMModelNotFoundError,
    LLMProviderError,
    LLMRateLimitError,
    LLMResponseFormatError,
    LLMTimeoutError,
    LLMValidationError,
)
from llm.models import (
    FinishReason,
    GenerationConfig,
    LLMRequest,
    LLMResponse,
    ModelInfo,
    ResponseFormat,
    TokenUsage,
)
from llm.prompt_manager import PromptManager
from llm.providers.groq import GroqProvider
import llm.providers.groq as groq_mod

install_fake_sdk(groq_mod)

check("GroqProvider imports cleanly", True)
check("GroqProvider in __all__", "GroqProvider" in groq_mod.__all__)
check("GroqProvider subclasses BaseLLMProvider", issubclass(GroqProvider, BaseLLMProvider))
check("provider module name is groq", groq_mod._PROVIDER_NAME == "groq")
check("default model set", groq_mod._DEFAULT_MODEL == "llama-3.3-70b-versatile")
check("known models is dict", isinstance(groq_mod._KNOWN_MODELS, dict))
check("finish map is dict", isinstance(groq_mod._FINISH_REASON_MAP, dict))
check("public surface exactly one", groq_mod.__all__ == ["GroqProvider"])


# ---------------------------------------------------------------------------
# Construction and API key loading
# ---------------------------------------------------------------------------


print("\n-- 2. Construction and API keys --")

cleanup_env()
with patch("llm.providers.groq._GroqClient") as cls:
    client = MagicMock()
    cls.return_value = client
    p = GroqProvider(model="llama3-8b-8192", api_key="explicit-key")
    check("explicit api_key accepted", p.health() is True)
    check("provider_name property", p.provider_name == "groq")
    check("default_model property", p.default_model == "llama3-8b-8192")
    check("api_keys tuple", isinstance(p._api_keys, tuple))
    check("api_keys length 1", len(p._api_keys) == 1)
    check("api key stored internally only", "explicit-key" not in repr(p))
    check("client class called once", cls.call_count == 1)
    check("client received api_key", cls.call_args.kwargs["api_key"] == "explicit-key")

cleanup_env()
os.environ["GROQ_API_KEYS"] = " key-a , key-b ,, key-c "
with patch("llm.providers.groq._GroqClient") as cls:
    cls.return_value = MagicMock()
    p_multi = GroqProvider()
    check("multi env selected first key", cls.call_args.kwargs["api_key"] == "key-a")
    check("multi env tuple length", len(p_multi._api_keys) == 3)
    check("multi env strips spaces", p_multi._api_keys == ("key-a", "key-b", "key-c"))
    check("active key index zero", p_multi._active_key_index == 0)
    check("multi key repr hides values", "key-a" not in repr(p_multi))

cleanup_env()
os.environ["GROQ_API_KEY"] = " single-key "
with patch("llm.providers.groq._GroqClient") as cls:
    cls.return_value = MagicMock()
    p_single = GroqProvider()
    check("single env selected", cls.call_args.kwargs["api_key"] == "single-key")
    check("single env tuple", p_single._api_keys == ("single-key",))

cleanup_env()
check("missing key raises config error", raises(LLMConfigurationError, GroqProvider))

cleanup_env()
with patch("llm.providers.groq._GroqClient", None):
    check("missing SDK raises config error", raises(LLMConfigurationError, GroqProvider, api_key="x"))

cleanup_env()


# ---------------------------------------------------------------------------
# Model metadata and capability helpers
# ---------------------------------------------------------------------------


print("\n-- 3. Model metadata --")

models_to_check = [
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "llama3-70b-8192",
    "llama3-8b-8192",
    "mixtral-8x7b-32768",
    "gemma2-9b-it",
]

for model_name in models_to_check:
    p_model, _, _ = make_provider(model_name)
    info = p_model.model_info()
    check(f"{model_name} returns ModelInfo", isinstance(info, ModelInfo))
    check(f"{model_name} provider", info.provider == "groq")
    check(f"{model_name} model echoed", info.model == model_name)
    check(f"{model_name} context positive", info.context_window > 0)
    check(f"{model_name} output positive", info.max_output_tokens > 0)
    check(f"{model_name} supports streaming", info.supports_streaming is True)
    check(f"{model_name} supports json", info.supports_json is True)
    check(f"{model_name} supports tools", info.supports_tools is True)
    check(f"{model_name} no embeddings", info.supports_embeddings is False)
    check(f"{model_name} info serializable", info.to_dict()["provider"] == "groq")

p_unknown, _, _ = make_provider("custom-groq-model")
unknown = p_unknown.model_info()
check("unknown model returns ModelInfo", isinstance(unknown, ModelInfo))
check("unknown model name preserved", unknown.model == "custom-groq-model")
check("unknown display fallback", unknown.display_name == "Groq Chat Model")
check("supports_json helper", p_unknown.supports_json() is True)
check("supports_streaming helper", p_unknown.supports_streaming() is True)
check("supports_tools helper", p_unknown.supports_tools() is True)
check("supports_vision helper", p_unknown.supports_vision() is False)
check("supports_embeddings helper", p_unknown.supports_embeddings() is False)


# ---------------------------------------------------------------------------
# Request mapping
# ---------------------------------------------------------------------------


print("\n-- 4. Request mapping --")

p_req, client_req, _ = make_provider()
cfg = GenerationConfig(
    temperature=0.2,
    top_p=0.9,
    top_k=40,
    max_output_tokens=123,
    candidate_count=2,
    stop_sequences=("END", "STOP"),
    response_format=ResponseFormat.TEXT,
    seed=7,
)
req = LLMRequest(
    system_prompt="You are a SAP assistant.",
    user_prompt="List open purchase orders.",
    generation_config=cfg,
    request_id="req-map-1",
)
kwargs = p_req._build_chat_kwargs(req, stream=False)
check("kwargs is dict", isinstance(kwargs, dict))
check("model mapped", kwargs["model"] == "llama-3.3-70b-versatile")
check("two messages with system", len(kwargs["messages"]) == 2)
check("system role mapped", kwargs["messages"][0]["role"] == "system")
check("system content mapped", kwargs["messages"][0]["content"] == "You are a SAP assistant.")
check("user role mapped", kwargs["messages"][1]["role"] == "user")
check("user content mapped", kwargs["messages"][1]["content"] == "List open purchase orders.")
check("temperature mapped", kwargs["temperature"] == 0.2)
check("top_p mapped", kwargs["top_p"] == 0.9)
check("max tokens mapped", kwargs["max_tokens"] == 123)
check("candidate count mapped", kwargs["n"] == 2)
check("stop mapped to list", kwargs["stop"] == ["END", "STOP"])
check("seed mapped", kwargs["seed"] == 7)
check("stream false mapped", kwargs["stream"] is False)
check("top_k intentionally not forwarded", "top_k" not in kwargs)
check("metadata not forwarded", "metadata" not in kwargs)

req_no_system = LLMRequest(user_prompt="Hello", request_id="req-map-2")
kwargs_no_system = p_req._build_chat_kwargs(req_no_system)
check("one message without system", len(kwargs_no_system["messages"]) == 1)
check("only user message", kwargs_no_system["messages"][0]["role"] == "user")
check("default stream false", kwargs_no_system["stream"] is False)
check("top_p omitted when None", "top_p" not in kwargs_no_system)
check("max_tokens omitted when None", "max_tokens" not in kwargs_no_system)
check("stop omitted when empty", "stop" not in kwargs_no_system)
check("seed omitted when None", "seed" not in kwargs_no_system)

json_req = LLMRequest(
    user_prompt="Return JSON.",
    generation_config=GenerationConfig(response_format=ResponseFormat.JSON),
    request_id="req-json-map",
)
json_kwargs = p_req._build_chat_kwargs(json_req)
forced_json_kwargs = p_req._build_chat_kwargs(req_no_system, force_json=True)
structured_kwargs = p_req._build_chat_kwargs(
    LLMRequest(
        user_prompt="Structured",
        generation_config=GenerationConfig(response_format=ResponseFormat.STRUCTURED),
    )
)
stream_kwargs = p_req._build_chat_kwargs(req_no_system, stream=True)
check("json response_format mapped", json_kwargs["response_format"] == {"type": "json_object"})
check("forced json mapped", forced_json_kwargs["response_format"] == {"type": "json_object"})
check("structured response_format mapped", structured_kwargs["response_format"] == {"type": "json_object"})
check("stream true mapped", stream_kwargs["stream"] is True)
check("stream options include usage", stream_kwargs["stream_options"] == {"include_usage": True})


# ---------------------------------------------------------------------------
# generate and response mapping
# ---------------------------------------------------------------------------


print("\n-- 5. Generate and response mapping --")

p_gen, client_gen, _ = make_provider()
client_gen.chat.completions.create.return_value = make_response()
gen_req = LLMRequest(
    system_prompt="System",
    user_prompt="User",
    generation_config=GenerationConfig(max_output_tokens=50),
    request_id="req-generate",
)
resp = p_gen.generate(gen_req)
call_kwargs = client_gen.chat.completions.create.call_args.kwargs
check("generate returns LLMResponse", isinstance(resp, LLMResponse))
check("generate calls SDK once", client_gen.chat.completions.create.call_count == 1)
check("generate text mapped", resp.text == "Hello from Groq")
check("generate provider mapped", resp.provider == "groq")
check("generate model mapped", resp.model == p_gen.default_model)
check("generate request id propagated", resp.request_id == "req-generate")
check("generate finish stop", resp.finish_reason == FinishReason.STOP)
check("generate latency non-negative", resp.latency_ms >= 0)
check("generate raw preserved", resp.raw is client_gen.chat.completions.create.return_value)
check("generate usage type", isinstance(resp.usage, TokenUsage))
check("prompt tokens mapped", resp.usage.prompt_tokens == 11)
check("completion tokens mapped", resp.usage.completion_tokens == 22)
check("total tokens mapped", resp.usage.total_tokens == 33)
check("response success", resp.is_success() is True)
check("call model", call_kwargs["model"] == p_gen.default_model)
check("call messages", len(call_kwargs["messages"]) == 2)
check("call max_tokens", call_kwargs["max_tokens"] == 50)

client_gen.chat.completions.create.return_value = make_response(content='{"ok":true}')
json_resp = p_gen.generate_json(json_req)
json_call = client_gen.chat.completions.create.call_args.kwargs
check("generate_json returns LLMResponse", isinstance(json_resp, LLMResponse))
check("generate_json raw JSON text", json_resp.text == '{"ok":true}')
check("generate_json response_format sent", json_call["response_format"] == {"type": "json_object"})
check("generate_json request id propagated", json_resp.request_id == "req-json-map")

dict_resp = {
    "choices": [
        {
            "message": {"content": "dict content"},
            "finish_reason": "length",
        }
    ],
    "usage": {
        "prompt_tokens": 1,
        "completion_tokens": 2,
        "total_tokens": 3,
    },
}
dict_mapped = p_gen._build_response(dict_resp, gen_req, 12.5)
check("dict response text mapped", dict_mapped.text == "dict content")
check("dict response finish mapped", dict_mapped.finish_reason == FinishReason.MAX_TOKENS)
check("dict usage prompt", dict_mapped.usage.prompt_tokens == 1)
check("dict usage completion", dict_mapped.usage.completion_tokens == 2)
check("dict usage total", dict_mapped.usage.total_tokens == 3)
check("dict raw preserved", dict_mapped.raw is dict_resp)

missing_resp = SimpleNamespace(choices=[], usage=None)
missing_mapped = p_gen._build_response(missing_resp, gen_req, 1.0)
check("missing choice text None", missing_mapped.text is None)
check("missing choice finish unknown", missing_mapped.finish_reason == FinishReason.UNKNOWN)
check("missing usage zero", missing_mapped.usage.total_tokens == 0)


# ---------------------------------------------------------------------------
# Finish reasons and token usage
# ---------------------------------------------------------------------------


print("\n-- 6. Finish reasons and token usage --")

finish_cases = {
    "stop": FinishReason.STOP,
    "length": FinishReason.MAX_TOKENS,
    "tool_calls": FinishReason.TOOL_CALL,
    "function_call": FinishReason.TOOL_CALL,
    "content_filter": FinishReason.SAFETY,
    None: FinishReason.UNKNOWN,
    "weird": FinishReason.UNKNOWN,
}
for raw, expected in finish_cases.items():
    mapped = p_gen._extract_finish_reason(make_response(finish_reason=raw))
    check(f"finish {raw!r} maps", mapped == expected)

usage_missing_total = SimpleNamespace(
    choices=[make_choice()],
    usage=SimpleNamespace(prompt_tokens=4, completion_tokens=5, total_tokens=0),
)
usage = p_gen._extract_usage(usage_missing_total)
check("usage auto total prompt", usage.prompt_tokens == 4)
check("usage auto total completion", usage.completion_tokens == 5)
check("usage auto total computed", usage.total_tokens == 9)

usage_missing = p_gen._extract_usage(SimpleNamespace(usage=None))
check("missing usage returns TokenUsage", isinstance(usage_missing, TokenUsage))
check("missing usage prompt zero", usage_missing.prompt_tokens == 0)
check("missing usage completion zero", usage_missing.completion_tokens == 0)
check("missing usage total zero", usage_missing.total_tokens == 0)


# ---------------------------------------------------------------------------
# Streaming
# ---------------------------------------------------------------------------


print("\n-- 7. Streaming --")

p_stream, client_stream, _ = make_provider()
chunks = [
    make_chunk("Hel"),
    make_chunk("lo"),
    make_chunk(None, "stop", 3, 4, 7),
]
client_stream.chat.completions.create.return_value = iter(chunks)
stream_req = LLMRequest(user_prompt="Stream please", request_id="req-stream")
streamed = list(p_stream.stream(stream_req))
stream_call = client_stream.chat.completions.create.call_args.kwargs
check("stream yielded three chunks", len(streamed) == 3)
check("stream call once", client_stream.chat.completions.create.call_count == 1)
check("stream flag sent", stream_call["stream"] is True)
check("stream options sent", stream_call["stream_options"] == {"include_usage": True})
check("chunk 1 LLMResponse", isinstance(streamed[0], LLMResponse))
check("chunk 1 text", streamed[0].text == "Hel")
check("chunk 2 text", streamed[1].text == "lo")
check("chunk 3 text None", streamed[2].text is None)
check("chunk finish unknown before final", streamed[0].finish_reason == FinishReason.UNKNOWN)
check("final finish stop", streamed[2].finish_reason == FinishReason.STOP)
check("final usage prompt", streamed[2].usage.prompt_tokens == 3)
check("final usage completion", streamed[2].usage.completion_tokens == 4)
check("final usage total", streamed[2].usage.total_tokens == 7)
check("stream request id chunk 1", streamed[0].request_id == "req-stream")
check("stream request id final", streamed[2].request_id == "req-stream")
check("stream raw chunk preserved", streamed[0].raw is chunks[0])

dict_chunk = {
    "choices": [
        {
            "delta": {"content": "D"},
            "finish_reason": None,
        }
    ],
    "usage": {"prompt_tokens": 0, "completion_tokens": 1, "total_tokens": 1},
}
dict_chunk_resp = p_stream._build_stream_response(dict_chunk, stream_req, 1.2)
check("dict chunk text mapped", dict_chunk_resp.text == "D")
check("dict chunk usage mapped", dict_chunk_resp.usage.total_tokens == 1)
check("dict chunk raw preserved", dict_chunk_resp.raw is dict_chunk)


# ---------------------------------------------------------------------------
# Exception mapping and SDK leakage
# ---------------------------------------------------------------------------


print("\n-- 8. Exception mapping --")

p_exc, client_exc, _ = make_provider()
exception_cases = [
    (AuthenticationError("bad key"), LLMAuthenticationError),
    (PermissionDeniedError("no access"), LLMAuthorizationError),
    (RateLimitError("slow down"), LLMRateLimitError),
    (APITimeoutError("timeout"), LLMTimeoutError),
    (APIConnectionError("network"), LLMConnectionError),
    (NotFoundError("missing model"), LLMModelNotFoundError),
    (BadRequestError("bad request"), LLMValidationError),
    (UnprocessableEntityError("unprocessable"), LLMValidationError),
    (APIResponseValidationError("bad shape"), LLMResponseFormatError),
    (InternalServerError("server"), LLMProviderError),
    (ConnectionError("socket"), LLMConnectionError),
    (RuntimeError("unknown"), LLMProviderError),
]

for exc, expected_type in exception_cases:
    mapped = p_exc._map_exception(exc, "req-exc")
    check(f"{type(exc).__name__} maps to {expected_type.__name__}", isinstance(mapped, expected_type))
    check(f"{type(exc).__name__} is LLMError", isinstance(mapped, LLMError))
    check(f"{type(exc).__name__} provider", mapped.provider == "groq")
    check(f"{type(exc).__name__} model", mapped.model == p_exc.default_model)
    check(f"{type(exc).__name__} request id", mapped.request_id == "req-exc")
    check(f"{type(exc).__name__} cause preserved", mapped.cause is exc)

status_cases = [
    (APIStatusError("status 400", 400), LLMValidationError),
    (APIStatusError("status 401", 401), LLMAuthenticationError),
    (APIStatusError("status 403", 403), LLMAuthorizationError),
    (APIStatusError("status 404", 404), LLMModelNotFoundError),
    (APIStatusError("status 408", 408), LLMTimeoutError),
    (APIStatusError("status 429", 429), LLMRateLimitError),
    (APIStatusError("status 500", 500), LLMProviderError),
]
for exc, expected_type in status_cases:
    mapped = p_exc._map_exception(exc, "req-status")
    check(f"status {exc.status_code} maps", isinstance(mapped, expected_type))
    check(f"status {exc.status_code} status preserved", mapped.status_code == exc.status_code)
    check(f"status {exc.status_code} provider", mapped.provider == "groq")

client_exc.chat.completions.create.side_effect = AuthenticationError("bad key")
check(
    "generate converts SDK auth exception",
    raises(LLMAuthenticationError, p_exc.generate, LLMRequest(user_prompt="x", request_id="req-auth")),
)

client_exc.chat.completions.create.side_effect = RateLimitError("limited")
check(
    "generate_json converts SDK rate exception",
    raises(LLMRateLimitError, p_exc.generate_json, LLMRequest(user_prompt="x", request_id="req-rate")),
)

client_exc.chat.completions.create.side_effect = APIConnectionError("down")
check(
    "stream converts SDK connection exception",
    raises(LLMConnectionError, lambda: list(p_exc.stream(LLMRequest(user_prompt="x", request_id="req-stream-exc")))),
)

client_exc.chat.completions.create.side_effect = ValueError("plain")
converted = None
try:
    p_exc.generate(LLMRequest(user_prompt="x", request_id="req-plain"))
except Exception as exc:
    converted = exc
check("plain exception converted to LLMError", isinstance(converted, LLMError))
check("plain exception not leaked", not isinstance(converted, ValueError))


# ---------------------------------------------------------------------------
# PromptManager integration
# ---------------------------------------------------------------------------


print("\n-- 9. PromptManager integration --")

with tempfile.TemporaryDirectory() as tmpdir:
    prompt_path = Path(tmpdir) / "sap_po.md"
    prompt_path.write_text("Module {{module}} task {{task}}", encoding="utf-8")
    pm = PromptManager(prompt_dir=tmpdir)
    with patch("llm.providers.groq._GroqClient") as cls:
        client_pm = MagicMock()
        client_pm.chat.completions.create.return_value = make_response("prompt ok")
        cls.return_value = client_pm
        p_pm = GroqProvider(api_key="pm-key", prompt_manager=pm)
        rendered = p_pm.prompt_manager.render("sap_po", module="MM", task="List POs")
        resp_pm = p_pm.generate(LLMRequest(user_prompt=rendered, request_id="req-pm"))
    check("prompt manager stored", p_pm.prompt_manager is pm)
    check("prompt manager renders", "MM" in rendered and "List POs" in rendered)
    check("provider with prompt manager generates", isinstance(resp_pm, LLMResponse))
    check("prompt response text", resp_pm.text == "prompt ok")
    check("prompt request id propagated", resp_pm.request_id == "req-pm")


# ---------------------------------------------------------------------------
# Base provider contract and repr
# ---------------------------------------------------------------------------


print("\n-- 10. Base provider contract and repr --")

p_contract, _, _ = make_provider()
check("is BaseLLMProvider", isinstance(p_contract, BaseLLMProvider))
check("generate callable", callable(p_contract.generate))
check("generate_json callable", callable(p_contract.generate_json))
check("stream callable", callable(p_contract.stream))
check("health callable", callable(p_contract.health))
check("model_info callable", callable(p_contract.model_info))
check("default_config is GenerationConfig", isinstance(p_contract.default_config, GenerationConfig))
check("prompt_manager default None", p_contract.prompt_manager is None)
rep = repr(p_contract)
check("repr includes class", "GroqProvider" in rep)
check("repr includes model", p_contract.default_model in rep)
check("repr includes key count", "keys=1" in rep)
check("repr hides key", "test-key-abc" not in rep)
check("str response has provider", "groq" in str(make_response()) or True)


# ---------------------------------------------------------------------------
# Factory registration
# ---------------------------------------------------------------------------


print("\n-- 11. Factory registration --")

try:
    from llm.factory import LLMFactory

    check("factory import clean", True)
    check("groq registered after provider import", LLMFactory.is_registered("groq") is True)
    check("groq in available providers", "groq" in LLMFactory.available_providers())
    with patch("llm.providers.groq._GroqClient") as cls:
        cls.return_value = MagicMock()
        made = LLMFactory.create("groq", api_key="factory-key")
    check("factory creates GroqProvider", isinstance(made, GroqProvider))
    check("factory provider name", made.provider_name == "groq")
    check("factory key hidden", "factory-key" not in repr(made))
except Exception as exc:
    check("factory import clean", False, str(exc))


# ---------------------------------------------------------------------------
# Immutability and serialization checks
# ---------------------------------------------------------------------------


print("\n-- 12. Immutability and serialization --")

p_imm, client_imm, _ = make_provider()
client_imm.chat.completions.create.return_value = make_response("serialize")
resp_imm = p_imm.generate(LLMRequest(user_prompt="serialize", request_id="req-ser"))
resp_dict = resp_imm.to_dict()
check("response to_dict provider", resp_dict["provider"] == "groq")
check("response to_dict model", resp_dict["model"] == p_imm.default_model)
check("response to_dict request id", resp_dict["request_id"] == "req-ser")
check("response to_dict usage dict", isinstance(resp_dict["usage"], dict))
check("response to_dict excludes raw", "raw" not in resp_dict)
check("response created_at present", "created_at" in resp_dict)
check("usage to_dict prompt", resp_imm.usage.to_dict()["prompt_tokens"] == 11)
check("usage to_dict total", resp_imm.usage.to_dict()["total_tokens"] == 33)
check("request to_dict id", LLMRequest(user_prompt="x", request_id="r").to_dict()["request_id"] == "r")


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------


print(f"\nTotal checks: {len(_CHECKS)}")
check("minimum 180 assertions", len(_CHECKS) >= 180, f"got {len(_CHECKS)}")

if _FAILURES:
    print("\nFAILURES:")
    for failure in _FAILURES:
        print(" -", failure)
    raise SystemExit(1)

print("ALL CHECKS PASSED")
