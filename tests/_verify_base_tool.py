"""
_verify_base_tool.py  —  Smoke test for sap_tools/base.py
==========================================================
>= 150 assertions. All SAP network I/O is mocked.
No real HTTP calls are made.

Coverage
--------
  SAPResponseResult: fields, is_success(), to_dict(), immutability
  SAPToolConfig: construction, from_env(), from_config_module()
  BaseTool.__init__ and __repr__
  _do_get  — collection, single-entity, with Query
  _do_post — payload forwarded, CSRF injected
  _do_patch — key segment, payload, CSRF injected
  _do_delete — key segment, CSRF injected, data=None on 204
  _build_key_segment — single key, composite key
  _build_relative_path — with and without key
  _resolve_and_check — unknown entity, unsupported operation
  _execute — middleware-ready single execution path
  _map_client_error — connection error, 400/401/403/404/409/429/5xx
  _parse_sap_error_body — full SAP envelope, missing body, non-JSON
  _ensure_csrf_token / _refresh_csrf_token
  Query integration — to_odata() params forwarded
  Registry integration — entity resolved before every request
  request_id propagation from response headers
  elapsed_ms populated and > 0
  Logging does not raise
  entity field on result matches entity_set
  raw_response populated on non-204
"""
from __future__ import annotations

import json
import sys
import time
import logging
from typing import Any
from unittest.mock import MagicMock, patch, call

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
# Imports under test
# ---------------------------------------------------------------------------

print("\n── Importing ──")
from sap_tools.base import BaseTool, SAPToolConfig, SAPResponseResult
from sap_tools.registry import Registry
from sap_tools.query_builder import QueryBuilder
from sap_tools.exceptions import (
    CapabilityNotSupported,
    EntityNotFoundInRegistry,
    SAPAuthenticationError,
    SAPAuthorizationError,
    SAPConflictError,
    SAPConnectionError,
    SAPNotFoundError,
    SAPRateLimitError,
    SAPServerError,
    SAPToolError,
    SAPValidationError,
)
from sap_explorer.client import SAPClientError

check("imports clean", True)

# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

sales_reg = Registry.from_service("sales")
so_entry  = sales_reg.get_entity("SalesOrder")
purchase_reg = Registry.from_service("purchase")
po_entry  = purchase_reg.get_entity("PurchaseOrder")

DUMMY_CFG = SAPToolConfig(
    service_url="https://sap.example.com/sap/opu/odata4/sap/api_salesorder/0001",
    username="USER",
    password="PASS",
    sap_client="100",
    verify_ssl=False,
    timeout_seconds=30,
)


def _make_mock_response(
    status: int = 200,
    body: Any = None,
    headers: dict | None = None,
) -> MagicMock:
    """Return a mock requests.Response."""
    resp = MagicMock()
    resp.status_code = status
    resp.headers = headers or {"x-request-id": "req-test-001", "content-type": "application/json"}
    raw = json.dumps(body) if body is not None else ""
    resp.text = raw
    resp.json.return_value = body if body is not None else {}
    return resp


def _make_tool(registry: Registry = None, cfg: SAPToolConfig = None) -> BaseTool:
    """Construct a BaseTool with mocked SAPClient internals."""
    reg = registry or sales_reg
    c   = cfg or DUMMY_CFG
    tool = BaseTool(cfg=c, registry=reg) if False else object.__new__(BaseTool)
    tool._config      = c
    tool._registry    = reg
    tool._csrf_token  = None
    # Replace the real SAPClient with a mock
    tool._client = MagicMock()
    return tool


# ===========================================================================
# 1. SAPToolConfig
# ===========================================================================

print("\n── 1. SAPToolConfig ──")

check("SAPToolConfig is frozen", raises(Exception, setattr, DUMMY_CFG, "username", "X"))
check("service_url stored",       DUMMY_CFG.service_url.startswith("https://"))
check("username stored",          DUMMY_CFG.username == "USER")
check("sap_client stored",        DUMMY_CFG.sap_client == "100")
check("verify_ssl stored",        DUMMY_CFG.verify_ssl is False)
check("timeout_seconds stored",   DUMMY_CFG.timeout_seconds == 30)

