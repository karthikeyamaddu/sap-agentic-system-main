"""
_verify_llm_exceptions.py
=========================
Smoke test for llm/exceptions.py — >= 150 assertions.
No network calls, no provider SDK imports.

Coverage
--------
  Import and __all__ completeness
  Full exception hierarchy (isinstance / issubclass)
  LLMError base attributes: all fields, defaults, timestamp auto-gen
  __str__: message, provider, model, status_code, error_code in output
  __repr__: class name and key fields
  to_dict(): all keys, JSON-serialisable, cause as string
  is_retryable() helper method
  is_configuration_error() helper method
  Default retryable values per subclass
  Retry policy: retryable=True for 408/429/5xx/connection
  Retry policy: retryable=False for 401/403/404/config
  exception_from_status(): every mapped status code
  exception_from_status(): 5xx range
  exception_from_status(): unknown status codes
  exception_from_provider(): with status_code (delegates to status factory)
  exception_from_provider(): with provider_error_type patterns
  exception_from_provider(): unknown type → LLMProviderError (retryable)
  Field preservation through factories
  Immutability of exception objects (attributes settable but class frozen?)
  cause stored but not in __str__
  LLMConfigurationError.is_configuration_error() == True
  Other subclasses.is_configuration_error() == False
  JSON serialisation via json.dumps(to_dict())
"""
from __future__ import annotations

import datetime
import json
import sys

# ---------------------------------------------------------------------------
# Harness
# ---------------------------------------------------------------------------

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
# 1. Import and __all__
# ---------------------------------------------------------------------------

print("\n── 1. Import and __all__ ──")

from llm.exceptions import (
    LLMError,
    LLMConfigurationError,
    LLMConnectionError,
    LLMAuthenticationError,
    LLMAuthorizationError,
    LLMTimeoutError,
    LLMRateLimitError,
    LLMProviderError,
    LLMValidationError,
    LLMResponseFormatError,
    LLMModelNotFoundError,
    LLMUnsupportedFeatureError,
    exception_from_status,
    exception_from_provider,
)
import llm.exceptions as exc_mod

check("module imports cleanly", True)
check("__all__ exists", hasattr(exc_mod, "__all__"))
check("LLMError in __all__", "LLMError" in exc_mod.__all__)
check("exception_from_status in __all__", "exception_from_status" in exc_mod.__all__)
check("exception_from_provider in __all__", "exception_from_provider" in exc_mod.__all__)

# All 11 subclasses in __all__
for name in [
    "LLMConfigurationError", "LLMConnectionError", "LLMAuthenticationError",
    "LLMAuthorizationError", "LLMTimeoutError", "LLMRateLimitError",
    "LLMProviderError", "LLMValidationError", "LLMResponseFormatError",
    "LLMModelNotFoundError", "LLMUnsupportedFeatureError",
]:
    check(f"{name} in __all__", name in exc_mod.__all__)

# ---------------------------------------------------------------------------
# 2. Hierarchy: every subclass is an LLMError subclass and an Exception
# ---------------------------------------------------------------------------

print("\n── 2. Exception hierarchy ──")

all_subclasses = [
    LLMConfigurationError, LLMConnectionError, LLMAuthenticationError,
    LLMAuthorizationError, LLMTimeoutError, LLMRateLimitError,
    LLMProviderError, LLMValidationError, LLMResponseFormatError,
    LLMModelNotFoundError, LLMUnsupportedFeatureError,
]

for cls in all_subclasses:
    check(f"{cls.__name__} subclasses LLMError",   issubclass(cls, LLMError))
    check(f"{cls.__name__} subclasses Exception",  issubclass(cls, Exception))

# Can be caught as LLMError
for cls in all_subclasses:
    caught = False
    try:
        raise cls("test")
    except LLMError:
        caught = True
    check(f"catch {cls.__name__} as LLMError", caught)

# ---------------------------------------------------------------------------
# 3. LLMError base attributes
# ---------------------------------------------------------------------------

print("\n── 3. LLMError base attributes ──")

ts = datetime.datetime(2025, 6, 1, 12, 0, 0)
err = LLMError(
    "Model failed",
    provider="gemini",
    model="gemini-1.5-pro",
    status_code=500,
    error_code="INTERNAL",
    request_id="req-abc-123",
    details={"raw": "body"},
    provider_error_type="InternalServerError",
    retryable=True,
    cause=ValueError("root cause"),
    timestamp=ts,
)

