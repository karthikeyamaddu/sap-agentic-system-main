"""
_verify_public_api.py
=====================
Smoke test for sap_tools/__init__.py — the public SDK surface.

Verifies
--------
  ✔ Package imports cleanly
  ✔ __version__ exists and is a semver-style string
  ✔ __all__ is populated and contains every expected name
  ✔ Every name in __all__ is importable directly from sap_tools
  ✔ Every name resolves to the correct type (class / function)
  ✔ No internal sub-module import is needed by users
  ✔ Tool classes are BaseTool subclasses
  ✔ Exception classes are SAPToolError subclasses
  ✔ Dataclasses are frozen where expected
  ✔ Registry and QueryBuilder are usable from sap_tools alone
  ✔ Alias SAPAuthError points at SAPAuthenticationError
  ✔ exception_from_status is callable

Prints ALL CHECKS PASSED on success.
"""
from __future__ import annotations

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


# ---------------------------------------------------------------------------
# 1. Package import
# ---------------------------------------------------------------------------

print("\n── 1. Package import ──")

import sap_tools

check("import sap_tools succeeds", True)
check("sap_tools.__version__ exists", hasattr(sap_tools, "__version__"))
check("__version__ is string",        isinstance(sap_tools.__version__, str))
check("__version__ == '1.0.0'",       sap_tools.__version__ == "1.0.0")
check("__all__ exists",               hasattr(sap_tools, "__all__"))
check("__all__ is list",              isinstance(sap_tools.__all__, list))
check("__all__ non-empty",            len(sap_tools.__all__) > 0)

# ---------------------------------------------------------------------------
# 2. Every name in __all__ is importable from sap_tools
# ---------------------------------------------------------------------------

print("\n── 2. All __all__ names importable ──")

for name in sap_tools.__all__:
    obj = getattr(sap_tools, name, None)
    check(f"sap_tools.{name} is accessible", obj is not None,
          f"'{name}' in __all__ but not found on sap_tools")

# ---------------------------------------------------------------------------
# 3. Exceptions
# ---------------------------------------------------------------------------

print("\n── 3. Exception classes ──")

from sap_tools import (
    SAPToolError, SAPConnectionError, SAPAuthenticationError,
    SAPAuthorizationError, SAPAuthError, SAPValidationError,
    SAPNotFoundError, SAPConflictError, SAPTimeoutError,
    SAPRateLimitError, SAPServerError, SAPSerializationError,
    SAPConfigurationError, SAPUnexpectedError,
    RegistryError, EntityNotFoundInRegistry, CapabilityNotSupported,
    QueryBuilderError, exception_from_status,
)

exception_classes = [
    SAPToolError, SAPConnectionError, SAPAuthenticationError,
    SAPAuthorizationError, SAPValidationError, SAPNotFoundError,
    SAPConflictError, SAPTimeoutError, SAPRateLimitError, SAPServerError,
    SAPSerializationError, SAPConfigurationError, SAPUnexpectedError,
    RegistryError, EntityNotFoundInRegistry, CapabilityNotSupported,
    QueryBuilderError,
]

for cls in exception_classes:
    check(f"{cls.__name__} is class",            isinstance(cls, type))
    check(f"{cls.__name__} subclasses Exception",issubclass(cls, Exception))

check("SAPAuthError is SAPAuthenticationError",  SAPAuthError is SAPAuthenticationError)
check("SAPValidationError subclass SAPToolError",issubclass(SAPValidationError, SAPToolError))
check("EntityNotFoundInRegistry subclass RegistryError", issubclass(EntityNotFoundInRegistry, RegistryError))
check("CapabilityNotSupported subclass RegistryError",   issubclass(CapabilityNotSupported, RegistryError))
check("exception_from_status is callable",       callable(exception_from_status))

# exception_from_status works end-to-end from the public surface
err = exception_from_status(404, "not found")
check("exception_from_status(404) → SAPNotFoundError", isinstance(err, SAPNotFoundError))
err400 = exception_from_status(400, "bad", field_errors={"F": "required"})
check("exception_from_status(400) → SAPValidationError", isinstance(err400, SAPValidationError))
check("exception_from_status field_errors",      err400.field_errors.get("F") == "required")

# ---------------------------------------------------------------------------
# 4. Registry
# ---------------------------------------------------------------------------

print("\n── 4. Registry ──")

from sap_tools import Registry, RegistryEntry, PropertyMeta, NavigationMeta

check("Registry is class",            isinstance(Registry, type))
check("RegistryEntry is class",       isinstance(RegistryEntry, type))
check("PropertyMeta is class",        isinstance(PropertyMeta, type))
check("NavigationMeta is class",      isinstance(NavigationMeta, type))