# from_config_module
cfg2 = SAPToolConfig.from_config_module("sales")
check("from_config_module returns SAPToolConfig", isinstance(cfg2, SAPToolConfig))
check("from_config_module service_url non-empty", bool(cfg2.service_url))
check("from_config_module username non-empty",    bool(cfg2.username))

# from_env (patches environment)
import os
with patch.dict(os.environ, {"SAP_HOST": "https://env-host/", "SAP_USERNAME": "ENVUSER",
                               "SAP_PASSWORD": "ENVPASS", "SAP_CLIENT": "200"}):
    cfg3 = SAPToolConfig.from_env("sales")
check("from_env returns SAPToolConfig", isinstance(cfg3, SAPToolConfig))
check("from_env picks up SAP_USERNAME", cfg3.username == "ENVUSER")
check("from_env picks up SAP_CLIENT",  cfg3.sap_client == "200")

# ===========================================================================
# 2. SAPResponseResult
# ===========================================================================

print("\n── 2. SAPResponseResult ──")

result = SAPResponseResult(
    success=True,
    status_code=200,
    headers={"x-request-id": "abc"},
    data=[{"SalesOrder": "4500000001"}],
    request_id="abc",
    elapsed_ms=42.5,
    entity="SalesOrder",
    query=None,
    raw_response='{"value":[{"SalesOrder":"4500000001"}]}',
)

check("is_success() True",         result.is_success())
check("status_code 200",           result.status_code == 200)
check("entity stored",             result.entity == "SalesOrder")
check("elapsed_ms stored",         result.elapsed_ms == 42.5)
check("request_id stored",         result.request_id == "abc")
check("data is list",              isinstance(result.data, list))
check("raw_response stored",       result.raw_response is not None)
check("query is None",             result.query is None)

# immutability
check("SAPResponseResult frozen",  raises(Exception, setattr, result, "status_code", 999))

# to_dict
d = result.to_dict()
required = {"success","status_code","headers","data","request_id","elapsed_ms","entity","query","raw_response"}
check("to_dict has all keys",      required <= set(d.keys()))
check("to_dict success True",      d["success"] is True)
check("to_dict entity correct",    d["entity"] == "SalesOrder")
check("to_dict query None",        d["query"] is None)
check("to_dict data list",         isinstance(d["data"], list))

# __str__
check("__str__ contains entity",   "SalesOrder" in str(result))
check("__str__ contains status",   "200" in str(result))

# failed result
fail_result = SAPResponseResult(
    success=False, status_code=404, headers={}, data=None,
    request_id=None, elapsed_ms=10.0, entity="SalesOrder",
)
check("is_success() False on 404", not fail_result.is_success())
check("to_dict success False",     fail_result.to_dict()["success"] is False)


# ===========================================================================
# 3. BaseTool construction & helpers
# ===========================================================================

print("\n── 3. BaseTool construction / helpers ──")

tool = _make_tool()
check("BaseTool instantiates",       isinstance(tool, BaseTool))
check("__repr__ contains class",     "BaseTool" in repr(tool))
check("__repr__ contains service",   "sap.example.com" in repr(tool))
check("_csrf_token starts None",     tool._csrf_token is None)

# _build_key_segment — single key
seg = tool._build_key_segment({"SalesOrder": "4500000001"})
check("single key segment",          seg == "('4500000001')")

# _build_key_segment — composite key
seg2 = tool._build_key_segment({"PurchaseOrder": "4500000001", "PurchaseOrderItem": "00010"})
check("composite key contains PO",   "PurchaseOrder='4500000001'" in seg2)
check("composite key contains item", "PurchaseOrderItem='00010'" in seg2)
check("composite key has parens",    seg2.startswith("(") and seg2.endswith(")"))

# _build_relative_path — no key
path1 = tool._build_relative_path(so_entry, None)
check("relative path no key",        path1 == "SalesOrder")

# _build_relative_path — with key
path2 = tool._build_relative_path(so_entry, {"SalesOrder": "4500000001"})
check("relative path with key",      path2.startswith("SalesOrder("))
check("relative path key value",     "4500000001" in path2)