check("message stored",              err.message == "Model failed")
check("provider stored",             err.provider == "gemini")
check("model stored",                err.model == "gemini-1.5-pro")
check("status_code stored",         err.status_code == 500)
check("error_code stored",          err.error_code == "INTERNAL")
check("request_id stored",          err.request_id == "req-abc-123")
check("details stored",             err.details == {"raw": "body"})
check("provider_error_type stored", err.provider_error_type == "InternalServerError")
check("retryable stored",           err.retryable is True)
check("cause stored",               isinstance(err.cause, ValueError))
check("timestamp stored",           err.timestamp == ts)

# Defaults
minimal = LLMError("minimal")
check("provider defaults None",         minimal.provider is None)
check("model defaults None",            minimal.model is None)
check("status_code defaults None",      minimal.status_code is None)
check("error_code defaults None",       minimal.error_code is None)
check("request_id defaults None",       minimal.request_id is None)
check("details defaults None",          minimal.details is None)
check("provider_error_type defaults None", minimal.provider_error_type is None)
check("retryable defaults False",       minimal.retryable is False)
check("cause defaults None",            minimal.cause is None)
check("timestamp auto-generated",       isinstance(minimal.timestamp, datetime.datetime))

# ---------------------------------------------------------------------------
# 4. __str__
# ---------------------------------------------------------------------------

print("\n── 4. __str__ ──")

check("__str__ contains message",       "Model failed" in str(err))
check("__str__ contains provider",      "gemini" in str(err))
check("__str__ contains model",         "gemini-1.5-pro" in str(err))
check("__str__ contains status_code",   "500" in str(err))
check("__str__ contains error_code",    "INTERNAL" in str(err))
check("__str__ does NOT contain cause", "root cause" not in str(err))

# minimal with nothing extra
check("__str__ minimal = message only", str(LLMError("just text")) == "just text")

# ---------------------------------------------------------------------------
# 5. __repr__
# ---------------------------------------------------------------------------

print("\n── 5. __repr__ ──")

r = repr(err)
check("__repr__ contains class name",   "LLMError" in r)
check("__repr__ contains message",      "Model failed" in r)
check("__repr__ contains provider",     "gemini" in r)
check("__repr__ contains retryable",    "retryable=" in r)

# ---------------------------------------------------------------------------
# 6. to_dict()
# ---------------------------------------------------------------------------

print("\n── 6. to_dict() ──")

d = err.to_dict()
required_keys = {
    "type", "message", "provider", "model", "status_code", "error_code",
    "request_id", "details", "provider_error_type", "retryable",
    "timestamp", "cause",
}
check("to_dict has all keys",          required_keys <= set(d.keys()))
check("to_dict type == class name",    d["type"] == "LLMError")
check("to_dict message correct",       d["message"] == "Model failed")
check("to_dict provider correct",      d["provider"] == "gemini")
check("to_dict model correct",         d["model"] == "gemini-1.5-pro")
check("to_dict status_code",          d["status_code"] == 500)
check("to_dict error_code",           d["error_code"] == "INTERNAL")
check("to_dict request_id",           d["request_id"] == "req-abc-123")
check("to_dict retryable",            d["retryable"] is True)
check("to_dict timestamp is ISO str", isinstance(d["timestamp"], str))
check("to_dict cause is str",         isinstance(d["cause"], str))
check("to_dict details dict",         isinstance(d["details"], dict))

# None cause → None in dict
minimal_d = LLMError("x").to_dict()
check("to_dict cause None when absent", minimal_d["cause"] is None)

# JSON serialisable
try:
    json_str = json.dumps(d)
    check("to_dict JSON serialisable",  True)
    check("json round-trip type",       json.loads(json_str)["type"] == "LLMError")
except Exception as e:
    check("to_dict JSON serialisable", False, str(e))

# ---------------------------------------------------------------------------
# 7. is_retryable() and is_configuration_error()
# ---------------------------------------------------------------------------

print("\n── 7. Helper methods ──")

check("is_retryable() True",           LLMError("x", retryable=True).is_retryable())
check("is_retryable() False",          not LLMError("x", retryable=False).is_retryable())
check("is_configuration_error() True", LLMConfigurationError("x").is_configuration_error())
check("is_configuration_error() False on LLMError",
      not LLMError("x").is_configuration_error())
check("is_configuration_error() False on LLMProviderError",
      not LLMProviderError("x").is_configuration_error())
check("is_configuration_error() False on LLMRateLimitError",
      not LLMRateLimitError("x").is_configuration_error())

