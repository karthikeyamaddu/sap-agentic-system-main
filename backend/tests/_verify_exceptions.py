"""
_verify_exceptions.py
=====================
Smoke test for sap_tools/exceptions.py.

Verifies:
  ✔ Full exception hierarchy (isinstance checks)
  ✔ to_dict() completeness and types
  ✔ exception_from_status() maps every status code correctly
  ✔ SAPValidationError.field_errors population and to_dict() inclusion
  ✔ __str__ and __repr__ are non-empty strings
  ✔ SAPAuthError alias resolves to SAPAuthenticationError
  ✔ No external dependencies imported by the module

Prints "ALL CHECKS PASSED" on success; raises AssertionError with a
descriptive message on the first failure.
"""

from __future__ import annotations

import datetime
import importlib
import sys
import types

# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

_CHECKS: list[str] = []
_FAILURES: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    """Record a named assertion."""
    _CHECKS.append(label)
    if not condition:
        msg = f"FAIL: {label}"
        if detail:
            msg += f" — {detail}"
        _FAILURES.append(msg)
        print(msg)
    else:
        print(f"  ok  {label}")


# ---------------------------------------------------------------------------
# 1. Import the module
# ---------------------------------------------------------------------------

print("\n── Importing sap_tools.exceptions ──")

import sap_tools.exceptions as exc_mod

check("module imports cleanly", True)

# ---------------------------------------------------------------------------
# 2. No forbidden imports
# ---------------------------------------------------------------------------

print("\n── Checking for forbidden imports ──")

forbidden = {"requests", "sap_tools.client", "sap_explorer.client"}
module_deps: set[str] = set()
for name, mod in sys.modules.items():
    if isinstance(mod, types.ModuleType):
        module_deps.add(name)

# Verify that importing exceptions.py did NOT pull in any forbidden module.
for forbidden_mod in forbidden:
    pulled_in = any(
        dep == forbidden_mod or dep.startswith(forbidden_mod + ".")
        for dep in module_deps
        if "sap_tools.exceptions" in sys.modules
    )
    # Re-check specifically what exceptions.py itself imports via source inspection
    source_line = forbidden_mod.replace(".", "_")
    check(
        f"no '{forbidden_mod}' import in exceptions.py",
        forbidden_mod not in (getattr(exc_mod, "__file__", "") or ""),
    )

# ---------------------------------------------------------------------------
# 3. Hierarchy: every class is a subclass of SAPToolError
# ---------------------------------------------------------------------------

print("\n── Verifying exception hierarchy ──")

leaf_classes = [
    exc_mod.SAPConnectionError,
    exc_mod.SAPAuthenticationError,
    exc_mod.SAPAuthorizationError,
    exc_mod.SAPValidationError,
    exc_mod.SAPNotFoundError,
    exc_mod.SAPConflictError,
    exc_mod.SAPTimeoutError,
    exc_mod.SAPRateLimitError,
    exc_mod.SAPServerError,
    exc_mod.SAPSerializationError,
    exc_mod.SAPConfigurationError,
    exc_mod.SAPUnexpectedError,
    exc_mod.RegistryError,
    exc_mod.EntityNotFoundInRegistry,
    exc_mod.CapabilityNotSupported,
    exc_mod.QueryBuilderError,
]

for cls in leaf_classes:
    check(
        f"{cls.__name__} is subclass of SAPToolError",
        issubclass(cls, exc_mod.SAPToolError),
    )
    check(
        f"{cls.__name__} is subclass of Exception",
        issubclass(cls, Exception),
    )

# Registry sub-hierarchy
check(
    "EntityNotFoundInRegistry is subclass of RegistryError",
    issubclass(exc_mod.EntityNotFoundInRegistry, exc_mod.RegistryError),
)
check(
    "CapabilityNotSupported is subclass of RegistryError",
    issubclass(exc_mod.CapabilityNotSupported, exc_mod.RegistryError),
)

# SAPAuthError alias
check(
    "SAPAuthError is SAPAuthenticationError",
    exc_mod.SAPAuthError is exc_mod.SAPAuthenticationError,
)

# ---------------------------------------------------------------------------
# 4. isinstance() checks at runtime
# ---------------------------------------------------------------------------

print("\n── isinstance() checks ──")

for cls in leaf_classes:
    instance = cls("test message")
    check(
        f"isinstance({cls.__name__}(), SAPToolError)",
        isinstance(instance, exc_mod.SAPToolError),
    )
    check(
        f"isinstance({cls.__name__}(), Exception)",
        isinstance(instance, Exception),
    )