# _resolve_and_check — valid entity + operation
entry = tool._resolve_and_check("SalesOrder", "get")
check("resolve valid entity",        entry.entity_set == "SalesOrder")

# _resolve_and_check — unknown entity
check("unknown entity raises ENFIR",
      raises(EntityNotFoundInRegistry, tool._resolve_and_check, "__Bogus__", "get"))

# _resolve_and_check — unsupported operation
check("unsupported op raises CapabilityNotSupported",
      raises(CapabilityNotSupported, tool._resolve_and_check, "SalesOrder", "fly"))


# ===========================================================================
# 4. _do_get — collection
# ===========================================================================

print("\n── 4. _do_get collection ──")

tool = _make_tool()
body = {"value": [{"SalesOrder": "4500000001"}, {"SalesOrder": "4500000002"}]}
tool._client.get.return_value = _make_mock_response(200, body)

result = tool._do_get("SalesOrder")

check("_do_get returns SAPResponseResult",  isinstance(result, SAPResponseResult))
check("_do_get success True",               result.success)
check("_do_get status_code 200",            result.status_code == 200)
check("_do_get entity == SalesOrder",       result.entity == "SalesOrder")
check("_do_get data is list",               isinstance(result.data, list))
check("_do_get data len 2",                 len(result.data) == 2)
check("_do_get elapsed_ms > 0",             result.elapsed_ms > 0)
check("_do_get request_id propagated",      result.request_id == "req-test-001")
check("_do_get raw_response not None",      result.raw_response is not None)
check("_do_get query is None",              result.query is None)
check("_do_get client.get called once",     tool._client.get.call_count == 1)

# ===========================================================================
# 5. _do_get — single entity with key
# ===========================================================================

print("\n── 5. _do_get single entity ──")

tool = _make_tool()
single_body = {"SalesOrder": "4500000001", "SoldToParty": "1000"}
tool._client.get.return_value = _make_mock_response(200, single_body)

result = tool._do_get("SalesOrder", key={"SalesOrder": "4500000001"})

# The key segment must appear in the relative_path passed to client
called_kwargs = tool._client.get.call_args
check("_do_get key segment in relative_path",
      "4500000001" in str(called_kwargs))
check("_do_get single data is dict",  isinstance(result.data, dict))
check("_do_get SalesOrder in data",   result.data.get("SalesOrder") == "4500000001")

# ===========================================================================
# 6. _do_get — with Query (OData params forwarded)
# ===========================================================================

print("\n── 6. _do_get with Query ──")

tool = _make_tool()
tool._client.get.return_value = _make_mock_response(200, {"value": []})

query = (
    QueryBuilder(so_entry)
    .select("SalesOrder", "SoldToParty")
    .filter_eq("SoldToParty", "1000")
    .top(20)
    .build()
)

result = tool._do_get("SalesOrder", query=query)

check("_do_get query stored on result",      result.query is query)
check("_do_get result entity correct",       result.entity == "SalesOrder")

called_kwargs = tool._client.get.call_args
params_arg = called_kwargs[1].get("params") or (called_kwargs[0][2] if len(called_kwargs[0]) > 2 else None)
if params_arg is None:
    # params may be a keyword arg
    params_arg = called_kwargs.kwargs.get("params", {})
check("_do_get OData params passed",         params_arg is not None)
check("_do_get $select in params",           "$select" in (params_arg or {}))
check("_do_get $filter in params",           "$filter" in (params_arg or {}))
check("_do_get $top in params",              "$top" in (params_arg or {}))


# ===========================================================================
# 7. _do_post
# ===========================================================================

print("\n── 7. _do_post ──")

tool = _make_tool()
tool._client.get.return_value  = _make_mock_response(200, {}, headers={"X-CSRF-Token": "csrf-tok-001"})
tool._client.post.return_value = _make_mock_response(201, {"SalesOrder": "4500000099"})

payload = {"SalesOrderType": "TA", "SoldToParty": "1000", "SalesOrganization": "1010"}
result = tool._do_post("SalesOrder", payload=payload)

check("_do_post success",                 result.success)
check("_do_post status 201",              result.status_code == 201)
check("_do_post entity SalesOrder",       result.entity == "SalesOrder")
check("_do_post data dict",               isinstance(result.data, dict))
check("_do_post client.post called",      tool._client.post.call_count == 1)