# ---------------------------------------------------------------------------
# 8. Default retryable per subclass
# ---------------------------------------------------------------------------

print("\n── 8. Default retryable values ──")

# retryable=False by default
for cls in [
    LLMConfigurationError, LLMAuthenticationError, LLMAuthorizationError,
    LLMValidationError, LLMResponseFormatError, LLMModelNotFoundError,
    LLMUnsupportedFeatureError,
]:
    check(f"{cls.__name__} default retryable=False", not cls("x").is_retryable())

# retryable=True by default
for cls in [LLMConnectionError, LLMTimeoutError, LLMRateLimitError, LLMProviderError]:
    check(f"{cls.__name__} default retryable=True", cls("x").is_retryable())

# retryable can be overridden
check("retryable override to True", LLMAuthenticationError("x", retryable=True).is_retryable())
check("retryable override to False", not LLMProviderError("x", retryable=False).is_retryable())

# ---------------------------------------------------------------------------
# 9. exception_from_status()
# ---------------------------------------------------------------------------

print("\n── 9. exception_from_status() ──")

status_cases: list[tuple[int, type[LLMError], bool]] = [
    (400, LLMValidationError,       False),
    (401, LLMAuthenticationError,   False),
    (403, LLMAuthorizationError,    False),
    (404, LLMModelNotFoundError,    False),
    (408, LLMTimeoutError,          True),
    (409, LLMValidationError,       False),
    (422, LLMValidationError,       False),
    (429, LLMRateLimitError,        True),
    (500, LLMProviderError,         True),
    (502, LLMProviderError,         True),
    (503, LLMProviderError,         True),
    (599, LLMProviderError,         True),
]

for code, expected_cls, expected_retry in status_cases:
    e = exception_from_status(code, f"Error {code}")
    check(f"status {code} → {expected_cls.__name__}",
          isinstance(e, expected_cls), f"got {type(e).__name__}")
    check(f"status {code} is LLMError",   isinstance(e, LLMError))
    check(f"status {code} retryable={expected_retry}",
          e.is_retryable() == expected_retry)
    check(f"status {code} status_code set", e.status_code == code)

# Unknown status code → base LLMError, not retryable
e_unknown = exception_from_status(418, "Teapot")
check("status 418 → LLMError (base)",     isinstance(e_unknown, LLMError))
check("status 418 not subclass",          type(e_unknown) is LLMError)
check("status 418 not retryable",         not e_unknown.is_retryable())

# Optional kwargs forwarded
e_full = exception_from_status(
    429, "Rate limited",
    provider="groq", model="llama3-8b",
    error_code="RATE_LIMIT", request_id="req-xyz",
    details={"retry_after": 30}, provider_error_type="RateLimitError",
    cause=RuntimeError("orig"),
)
check("factory provider forwarded",       e_full.provider == "groq")
check("factory model forwarded",          e_full.model == "llama3-8b")
check("factory error_code forwarded",     e_full.error_code == "RATE_LIMIT")
check("factory request_id forwarded",     e_full.request_id == "req-xyz")
check("factory details forwarded",        e_full.details == {"retry_after": 30})
check("factory provider_error_type",      e_full.provider_error_type == "RateLimitError")
check("factory cause forwarded",          isinstance(e_full.cause, RuntimeError))

# ---------------------------------------------------------------------------
# 10. exception_from_provider() — with status_code (delegates to status factory)
# ---------------------------------------------------------------------------

print("\n── 10. exception_from_provider() with status_code ──")

e_p = exception_from_provider("gemini", "gemini-1.5-pro", status_code=401, message="Bad key")
check("provider 401 → LLMAuthenticationError", isinstance(e_p, LLMAuthenticationError))
check("provider 401 provider stored",          e_p.provider == "gemini")
check("provider 401 model stored",             e_p.model == "gemini-1.5-pro")
check("provider 401 not retryable",            not e_p.is_retryable())

e_p2 = exception_from_provider("groq", "llama3", status_code=429, message="Slow down")
check("provider 429 → LLMRateLimitError",      isinstance(e_p2, LLMRateLimitError))
check("provider 429 retryable",                e_p2.is_retryable())

e_p3 = exception_from_provider("openrouter", None, status_code=500, message="Boom")
check("provider 500 → LLMProviderError",       isinstance(e_p3, LLMProviderError))
check("provider 500 retryable",                e_p3.is_retryable())

# ---------------------------------------------------------------------------
# 11. exception_from_provider() — provider_error_type pattern matching
# ---------------------------------------------------------------------------