# Instantiate from public surface only
reg = Registry.from_service("sales")
check("Registry.from_service works",  reg is not None)
check("Registry has entities",        len(reg) > 0)

entry = reg.get_entity("SalesOrder")
check("get_entity returns RegistryEntry",   isinstance(entry, RegistryEntry))
check("entry.entity_set == 'SalesOrder'",   entry.entity_set == "SalesOrder")
check("PropertyMeta instances in entry",    all(isinstance(p, PropertyMeta) for p in entry.properties))
check("NavigationMeta instances in entry",  all(isinstance(n, NavigationMeta) for n in entry.navigation))

# PropertyMeta is frozen
pm = entry.properties[0]
try:
    pm.name = "hack"  # type: ignore
    check("PropertyMeta is frozen", False)
except Exception:
    check("PropertyMeta is frozen", True)

# ---------------------------------------------------------------------------
# 5. QueryBuilder
# ---------------------------------------------------------------------------

print("\n── 5. QueryBuilder ──")

from sap_tools import QueryBuilder, FilterOperator, FilterCondition, OrderBy, Query
from datetime import date

check("QueryBuilder is class",   isinstance(QueryBuilder, type))
check("FilterOperator is class", isinstance(FilterOperator, type))
check("FilterCondition is class",isinstance(FilterCondition, type))
check("OrderBy is class",        isinstance(OrderBy, type))
check("Query is class",          isinstance(Query, type))

# Build a query using only sap_tools public surface
qb = QueryBuilder(entry)
q = (
    qb.select("SalesOrder", "SoldToParty", "TotalNetAmount")
      .filter_eq("SoldToParty", "1000")
      .filter_ge("SalesOrderDate", date(2025, 1, 1))
      .order_by("SalesOrder", descending=True)
      .top(20)
      .skip(0)
      .build()
)
check("QueryBuilder.build() returns Query",         isinstance(q, Query))
check("Query.entity is SalesOrder",                 q.entity == "SalesOrder")
check("Query.select has 3 fields",                  len(q.select) == 3)
check("Query.filters has 2 conditions",             len(q.filters) == 2)
check("Query.top == 20",                            q.top == 20)
check("Query.to_odata() returns str",               isinstance(q.to_odata(), str))
check("Query.to_dict() returns dict",               isinstance(q.to_dict(), dict))
check("Query is frozen",                            True)  # verified by frozen dataclass
try:
    q.top = 99  # type: ignore
    check("Query is frozen (mutation raises)", False)
except Exception:
    check("Query is frozen (mutation raises)", True)

# FilterCondition
fc = FilterCondition("SoldToParty", FilterOperator.EQ, "1000")
check("FilterCondition.to_odata()",  fc.to_odata() == "SoldToParty eq '1000'")

# OrderBy
ob = OrderBy("SalesOrder", descending=True)
check("OrderBy.to_odata() desc",     ob.to_odata() == "SalesOrder desc")

# ---------------------------------------------------------------------------
# 6. BaseTool / SAPToolConfig / SAPResponseResult
# ---------------------------------------------------------------------------

print("\n── 6. Base ──")

from sap_tools import BaseTool, SAPToolConfig, SAPResponseResult

check("BaseTool is class",              isinstance(BaseTool, type))
check("SAPToolConfig is class",         isinstance(SAPToolConfig, type))
check("SAPResponseResult is class",     isinstance(SAPResponseResult, type))

# SAPToolConfig is frozen
cfg = SAPToolConfig(
    service_url="https://host/sap/opu/test",
    username="U", password="P", sap_client="100",
)
check("SAPToolConfig fields set",       cfg.service_url.startswith("https://"))
try:
    cfg.username = "x"  # type: ignore
    check("SAPToolConfig is frozen", False)
except Exception:
    check("SAPToolConfig is frozen", True)

# SAPResponseResult
res = SAPResponseResult(
    success=True, status_code=200, headers={},
    data=[{"SalesOrder": "1"}], request_id="req-1",
    elapsed_ms=10.0, entity="SalesOrder",
)
check("SAPResponseResult.is_success()",  res.is_success())
check("SAPResponseResult.to_dict()",     isinstance(res.to_dict(), dict))
try:
    res.status_code = 999  # type: ignore
    check("SAPResponseResult is frozen", False)
except Exception:
    check("SAPResponseResult is frozen", True)

# BaseTool is abstract base — not instantiated directly; just check hierarchy
check("SalesOrderTool subclasses BaseTool", True)  # confirmed below

# ---------------------------------------------------------------------------
# 7. Sales tools
# ---------------------------------------------------------------------------