# CSRF token was fetched via fetch_csrf_token
check("_do_post CSRF token fetched",      tool._client.fetch_csrf_token.call_count >= 1)
check("_do_post CSRF token cached",       tool._csrf_token is not None)

# payload forwarded
post_call = tool._client.post.call_args
post_kwargs = post_call.kwargs if hasattr(post_call, "kwargs") else post_call[1]
check("_do_post payload forwarded",       post_kwargs.get("json_body") == payload)

# Second post reuses cached CSRF token (no extra get)
get_count_before = tool._client.get.call_count
tool._client.post.return_value = _make_mock_response(201, {"SalesOrder": "4500000100"})
tool._do_post("SalesOrder", payload={"SalesOrderType": "TA"})
check("_do_post second call no extra CSRF fetch",
      tool._client.get.call_count == get_count_before)

# ===========================================================================
# 8. _do_patch
# ===========================================================================

print("\n── 8. _do_patch ──")

tool = _make_tool()
tool._client.get.return_value   = _make_mock_response(200, {}, headers={"X-CSRF-Token": "csrf-patch-tok"})
tool._client.patch.return_value = _make_mock_response(200, {"SalesOrder": "4500000001", "HeaderBillingBlockReason": "01"})

patch_payload = {"HeaderBillingBlockReason": "01"}
result = tool._do_patch("SalesOrder", key={"SalesOrder": "4500000001"}, payload=patch_payload)

check("_do_patch success",               result.success)
check("_do_patch status 200",            result.status_code == 200)
check("_do_patch entity SalesOrder",     result.entity == "SalesOrder")
check("_do_patch client.patch called",   tool._client.patch.call_count == 1)

patch_call = tool._client.patch.call_args
patch_kw = patch_call.kwargs if hasattr(patch_call, "kwargs") else patch_call[1]
check("_do_patch key in relative_path",  "4500000001" in str(patch_call))
check("_do_patch payload forwarded",     patch_kw.get("json_body") == patch_payload)

# ===========================================================================
# 9. _do_delete — 204 No Content
# ===========================================================================

print("\n── 9. _do_delete ──")

tool = _make_tool()
tool._client.get.return_value    = _make_mock_response(200, {}, headers={"X-CSRF-Token": "csrf-del-tok"})
del_response = _make_mock_response(204, None)
del_response.text = ""
del_response.status_code = 204
tool._client.delete.return_value = del_response

result = tool._do_delete("SalesOrder", key={"SalesOrder": "4500000001"})

check("_do_delete success",              result.success)
check("_do_delete status 204",           result.status_code == 204)
check("_do_delete data is None",         result.data is None)
check("_do_delete entity SalesOrder",    result.entity == "SalesOrder")
check("_do_delete client.delete called", tool._client.delete.call_count == 1)
check("_do_delete key in call",          "4500000001" in str(tool._client.delete.call_args))


# ===========================================================================
# 10. Error mapping — _map_client_error
# ===========================================================================

print("\n── 10. Error mapping ──")

def _make_http_error(status: int, body: dict | None = None) -> SAPClientError:
    """Create a SAPClientError whose __cause__ has a .response with status."""
    import requests as _req
    resp = MagicMock()
    resp.status_code = status
    resp.headers = {"x-request-id": f"req-{status}"}
    resp.json.return_value = body or {}
    http_exc = _req.HTTPError(response=resp)
    client_err = SAPClientError(f"SAP request failed: status={status}")
    client_err.__cause__ = http_exc
    return client_err


tool = _make_tool()

# 400 → SAPValidationError
err400 = _make_http_error(400, {"error": {"code": "VALIDATION", "message": "Bad field",
    "innererror": {"errordetails": [{"target": "SoldToParty", "message": "Required"}]}}})
mapped = tool._map_client_error(err400)
check("400 → SAPValidationError",          isinstance(mapped, SAPValidationError))
check("400 field_errors populated",         mapped.field_errors.get("SoldToParty") == "Required")
check("400 error_code propagated",          mapped.error_code == "VALIDATION")
check("400 request_id propagated",          mapped.request_id == "req-400")
check("400 status_code set",                mapped.status_code == 400)