print("\n── 11. exception_from_provider() provider_error_type patterns ──")

cases: list[tuple[str, type[LLMError], bool]] = [
    ("AuthenticationError",      LLMAuthenticationError, False),
    ("PermissionDenied",         LLMAuthorizationError,  False),
    ("ModelNotFoundError",       LLMModelNotFoundError,  False),
    ("RateLimitError",           LLMRateLimitError,      True),
    ("QuotaExceeded",            LLMRateLimitError,      True),
    ("ResourceExhausted",        LLMRateLimitError,      True),
    ("TimeoutError",             LLMTimeoutError,        True),
    ("DeadlineExceeded",         LLMTimeoutError,        True),
    ("ValidationError",          LLMValidationError,     False),
    ("InvalidRequest",           LLMValidationError,     False),
    ("UnsupportedOperation",     LLMUnsupportedFeatureError, False),
    ("ResponseFormatError",      LLMResponseFormatError, False),
    ("ParseError",               LLMResponseFormatError, False),
    ("ConnectionError",          LLMConnectionError,     True),
    ("NetworkError",             LLMConnectionError,     True),
    ("InternalServerError",      LLMProviderError,       True),
    ("ServerOverloaded",         LLMProviderError,       True),
    ("ServiceUnavailable",       LLMProviderError,       True),
]

for pet, expected_cls, expected_retry in cases:
    e = exception_from_provider(
        "gemini", "gemini-flash",
        provider_error_type=pet,
        message=f"Error: {pet}",
    )
    check(f"provider_error_type '{pet}' → {expected_cls.__name__}",
          isinstance(e, expected_cls), f"got {type(e).__name__}")
    check(f"provider_error_type '{pet}' retryable={expected_retry}",
          e.is_retryable() == expected_retry)
    check(f"provider_error_type '{pet}' provider stored",
          e.provider == "gemini")

# Unknown provider_error_type → LLMProviderError (safe retryable catch-all)
e_unk = exception_from_provider("huggingface", "gpt2", provider_error_type="WeirdUnknownError")
check("unknown pet → LLMProviderError",    isinstance(e_unk, LLMProviderError))
check("unknown pet retryable",             e_unk.is_retryable())

# No status_code and no provider_error_type → LLMProviderError
e_bare = exception_from_provider("openrouter", "claude")
check("bare provider call → LLMProviderError", isinstance(e_bare, LLMProviderError))
check("bare provider call retryable",          e_bare.is_retryable())

# ---------------------------------------------------------------------------
# 12. Field preservation through factories
# ---------------------------------------------------------------------------

print("\n── 12. Field preservation ──")

root = ConnectionError("socket closed")
e = exception_from_provider(
    "gemini", "gemini-pro",
    status_code=503,
    error_code="UNAVAILABLE",
    message="Service down",
    request_id="trace-001",
    provider_error_type="ServiceUnavailable",
    details={"region": "us-east-1"},
    cause=root,
)
check("field: provider",             e.provider == "gemini")
check("field: model",                e.model == "gemini-pro")
check("field: status_code",         e.status_code == 503)
check("field: error_code",          e.error_code == "UNAVAILABLE")
check("field: request_id",          e.request_id == "trace-001")
check("field: provider_error_type", e.provider_error_type == "ServiceUnavailable")
check("field: details",             e.details == {"region": "us-east-1"})
check("field: cause",               e.cause is root)

# to_dict() round-trip
d = e.to_dict()
check("field preservation in to_dict provider",  d["provider"] == "gemini")
check("field preservation in to_dict model",     d["model"] == "gemini-pro")
check("field preservation in to_dict request_id",d["request_id"] == "trace-001")
check("field preservation cause is string",      "socket closed" in d["cause"])

# JSON serialisable
check("field-preserved to_dict JSON serialisable",
      json.dumps(d) is not None)

# ---------------------------------------------------------------------------
# 13. Retry policy completeness
# ---------------------------------------------------------------------------

print("\n── 13. Retry policy ──")

retry_cases = [
    (408, True), (429, True), (500, True), (502, True), (503, True), (504, True),
    (400, False), (401, False), (403, False), (404, False), (422, False),
]
for code, expected in retry_cases:
    e = exception_from_status(code, "test")
    check(f"retry policy HTTP {code} = {expected}", e.is_retryable() == expected)

check("LLMConfigurationError retryable=False", not LLMConfigurationError("x").is_retryable())
check("LLMConnectionError retryable=True",     LLMConnectionError("x").is_retryable())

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