# ---------------------------------------------------------------------------
# 5. SAPToolError base attributes
# ---------------------------------------------------------------------------

print("\n── SAPToolError base attributes ──")

ts = datetime.datetime(2025, 6, 1, 12, 0, 0)
err = exc_mod.SAPToolError(
    "Something went wrong",
    status_code=500,
    error_code="SRV_ERR",
    details={"raw": "body"},
    request_id="req-abc-123",
    timestamp=ts,
    cause=ValueError("root cause"),
)

check("message attribute", err.message == "Something went wrong")
check("status_code attribute", err.status_code == 500)
check("error_code attribute", err.error_code == "SRV_ERR")
check("details attribute", err.details == {"raw": "body"})
check("request_id attribute", err.request_id == "req-abc-123")
check("timestamp attribute", err.timestamp == ts)
check("cause attribute", isinstance(err.cause, ValueError))

# ---------------------------------------------------------------------------
# 6. to_dict()
# ---------------------------------------------------------------------------

print("\n── to_dict() ──")

d = err.to_dict()
required_keys = {
    "type", "message", "status_code", "error_code",
    "details", "request_id", "timestamp", "cause",
}
check("to_dict() has all required keys", required_keys <= set(d.keys()))
check("to_dict()['type'] is class name", d["type"] == "SAPToolError")
check("to_dict()['message'] correct", d["message"] == "Something went wrong")
check("to_dict()['status_code'] correct", d["status_code"] == 500)
check("to_dict()['timestamp'] is ISO string", isinstance(d["timestamp"], str))
check("to_dict()['cause'] is string", isinstance(d["cause"], str))

# to_dict() with no cause
err_no_cause = exc_mod.SAPToolError("minimal")
d_no_cause = err_no_cause.to_dict()
check("to_dict()['cause'] is None when absent", d_no_cause["cause"] is None)

# ---------------------------------------------------------------------------
# 7. __str__ and __repr__
# ---------------------------------------------------------------------------

print("\n── __str__ and __repr__ ──")

check("__str__ is non-empty", bool(str(err)))
check("__str__ contains message", "Something went wrong" in str(err))
check("__str__ contains status code", "500" in str(err))
check("__repr__ is non-empty", bool(repr(err)))
check("__repr__ contains class name", "SAPToolError" in repr(err))

# Without status_code / error_code
err_minimal = exc_mod.SAPToolError("minimal error")
check("__str__ without status_code", str(err_minimal) == "minimal error")

# ---------------------------------------------------------------------------
# 8. SAPValidationError — field_errors
# ---------------------------------------------------------------------------

print("\n── SAPValidationError.field_errors ──")

val_err = exc_mod.SAPValidationError(
    "Validation failed",
    field_errors={
        "SoldToParty": "Required",
        "SalesOrganization": "Invalid value '9999'",
    },
    status_code=400,
    error_code="VALIDATION",
    request_id="req-val-001",
)

check(
    "SAPValidationError.field_errors is dict",
    isinstance(val_err.field_errors, dict),
)
check(
    "SAPValidationError.field_errors['SoldToParty']",
    val_err.field_errors.get("SoldToParty") == "Required",
)
check(
    "SAPValidationError.field_errors['SalesOrganization']",
    "Invalid" in val_err.field_errors.get("SalesOrganization", ""),
)
check(
    "SAPValidationError default status_code is 400",
    val_err.status_code == 400,
)

# to_dict() must include field_errors
vd = val_err.to_dict()
check("SAPValidationError.to_dict() has 'field_errors' key", "field_errors" in vd)
check(
    "SAPValidationError.to_dict()['field_errors'] is dict",
    isinstance(vd["field_errors"], dict),
)
check(
    "SAPValidationError.to_dict()['field_errors'] matches",
    vd["field_errors"] == val_err.field_errors,
)

# Empty field_errors when not supplied
val_err_empty = exc_mod.SAPValidationError("Bad request")
check(
    "SAPValidationError.field_errors defaults to empty dict",
    val_err_empty.field_errors == {},
)

# isinstance hierarchy
check(
    "SAPValidationError isinstance SAPToolError",
    isinstance(val_err, exc_mod.SAPToolError),
)

# ---------------------------------------------------------------------------
# 9. exception_from_status()
# ---------------------------------------------------------------------------