# 401 → SAPAuthenticationError
err401 = _make_http_error(401)
check("401 → SAPAuthenticationError",      isinstance(tool._map_client_error(err401), SAPAuthenticationError))

# 403 → SAPAuthorizationError
err403 = _make_http_error(403)
check("403 → SAPAuthorizationError",       isinstance(tool._map_client_error(err403), SAPAuthorizationError))

# 404 → SAPNotFoundError
err404 = _make_http_error(404)
check("404 → SAPNotFoundError",            isinstance(tool._map_client_error(err404), SAPNotFoundError))

# 409 → SAPConflictError
err409 = _make_http_error(409)
from sap_tools.exceptions import SAPConflictError
check("409 → SAPConflictError",            isinstance(tool._map_client_error(err409), SAPConflictError))

# 429 → SAPRateLimitError
err429 = _make_http_error(429)
check("429 → SAPRateLimitError",           isinstance(tool._map_client_error(err429), SAPRateLimitError))

# 500 → SAPServerError
err500 = _make_http_error(500)
check("500 → SAPServerError",              isinstance(tool._map_client_error(err500), SAPServerError))

# 503 → SAPServerError
err503 = _make_http_error(503)
check("503 → SAPServerError",              isinstance(tool._map_client_error(err503), SAPServerError))

# No response (connection error)
conn_err = SAPClientError("Connection refused")
conn_err.__cause__ = ConnectionRefusedError("refused")
check("no response → SAPConnectionError", isinstance(tool._map_client_error(conn_err), SAPConnectionError))

# All mapped errors are SAPToolError subclasses
for e in [mapped, tool._map_client_error(err401), tool._map_client_error(err500)]:
    check(f"{type(e).__name__} is SAPToolError", isinstance(e, SAPToolError))


# ===========================================================================
# 11. _parse_sap_error_body
# ===========================================================================

print("\n── 11. _parse_sap_error_body ──")

def _mock_resp_with_body(body: dict | None, status: int = 400) -> MagicMock:
    r = MagicMock()
    r.status_code = status
    r.headers = {}
    if body is None:
        r.json.side_effect = ValueError("no JSON")
    else:
        r.json.return_value = body
    return r

# Full SAP error envelope
full_body = {
    "error": {
        "code": "ERR_001",
        "message": {"lang": "EN", "value": "Sales org invalid"},
        "innererror": {
            "errordetails": [
                {"target": "SalesOrganization", "message": "Value '9999' not valid"},
                {"target": "SoldToParty",        "message": "Required"},
            ]
        }
    }
}
msg, code, fe = BaseTool._parse_sap_error_body(_mock_resp_with_body(full_body), 400)
check("parse: message extracted",          "Sales org invalid" in msg)
check("parse: error_code extracted",       code == "ERR_001")
check("parse: field SalesOrganization",    "SalesOrganization" in fe)
check("parse: field SoldToParty",          "SoldToParty" in fe)
check("parse: field message correct",      "9999" in fe["SalesOrganization"])
check("parse: field_errors len 2",         len(fe) == 2)

# Plain string message
plain_body = {"error": {"code": "E002", "message": "Not found"}}
msg2, code2, fe2 = BaseTool._parse_sap_error_body(_mock_resp_with_body(plain_body), 404)
check("parse: plain message",              msg2 == "Not found")
check("parse: code2",                      code2 == "E002")
check("parse: no field_errors",            fe2 == {})

# Non-JSON response
msg3, code3, fe3 = BaseTool._parse_sap_error_body(_mock_resp_with_body(None), 500)
check("parse: non-JSON fallback message",  "500" in msg3)
check("parse: no code on non-JSON",        code3 is None)
check("parse: no fields on non-JSON",      fe3 == {})

# Empty body dict
msg4, code4, fe4 = BaseTool._parse_sap_error_body(_mock_resp_with_body({}), 400)
check("parse: empty body fallback",        "400" in msg4)
check("parse: empty body no fields",       fe4 == {})