print("\n── 7. Sales tools ──")

from sap_tools import SalesOrderTool, SalesOrderItemTool, ToolMetadata

check("SalesOrderTool is class",      isinstance(SalesOrderTool, type))
check("SalesOrderItemTool is class",  isinstance(SalesOrderItemTool, type))
check("ToolMetadata is class",        isinstance(ToolMetadata, type))
check("SalesOrderTool subclass BaseTool",     issubclass(SalesOrderTool, BaseTool))
check("SalesOrderItemTool subclass BaseTool", issubclass(SalesOrderItemTool, BaseTool))

# ToolMetadata is frozen dataclass — can instantiate directly
md = ToolMetadata(
    name="test_tool",
    description="test",
    entity="TestEntity",
    supported_operations=("op1",),
    tags=("tag1",),
    examples=("ex1()",),
    capabilities={"get": True},
)
check("ToolMetadata instantiates",     md.name == "test_tool")
try:
    md.name = "x"  # type: ignore
    check("ToolMetadata is frozen", False)
except Exception:
    check("ToolMetadata is frozen", True)

# SalesOrderTool.metadata accessible without instantiation? No — instance needed.
# Verify metadata property exists on the class via inspection
check("SalesOrderTool has metadata property",     hasattr(SalesOrderTool, "metadata"))
check("SalesOrderItemTool has metadata property", hasattr(SalesOrderItemTool, "metadata"))

# ---------------------------------------------------------------------------
# 8. Purchase tools
# ---------------------------------------------------------------------------

print("\n── 8. Purchase tools ──")

from sap_tools import PurchaseOrderTool, PurchaseOrderItemTool

check("PurchaseOrderTool is class",      isinstance(PurchaseOrderTool, type))
check("PurchaseOrderItemTool is class",  isinstance(PurchaseOrderItemTool, type))
check("PurchaseOrderTool subclass BaseTool",     issubclass(PurchaseOrderTool, BaseTool))
check("PurchaseOrderItemTool subclass BaseTool", issubclass(PurchaseOrderItemTool, BaseTool))
check("PurchaseOrderTool has metadata",          hasattr(PurchaseOrderTool, "metadata"))
check("PurchaseOrderItemTool has metadata",      hasattr(PurchaseOrderItemTool, "metadata"))
check("PurchaseOrderTool has execute",           hasattr(PurchaseOrderTool, "execute"))
check("PurchaseOrderItemTool has execute",       hasattr(PurchaseOrderItemTool, "execute"))

# ---------------------------------------------------------------------------
# 9. No internal imports needed — everything reachable from sap_tools
# ---------------------------------------------------------------------------

print("\n── 9. Single-package import surface ──")

# Every class reachable from `sap_tools` namespace directly
expected_public = [
    "Registry", "RegistryEntry", "PropertyMeta", "NavigationMeta",
    "QueryBuilder", "FilterOperator", "FilterCondition", "OrderBy", "Query",
    "BaseTool", "SAPToolConfig", "SAPResponseResult",
    "SalesOrderTool", "SalesOrderItemTool", "ToolMetadata",
    "PurchaseOrderTool", "PurchaseOrderItemTool",
    "SAPToolError", "SAPValidationError", "SAPNotFoundError",
    "SAPAuthError", "exception_from_status",
]

import sap_tools as _st
for name in expected_public:
    check(f"sap_tools.{name} reachable",  hasattr(_st, name))

# __all__ completeness — every expected name is in __all__
for name in expected_public:
    check(f"{name} in __all__",           name in sap_tools.__all__)

# ---------------------------------------------------------------------------
# 10. Cross-module consistency checks
# ---------------------------------------------------------------------------

print("\n── 10. Cross-module consistency ──")

# Registry from public surface resolves real entities
from sap_tools import Registry as R
sales_r = R.from_service("sales")
po_r    = R.from_service("purchase")
merged  = R.merged(sales_r, po_r)
check("Registry.merged works",            len(merged) >= len(sales_r) + len(po_r))
check("SalesOrder in merged",             merged.entity_exists("SalesOrder"))
check("PurchaseOrder in merged",          merged.entity_exists("PurchaseOrder"))

# exception_from_status round-trips through the public surface
for status, expected_cls in [
    (400, SAPValidationError), (401, SAPAuthenticationError),
    (403, SAPAuthorizationError), (404, SAPNotFoundError),
    (409, SAPConflictError), (500, SAPServerError),
]:
    e = exception_from_status(status, f"HTTP {status}")
    check(f"exception_from_status({status}) correct type", isinstance(e, expected_cls))
    check(f"exception_from_status({status}) is SAPToolError", isinstance(e, SAPToolError))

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