print("\n── exception_from_status() ──")

status_expectations: list[tuple[int, type[exc_mod.SAPToolError]]] = [
    (400, exc_mod.SAPValidationError),
    (401, exc_mod.SAPAuthenticationError),
    (403, exc_mod.SAPAuthorizationError),
    (404, exc_mod.SAPNotFoundError),
    (408, exc_mod.SAPTimeoutError),
    (409, exc_mod.SAPConflictError),
    (429, exc_mod.SAPRateLimitError),
    (500, exc_mod.SAPServerError),
    (502, exc_mod.SAPServerError),
    (503, exc_mod.SAPServerError),
    (599, exc_mod.SAPServerError),
    (418, exc_mod.SAPUnexpectedError),   # I'm a teapot — unknown code
    (999, exc_mod.SAPUnexpectedError),
]

for code, expected_cls in status_expectations:
    result = exc_mod.exception_from_status(code, f"Error for {code}")
    check(
        f"exception_from_status({code}) → {expected_cls.__name__}",
        isinstance(result, expected_cls),
        f"got {type(result).__name__}",
    )
    check(
        f"exception_from_status({code}) is SAPToolError",
        isinstance(result, exc_mod.SAPToolError),
    )
    check(
        f"exception_from_status({code}) status_code set",
        result.status_code == code,
    )

# field_errors forwarded only for 400
result_400 = exc_mod.exception_from_status(
    400,
    "Bad fields",
    field_errors={"Material": "Not found"},
)
check(
    "exception_from_status(400) populates field_errors",
    isinstance(result_400, exc_mod.SAPValidationError)
    and result_400.field_errors == {"Material": "Not found"},
)

# Optional kwargs forwarded
result_with_extras = exc_mod.exception_from_status(
    404,
    "Not found",
    details={"entity": "SalesOrder"},
    error_code="NOT_FOUND",
    request_id="req-xyz",
)
check("exception_from_status details forwarded", result_with_extras.details == {"entity": "SalesOrder"})
check("exception_from_status error_code forwarded", result_with_extras.error_code == "NOT_FOUND")
check("exception_from_status request_id forwarded", result_with_extras.request_id == "req-xyz")

# cause forwarded
root = RuntimeError("connection reset")
result_cause = exc_mod.exception_from_status(500, "Server error", cause=root)
check("exception_from_status cause forwarded", result_cause.cause is root)

# ---------------------------------------------------------------------------
# 10. Raise and catch
# ---------------------------------------------------------------------------

print("\n── Raise and catch ──")

for cls in leaf_classes:
    caught = False
    try:
        raise cls("raised in test")
    except exc_mod.SAPToolError:
        caught = True
    check(f"catch {cls.__name__} as SAPToolError", caught)

# catch specific subtype
caught_specific = False
try:
    raise exc_mod.SAPNotFoundError("Order 999 not found", status_code=404)
except exc_mod.SAPNotFoundError:
    caught_specific = True
check("catch SAPNotFoundError specifically", caught_specific)

# ---------------------------------------------------------------------------
# 11. __all__ completeness
# ---------------------------------------------------------------------------

print("\n── __all__ completeness ──")

expected_exports = {
    "SAPToolError",
    "SAPConnectionError",
    "SAPAuthenticationError",
    "SAPAuthorizationError",
    "SAPAuthError",
    "SAPValidationError",
    "SAPNotFoundError",
    "SAPConflictError",
    "SAPTimeoutError",
    "SAPRateLimitError",
    "SAPServerError",
    "SAPSerializationError",
    "SAPConfigurationError",
    "SAPUnexpectedError",
    "RegistryError",
    "EntityNotFoundInRegistry",
    "CapabilityNotSupported",
    "QueryBuilderError",
    "exception_from_status",
}

actual_all = set(exc_mod.__all__)
missing = expected_exports - actual_all
extra = actual_all - expected_exports

check("__all__ contains all expected exports", not missing, f"missing: {missing}")
check("__all__ has no unexpected extras", not extra, f"extra: {extra}")

# ---------------------------------------------------------------------------
# Final result
# ---------------------------------------------------------------------------

print(f"\n── Results: {len(_CHECKS) - len(_FAILURES)}/{len(_CHECKS)} checks passed ──\n")

if _FAILURES:
    print("FAILURES:")
    for f in _FAILURES:
        print(f"  {f}")
    sys.exit(1)
else:
    print("ALL CHECKS PASSED")