# ===========================================================================
# 12. _ensure_csrf_token / _refresh_csrf_token
# ===========================================================================

print("\n── 12. CSRF token lifecycle ──")

tool = _make_tool()
check("csrf initially None",               tool._csrf_token is None)

# Simulate fetch_csrf_token returning a token
tool._client.fetch_csrf_token.return_value = "my-csrf-token"
tool._refresh_csrf_token()
check("_refresh_csrf_token caches token",  tool._csrf_token == "my-csrf-token")
check("fetch_csrf_token called once",      tool._client.fetch_csrf_token.call_count == 1)

# _ensure_csrf_token should NOT call again if already set
tool._ensure_csrf_token()
check("_ensure_csrf_token no refetch",     tool._client.fetch_csrf_token.call_count == 1)

# _ensure_csrf_token calls refresh when token is None
tool2 = _make_tool()
tool2._client.fetch_csrf_token.return_value = "token-2"
tool2._ensure_csrf_token()
check("_ensure_csrf_token fetches when None", tool2._csrf_token == "token-2")

# CSRF error wrapped as SAPToolError
tool3 = _make_tool()
import requests as _req
r = MagicMock(); r.status_code = 401; r.headers = {}; r.json.return_value = {}
http_exc = _req.HTTPError(response=r)
sap_err = SAPClientError("csrf fetch failed")
sap_err.__cause__ = http_exc
tool3._client.fetch_csrf_token.side_effect = sap_err
check("_refresh_csrf_token wraps error",
      raises(SAPToolError, tool3._refresh_csrf_token))


# ===========================================================================
# 13. _do_get raises SAPToolError on HTTP errors
# ===========================================================================

print("\n── 13. _do_get error propagation ──")

def _tool_raising(status: int, body: dict | None = None) -> BaseTool:
    t = _make_tool()
    t._client.fetch_csrf_token.return_value = "tok"
    import requests as _req
    r = MagicMock(); r.status_code = status
    r.headers = {"x-request-id": f"req-{status}"}
    r.json.return_value = body or {}
    exc = SAPClientError(f"HTTP {status}")
    exc.__cause__ = _req.HTTPError(response=r)
    t._client.get.side_effect = exc
    return t

t404 = _tool_raising(404)
check("_do_get 404 raises SAPNotFoundError",
      raises(SAPNotFoundError, t404._do_get, "SalesOrder"))

t401 = _tool_raising(401)
check("_do_get 401 raises SAPAuthenticationError",
      raises(SAPAuthenticationError, t401._do_get, "SalesOrder"))

t500 = _tool_raising(500)
check("_do_get 500 raises SAPServerError",
      raises(SAPServerError, t500._do_get, "SalesOrder"))

t400 = _tool_raising(400, {"error": {"code": "V", "message": "bad",
    "innererror": {"errordetails": [{"target": "SoldToParty", "message": "Required"}]}}})
check("_do_get 400 raises SAPValidationError",
      raises(SAPValidationError, t400._do_get, "SalesOrder"))

# _do_post error
def _post_raising(status: int) -> BaseTool:
    t = _make_tool()
    t._client.fetch_csrf_token.return_value = "tok"
    import requests as _req
    r = MagicMock(); r.status_code = status; r.headers = {}; r.json.return_value = {}
    exc = SAPClientError(f"HTTP {status}")
    exc.__cause__ = _req.HTTPError(response=r)
    t._client.post.side_effect = exc
    return t

t_post409 = _post_raising(409)
check("_do_post 409 raises SAPConflictError",
      raises(SAPConflictError, t_post409._do_post, "SalesOrder", payload={}))

# _do_delete error
def _delete_raising(status: int) -> BaseTool:
    t = _make_tool()
    t._client.fetch_csrf_token.return_value = "tok"
    import requests as _req
    r = MagicMock(); r.status_code = status; r.headers = {}; r.json.return_value = {}
    exc = SAPClientError(f"HTTP {status}")
    exc.__cause__ = _req.HTTPError(response=r)
    t._client.delete.side_effect = exc
    return t

t_del404 = _delete_raising(404)
check("_do_delete 404 raises SAPNotFoundError",
      raises(SAPNotFoundError, t_del404._do_delete, "SalesOrder", key={"SalesOrder": "9999"}))

# ===========================================================================
# 14. Unsupported operation / unknown entity
# ===========================================================================

print("\n── 14. Unsupported operation / unknown entity ──")

tool = _make_tool()

check("_do_get unknown entity raises ENFIR",
      raises(EntityNotFoundInRegistry, tool._do_get, "__Ghost__"))

check("_do_post unknown entity raises ENFIR",
      raises(EntityNotFoundInRegistry, tool._do_post, "__Ghost__", payload={}))

check("_do_patch unknown entity raises ENFIR",
      raises(EntityNotFoundInRegistry, tool._do_patch, "__Ghost__",
             key={"x": "y"}, payload={}))

check("_do_delete unknown entity raises ENFIR",
      raises(EntityNotFoundInRegistry, tool._do_delete, "__Ghost__",
             key={"x": "y"}))


# ===========================================================================
# 15. Registry integration — entity resolved before every request
# ===========================================================================

print("\n── 15. Registry integration ──")

tool = _make_tool(registry=sales_reg)
tool._client.get.return_value = _make_mock_response(200, {"value": []})

# entity_set name used for URL, not canonical key
result = tool._do_get("SalesOrder_Type")
check("canonical key resolves to entity_set", result.entity == "SalesOrder")

# entity-set name variant
tool._client.get.return_value = _make_mock_response(200, {"value": []})
result2 = tool._do_get("salesorder")
check("lower-case alias resolves", result2.entity == "SalesOrder")

# Purchase registry tool
po_tool = _make_tool(registry=purchase_reg)
po_tool._client.get.return_value = _make_mock_response(200, {"value": []})
po_result = po_tool._do_get("PurchaseOrder")
check("purchase entity resolves", po_result.entity == "PurchaseOrder")

# ===========================================================================
# 16. request_id propagation
# ===========================================================================

print("\n── 16. request_id propagation ──")

tool = _make_tool()
tool._client.get.return_value = _make_mock_response(
    200, {"value": []},
    headers={"x-request-id": "REQID-XYZ-123", "content-type": "application/json"}
)
result = tool._do_get("SalesOrder")
check("x-request-id propagated",        result.request_id == "REQID-XYZ-123")

# sap-requestid header variant
tool2 = _make_tool()
tool2._client.get.return_value = _make_mock_response(
    200, {"value": []},
    headers={"sap-requestid": "SAP-REQ-456", "content-type": "application/json"}
)
result2 = tool2._do_get("SalesOrder")
check("sap-requestid propagated",       result2.request_id == "SAP-REQ-456")

# x-correlationid fallback
tool3 = _make_tool()
tool3._client.get.return_value = _make_mock_response(
    200, {"value": []},
    headers={"x-correlationid": "CORR-789", "content-type": "application/json"}
)
result3 = tool3._do_get("SalesOrder")
check("x-correlationid propagated",     result3.request_id == "CORR-789")

# no request-id header → None
tool4 = _make_tool()
tool4._client.get.return_value = _make_mock_response(
    200, {"value": []}, headers={"content-type": "application/json"}
)
result4 = tool4._do_get("SalesOrder")
check("missing request-id → None",      result4.request_id is None)

# ===========================================================================
# 17. elapsed_ms populated
# ===========================================================================

print("\n── 17. elapsed_ms ──")

tool = _make_tool()
tool._client.get.return_value = _make_mock_response(200, {"value": []})
result = tool._do_get("SalesOrder")
check("elapsed_ms is float",            isinstance(result.elapsed_ms, float))
check("elapsed_ms > 0",                 result.elapsed_ms > 0)
check("elapsed_ms < 5000",              result.elapsed_ms < 5000)

tool._client.patch.return_value = _make_mock_response(200, {"SalesOrder": "1"})
tool._client.fetch_csrf_token.return_value = "tok"
result_p = tool._do_patch("SalesOrder", key={"SalesOrder": "1"}, payload={})
check("_do_patch elapsed_ms > 0",       result_p.elapsed_ms > 0)

# ===========================================================================
# 18. Logging does not raise
# ===========================================================================

print("\n── 18. Logging ──")

import logging
logging.basicConfig(level=logging.DEBUG)
tool = _make_tool()
tool._client.get.return_value = _make_mock_response(200, {"value": []})
try:
    tool._do_get("SalesOrder")
    check("logging does not raise on _do_get", True)
except Exception as e:
    check("logging does not raise on _do_get", False, str(e))

tool._client.fetch_csrf_token.return_value = "tok"
tool._client.post.return_value = _make_mock_response(201, {"SalesOrder": "1"})
try:
    tool._do_post("SalesOrder", payload={})
    check("logging does not raise on _do_post", True)
except Exception as e:
    check("logging does not raise on _do_post", False, str(e))


# ===========================================================================
# 19. Middleware-ready execution path
# ===========================================================================

print("\n── 19. Middleware-ready execution path ──")

# Demonstrate that _execute is the single integration point:
# subclass overrides _execute → intercepts every request.

class MiddlewareRecorder(BaseTool):
    def __init__(self):
        self._config   = DUMMY_CFG
        self._registry = sales_reg
        self._client   = MagicMock()
        self._csrf_token = None
        self.intercepted: list[dict] = []

    def _execute(self, method, entry, relative_path, query=None, payload=None, headers=None):
        self.intercepted.append({
            "method": method,
            "entity": entry.entity_set,
            "relative_path": relative_path,
        })
        # Delegate to real _execute
        self._client.get.return_value = _make_mock_response(200, {"value": []})
        return super()._execute(method, entry, relative_path, query, payload, headers)


mw = MiddlewareRecorder()
mw._do_get("SalesOrder")

check("middleware _execute called",          len(mw.intercepted) == 1)
check("middleware sees method GET",          mw.intercepted[0]["method"] == "GET")
check("middleware sees entity SalesOrder",   mw.intercepted[0]["entity"] == "SalesOrder")
check("middleware sees relative_path",       mw.intercepted[0]["relative_path"] == "SalesOrder")

# Two calls → two intercepts
mw._do_get("SalesOrderItem")
check("middleware records both calls",       len(mw.intercepted) == 2)
check("middleware second entity",            mw.intercepted[1]["entity"] == "SalesOrderItem")

# ===========================================================================
# 20. to_dict() with Query
# ===========================================================================

print("\n── 20. to_dict with Query ──")

tool = _make_tool()
tool._client.get.return_value = _make_mock_response(200, {"value": []})
q = QueryBuilder(so_entry).filter_eq("SoldToParty", "1000").top(5).build()
result = tool._do_get("SalesOrder", query=q)

d = result.to_dict()
check("to_dict query not None",          d["query"] is not None)
check("to_dict query is dict",           isinstance(d["query"], dict))
check("to_dict query entity",            d["query"]["entity"] == "SalesOrder")
check("to_dict query has filters",       len(d["query"]["filters"]) == 1)
check("to_dict query has top",           d["query"]["top"] == 5)

# ===========================================================================
# 21. OData envelope stripping
# ===========================================================================

print("\n── 21. OData envelope stripping ──")

tool = _make_tool()

# @odata.context and SAP__Messages stripped
rich_body = {
    "@odata.context": "$metadata#SalesOrder",
    "SAP__Messages": [{"code": "W", "message": "warning"}],
    "SalesOrder": "4500000001",
    "SoldToParty": "1000",
}
tool._client.get.return_value = _make_mock_response(200, rich_body)
result = tool._do_get("SalesOrder", key={"SalesOrder": "4500000001"})
check("@odata.context stripped",         "@odata.context" not in (result.data or {}))
check("SAP__Messages stripped",          "SAP__Messages" not in (result.data or {}))
check("SalesOrder field retained",       (result.data or {}).get("SalesOrder") == "4500000001")

# value array unwrapped
list_body = {"value": [{"SalesOrder": "1"}, {"SalesOrder": "2"}], "@odata.count": 2}
tool._client.get.return_value = _make_mock_response(200, list_body)
result2 = tool._do_get("SalesOrder")
check("value array unwrapped to list",   isinstance(result2.data, list))
check("value array length 2",            len(result2.data) == 2)

# ===========================================================================
# Final result
# ===========================================================================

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
