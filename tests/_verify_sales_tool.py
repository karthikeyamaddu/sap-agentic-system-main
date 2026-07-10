"""
_verify_sales_tool.py
=====================
Smoke test for sap_tools/sales_tools.py — >= 180 assertions.
All SAP network calls are mocked. No real HTTP traffic.

Coverage
--------
  ToolMetadata fields and immutability
  SalesOrderTool.metadata
  SalesOrderTool.get_order (no expand, with expand combinations)
  SalesOrderTool.list_orders (no filters, all filters)
  SalesOrderTool.search_orders
  SalesOrderTool.get_order_status
  SalesOrderTool.get_items
  SalesOrderTool.get_partners
  SalesOrderTool.get_pricing
  SalesOrderTool.create_order (minimal, with items, with extra fields)
  SalesOrderTool.update_order
  SalesOrderTool.block_order (delivery, billing, bad type)
  SalesOrderTool.reject_order
  SalesOrderTool.delete_order
  SalesOrderTool.execute() dispatch
  SalesOrderTool.execute() unknown operation
  SalesOrderItemTool.get_item
  SalesOrderItemTool.list_items
  SalesOrderItemTool.add_item
  SalesOrderItemTool.update_item
  SalesOrderItemTool.reject_item
  SalesOrderItemTool.delete_item
  SalesOrderItemTool.execute() dispatch
  Payload validation: unknown fields rejected before HTTP
  Registry integration: real sales registry used for validation
  QueryBuilder integration: OData params forwarded to _do_get
  expand options wired correctly
  SAP__Messages stripped from results
"""
from __future__ import annotations

import json
import sys
from datetime import date
from typing import Any
from unittest.mock import MagicMock, patch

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
    except Exception as e:
        return False


# ---------------------------------------------------------------------------
# Imports under test
# ---------------------------------------------------------------------------

print("\n── Importing ──")
from sap_tools.sales_tools import SalesOrderTool, SalesOrderItemTool, ToolMetadata
from sap_tools.base import SAPToolConfig, SAPResponseResult
from sap_tools.registry import Registry
from sap_tools.exceptions import SAPValidationError, SAPNotFoundError, SAPToolError

check("imports clean", True)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

sales_reg = Registry.from_service("sales")

DUMMY_CFG = SAPToolConfig(
    service_url="https://sap.example.com/sap/opu/odata4/sap/api_salesorder/0001",
    username="USER", password="PASS", sap_client="100",
    verify_ssl=False, timeout_seconds=30,
)


def _make_result(
    data: Any = None,
    status: int = 200,
    entity: str = "SalesOrder",
) -> SAPResponseResult:
    """Build a mock SAPResponseResult."""
    return SAPResponseResult(
        success=True, status_code=status,
        headers={"x-request-id": "test-001"},
        data=data, request_id="test-001",
        elapsed_ms=5.0, entity=entity,
    )


def _make_tool() -> SalesOrderTool:
    """Build a SalesOrderTool with all BaseTool transport methods mocked."""
    tool = object.__new__(SalesOrderTool)
    tool._config = DUMMY_CFG
    tool._registry = sales_reg
    tool._csrf_token = None
    tool._client = MagicMock()
    # Default mock responses
    tool._do_get    = MagicMock(return_value=_make_result({}))
    tool._do_post   = MagicMock(return_value=_make_result({}))
    tool._do_patch  = MagicMock(return_value=_make_result({}))
    tool._do_delete = MagicMock(return_value=_make_result(None, 204))
    return tool


def _make_item_tool() -> SalesOrderItemTool:
    tool = object.__new__(SalesOrderItemTool)
    tool._config = DUMMY_CFG
    tool._registry = sales_reg
    tool._csrf_token = None
    tool._client = MagicMock()
    tool._do_get    = MagicMock(return_value=_make_result({}, entity="SalesOrderItem"))
    tool._do_post   = MagicMock(return_value=_make_result({}, entity="SalesOrderItem"))
    tool._do_patch  = MagicMock(return_value=_make_result({}, entity="SalesOrderItem"))
    tool._do_delete = MagicMock(return_value=_make_result(None, 204, entity="SalesOrderItem"))
    return tool


# ===========================================================================
# 1. ToolMetadata
# ===========================================================================

print("\n── 1. ToolMetadata ──")

tool = _make_tool()
md = tool.metadata
check("metadata is ToolMetadata", isinstance(md, ToolMetadata))
check("metadata.name", md.name == "sales_order_tool")
check("metadata.entity", md.entity == "SalesOrder")
check("metadata.description non-empty", bool(md.description))
check("metadata.supported_operations is tuple", isinstance(md.supported_operations, tuple))
check("get_order in supported_operations", "get_order" in md.supported_operations)
check("list_orders in supported_operations", "list_orders" in md.supported_operations)
check("create_order in supported_operations", "create_order" in md.supported_operations)
check("update_order in supported_operations", "update_order" in md.supported_operations)
check("delete_order in supported_operations", "delete_order" in md.supported_operations)
check("get_items in supported_operations", "get_items" in md.supported_operations)
check("get_partners in supported_operations", "get_partners" in md.supported_operations)
check("get_pricing in supported_operations", "get_pricing" in md.supported_operations)
check("metadata.tags is tuple", isinstance(md.tags, tuple))
check("'sales' in tags", "sales" in md.tags)
check("metadata.examples non-empty", len(md.examples) > 0)
check("metadata.capabilities has get", md.capabilities.get("get") is True)
check("metadata.capabilities has post", md.capabilities.get("post") is True)
check("metadata.capabilities has patch", md.capabilities.get("patch") is True)
check("metadata.capabilities has delete", md.capabilities.get("delete") is True)
check("ToolMetadata is frozen", raises(Exception, setattr, md, "name", "x"))

# Item tool metadata
itool = _make_item_tool()
imd = itool.metadata
check("item metadata name", imd.name == "sales_order_item_tool")
check("item metadata entity", imd.entity == "SalesOrderItem")
check("get_item in item supported_operations", "get_item" in imd.supported_operations)
check("add_item in item supported_operations", "add_item" in imd.supported_operations)

# ===========================================================================
# 2. get_order
# ===========================================================================

print("\n── 2. get_order ──")

tool = _make_tool()
order_data = {"SalesOrder": "4500000001", "SoldToParty": "1000", "SAP__Messages": []}
tool._do_get.return_value = _make_result(order_data)

result = tool.get_order("4500000001")
check("get_order returns dict", isinstance(result, dict))
check("get_order SalesOrder key", result.get("SalesOrder") == "4500000001")
check("get_order SAP__Messages stripped", "SAP__Messages" not in result)
check("_do_get called once", tool._do_get.call_count == 1)

# key argument forwarded
call_kwargs = tool._do_get.call_args
check("get_order key forwarded", call_kwargs.kwargs.get("key") == {"SalesOrder": "4500000001"})

# no expand by default → query=None
check("get_order no expand → query None", call_kwargs.kwargs.get("query") is None)

# with include_items
tool2 = _make_tool()
tool2._do_get.return_value = _make_result({"SalesOrder": "1"})
tool2.get_order("4500000001", include_items=True)
q = tool2._do_get.call_args.kwargs.get("query")
check("get_order include_items → query not None", q is not None)
check("get_order include_items expand contains _Item", "_Item" in (q.expand if q else []))

# with include_partners
tool3 = _make_tool()
tool3._do_get.return_value = _make_result({"SalesOrder": "1"})
tool3.get_order("4500000001", include_partners=True)
q3 = tool3._do_get.call_args.kwargs.get("query")
check("get_order include_partners expand has _Partner", "_Partner" in (q3.expand if q3 else []))

# with include_pricing
tool4 = _make_tool()
tool4._do_get.return_value = _make_result({"SalesOrder": "1"})
tool4.get_order("4500000001", include_pricing=True)
q4 = tool4._do_get.call_args.kwargs.get("query")
check("get_order include_pricing expand has _PricingElement", "_PricingElement" in (q4.expand if q4 else []))

# all three expands together
tool5 = _make_tool()
tool5._do_get.return_value = _make_result({"SalesOrder": "1"})
tool5.get_order("4500000001", include_items=True, include_partners=True, include_pricing=True)
q5 = tool5._do_get.call_args.kwargs.get("query")
check("get_order all expands present", q5 is not None and len(q5.expand) == 3)


# ===========================================================================
# 3. list_orders
# ===========================================================================

print("\n── 3. list_orders ──")

tool = _make_tool()
rows = [
    {"SalesOrder": "4500000001", "SoldToParty": "1000", "SAP__Messages": []},
    {"SalesOrder": "4500000002", "SoldToParty": "1000"},
]
tool._do_get.return_value = _make_result(rows)

result = tool.list_orders()
check("list_orders returns list", isinstance(result, list))
check("list_orders len 2", len(result) == 2)
check("list_orders SAP__Messages stripped", "SAP__Messages" not in result[0])
check("_do_get called once", tool._do_get.call_count == 1)

# query object forwarded
q = tool._do_get.call_args.kwargs.get("query")
check("list_orders query forwarded", q is not None)
check("list_orders default top=20", q.top == 20)
check("list_orders default skip=0", q.skip == 0)
check("list_orders no filters by default", len(q.filters) == 0)

# with sold_to_party filter
tool2 = _make_tool()
tool2._do_get.return_value = _make_result([])
tool2.list_orders(sold_to_party="1000")
q2 = tool2._do_get.call_args.kwargs.get("query")
import urllib.parse
decoded = urllib.parse.unquote(q2.raw_query_string)
check("list_orders sold_to_party in filter", "SoldToParty" in decoded)
check("list_orders filter value '1000'", "'1000'" in decoded)

# with date range
tool3 = _make_tool()
tool3._do_get.return_value = _make_result([])
tool3.list_orders(order_date_from=date(2025,1,1), order_date_to=date(2025,12,31))
q3 = tool3._do_get.call_args.kwargs.get("query")
dec3 = urllib.parse.unquote(q3.raw_query_string)
check("list_orders date_from in filter", "2025-01-01" in dec3)
check("list_orders date_to in filter", "2025-12-31" in dec3)

# with all filters
tool4 = _make_tool()
tool4._do_get.return_value = _make_result([])
tool4.list_orders(
    sold_to_party="1000",
    sales_organization="1010",
    order_date_from=date(2025,1,1),
    order_date_to=date(2025,12,31),
    status="A",
    fields=["SalesOrder", "SoldToParty"],
    top=50,
    skip=10,
)
q4 = tool4._do_get.call_args.kwargs.get("query")
check("list_orders all filters len=5", len(q4.filters) == 5)
check("list_orders select applied", len(q4.select) == 2)
check("list_orders top=50", q4.top == 50)
check("list_orders skip=10", q4.skip == 10)

# ===========================================================================
# 4. search_orders
# ===========================================================================

print("\n── 4. search_orders ──")

tool = _make_tool()
tool._do_get.return_value = _make_result([{"SalesOrder": "1"}])
result = tool.search_orders("urgent")
check("search_orders returns list", isinstance(result, list))
q = tool._do_get.call_args.kwargs.get("query")
check("search_orders $search set", q.search == "urgent")
check("search_orders default top=20", q.top == 20)

tool2 = _make_tool()
tool2._do_get.return_value = _make_result([])
tool2.search_orders("bike OR bicycle", fields=["SalesOrder"], top=5, skip=0)
q2 = tool2._do_get.call_args.kwargs.get("query")
check("search_orders search expression stored", q2.search == "bike OR bicycle")
check("search_orders select applied", len(q2.select) > 0)
check("search_orders top=5", q2.top == 5)

# ===========================================================================
# 5. get_order_status
# ===========================================================================

print("\n── 5. get_order_status ──")

tool = _make_tool()
status_data = {
    "SalesOrder": "4500000001",
    "OverallSDProcessStatus": "C",
    "OverallDeliveryStatus": "A",
    "OverallBillingBlockStatus": " ",
    "TotalCreditCheckStatus": "B",
    "OverallSDDocumentRejectionSts": " ",
    "OverallDeliveryBlockStatus": " ",
    "TotalBlockStatus": " ",
    "SalesDocApprovalStatus": " ",
    "SalesOrderDownPaymentStatus": " ",
    "OverallOrdReltdBillgStatus": "C",
    "SAP__Messages": [],
}
tool._do_get.return_value = _make_result(status_data)

result = tool.get_order_status("4500000001")
check("get_order_status returns dict", isinstance(result, dict))
check("get_order_status OverallSDProcessStatus present", "OverallSDProcessStatus" in result)
check("get_order_status OverallDeliveryStatus present", "OverallDeliveryStatus" in result)
check("get_order_status TotalCreditCheckStatus present", "TotalCreditCheckStatus" in result)
check("get_order_status SAP__Messages absent", "SAP__Messages" not in result)

# query has $select with status fields only
q = tool._do_get.call_args.kwargs.get("query")
check("get_order_status query has $select", len(q.select) > 0)
check("get_order_status key forwarded",
      tool._do_get.call_args.kwargs.get("key") == {"SalesOrder": "4500000001"})

# ===========================================================================
# 6. get_items
# ===========================================================================

print("\n── 6. get_items ──")

tool = _make_tool()
item_rows = [
    {"SalesOrder": "4500000001", "SalesOrderItem": "000010", "Product": "FG126"},
    {"SalesOrder": "4500000001", "SalesOrderItem": "000020", "Product": "FG127"},
]
tool._do_get.return_value = _make_result(item_rows, entity="SalesOrderItem")

result = tool.get_items("4500000001")
check("get_items returns list", isinstance(result, list))
check("get_items len 2", len(result) == 2)
check("get_items entity_name SalesOrderItem", tool._do_get.call_args.args[0] == "SalesOrderItem")

q = tool._do_get.call_args.kwargs.get("query")
dec = urllib.parse.unquote(q.raw_query_string)
check("get_items filter SalesOrder eq", "SalesOrder" in dec)
check("get_items filter value 4500000001", "4500000001" in dec)

# with fields
tool2 = _make_tool()
tool2._do_get.return_value = _make_result([])
tool2.get_items("4500000001", fields=["SalesOrder", "SalesOrderItem", "Product"])
q2 = tool2._do_get.call_args.kwargs.get("query")
check("get_items select applied", len(q2.select) == 3)

# ===========================================================================
# 7. get_partners
# ===========================================================================

print("\n── 7. get_partners ──")

tool = _make_tool()
partner_rows = [{"SalesOrder": "4500000001", "PartnerFunction": "SP", "Customer": "1000"}]
tool._do_get.return_value = _make_result(partner_rows, entity="SalesOrderPartner")

result = tool.get_partners("4500000001")
check("get_partners returns list", isinstance(result, list))
check("get_partners len 1", len(result) == 1)
check("get_partners entity SalesOrderPartner",
      tool._do_get.call_args.args[0] == "SalesOrderPartner")
q = tool._do_get.call_args.kwargs.get("query")
check("get_partners filter SalesOrder", "SalesOrder" in urllib.parse.unquote(q.raw_query_string))

# ===========================================================================
# 8. get_pricing
# ===========================================================================

print("\n── 8. get_pricing ──")

tool = _make_tool()
pricing_rows = [{"SalesOrder": "4500000001", "PricingProcedureStep": "0010", "ConditionType": "PR00"}]
tool._do_get.return_value = _make_result(pricing_rows, entity="SalesOrderPricingElement")

result = tool.get_pricing("4500000001")
check("get_pricing returns list", isinstance(result, list))
check("get_pricing entity SalesOrderPricingElement",
      tool._do_get.call_args.args[0] == "SalesOrderPricingElement")


# ===========================================================================
# 9. create_order
# ===========================================================================

print("\n── 9. create_order ──")

tool = _make_tool()
created = {"SalesOrder": "4500000099", "SalesOrderType": "TA", "SoldToParty": "1000"}
tool._do_post.return_value = _make_result(created)

result = tool.create_order(
    order_type="TA",
    sold_to_party="1000",
    sales_organization="1000",
    distribution_channel="10",
    division="00",
)
check("create_order returns dict", isinstance(result, dict))
check("create_order SalesOrder key", result.get("SalesOrder") == "4500000099")
check("_do_post called", tool._do_post.call_count == 1)

payload = tool._do_post.call_args.kwargs.get("payload") or tool._do_post.call_args.args[1]
check("create_order SalesOrderType in payload", payload.get("SalesOrderType") == "TA")
check("create_order SoldToParty in payload", payload.get("SoldToParty") == "1000")
check("create_order SalesOrganization in payload", payload.get("SalesOrganization") == "1000")
check("create_order DistributionChannel in payload", payload.get("DistributionChannel") == "10")
check("create_order OrganizationDivision in payload", payload.get("OrganizationDivision") == "00")

# with requested_delivery_date
tool2 = _make_tool()
tool2._do_post.return_value = _make_result({"SalesOrder": "4500000100"})
tool2.create_order(
    order_type="TA", sold_to_party="1000",
    sales_organization="1000", distribution_channel="10", division="00",
    requested_delivery_date=date(2025, 12, 31),
)
p2 = tool2._do_post.call_args.kwargs.get("payload") or tool2._do_post.call_args.args[1]
check("create_order date isoformat in payload", p2.get("RequestedDeliveryDate") == "2025-12-31")

# with customer PO reference
tool3 = _make_tool()
tool3._do_post.return_value = _make_result({"SalesOrder": "4500000101"})
tool3.create_order(
    order_type="TA", sold_to_party="1000",
    sales_organization="1000", distribution_channel="10", division="00",
    purchase_order_by_customer="CUST-PO-001",
)
p3 = tool3._do_post.call_args.kwargs.get("payload") or tool3._do_post.call_args.args[1]
check("create_order PO by customer in payload", p3.get("PurchaseOrderByCustomer") == "CUST-PO-001")

# with deep-insert items
tool4 = _make_tool()
tool4._do_post.return_value = _make_result({"SalesOrder": "4500000102"})
items = [{"Product": "FG126", "RequestedQuantity": 5}]
tool4.create_order(
    order_type="TA", sold_to_party="1000",
    sales_organization="1000", distribution_channel="10", division="00",
    items=items,
)
p4 = tool4._do_post.call_args.kwargs.get("payload") or tool4._do_post.call_args.args[1]
check("create_order _Item nav prop in payload", "_Item" in p4)
check("create_order _Item contains items list", p4["_Item"] == items)

# with additional valid field
tool5 = _make_tool()
tool5._do_post.return_value = _make_result({"SalesOrder": "4500000103"})
tool5.create_order(
    order_type="TA", sold_to_party="1000",
    sales_organization="1000", distribution_channel="10", division="00",
    PricingDate="2025-01-01",
)
p5 = tool5._do_post.call_args.kwargs.get("payload") or tool5._do_post.call_args.args[1]
check("create_order additional field forwarded", "PricingDate" in p5)

# ===========================================================================
# 10. update_order
# ===========================================================================

print("\n── 10. update_order ──")

tool = _make_tool()
tool._do_patch.return_value = _make_result({"SalesOrder": "4500000001"})

result = tool.update_order("4500000001", PurchaseOrderByCustomer="PO-99")
check("update_order returns dict", isinstance(result, dict))
check("_do_patch called", tool._do_patch.call_count == 1)

kwargs = tool._do_patch.call_args.kwargs
check("update_order key forwarded", kwargs.get("key") == {"SalesOrder": "4500000001"})
check("update_order payload has field", kwargs.get("payload", {}).get("PurchaseOrderByCustomer") == "PO-99")

# update with multiple fields
tool2 = _make_tool()
tool2._do_patch.return_value = _make_result({"SalesOrder": "4500000001"})
tool2.update_order(
    "4500000001",
    PurchaseOrderByCustomer="PO-100",
    ShippingCondition="01",
)
p2 = tool2._do_patch.call_args.kwargs.get("payload", {})
check("update_order multiple fields", len(p2) == 2)

# no fields → SAPValidationError
tool3 = _make_tool()
check("update_order no fields raises SAPValidationError",
      raises(SAPValidationError, tool3.update_order, "4500000001"))

# ===========================================================================
# 11. block_order
# ===========================================================================

print("\n── 11. block_order ──")

tool = _make_tool()
tool._do_patch.return_value = _make_result({"SalesOrder": "4500000001", "DeliveryBlockReason": "01"})

result = tool.block_order("4500000001", block_reason="01", block_type="delivery")
check("block_order delivery returns dict", isinstance(result, dict))
p = tool._do_patch.call_args.kwargs.get("payload", {})
check("block_order delivery payload DeliveryBlockReason", "DeliveryBlockReason" in p)
check("block_order delivery reason value", p.get("DeliveryBlockReason") == "01")

# billing block
tool2 = _make_tool()
tool2._do_patch.return_value = _make_result({"SalesOrder": "4500000001"})
tool2.block_order("4500000001", block_reason="02", block_type="billing")
p2 = tool2._do_patch.call_args.kwargs.get("payload", {})
check("block_order billing payload HeaderBillingBlockReason", "HeaderBillingBlockReason" in p2)
check("block_order billing reason value", p2.get("HeaderBillingBlockReason") == "02")

# invalid block_type
tool3 = _make_tool()
check("block_order bad block_type raises SAPValidationError",
      raises(SAPValidationError, tool3.block_order, "4500000001", "01", "shipping"))

# ===========================================================================
# 12. reject_order
# ===========================================================================

print("\n── 12. reject_order ──")

tool = _make_tool()
# get_items will be called internally — mock it to return 2 items
tool._do_get.return_value = _make_result(
    [
        {"SalesOrder": "4500000001", "SalesOrderItem": "000010"},
        {"SalesOrder": "4500000001", "SalesOrderItem": "000020"},
    ],
    entity="SalesOrderItem",
)
tool._do_patch.return_value = _make_result({"SalesOrder": "4500000001", "SalesOrderItem": "000010"})

result = tool.reject_order("4500000001", rejection_reason="02")
check("reject_order returns list", isinstance(result, list))
check("reject_order len equals items", len(result) == 2)
check("_do_patch called twice (one per item)", tool._do_patch.call_count == 2)

# Check that SalesDocumentRjcnReason was set on each PATCH
for call in tool._do_patch.call_args_list:
    p = call.kwargs.get("payload", {})
    check(f"reject_order PATCH has SalesDocumentRjcnReason",
          p.get("SalesDocumentRjcnReason") == "02")

# ===========================================================================
# 13. delete_order
# ===========================================================================

print("\n── 13. delete_order ──")

tool = _make_tool()
tool._do_delete.return_value = _make_result(None, 204)

result = tool.delete_order("4500000001")
check("delete_order returns None", result is None)
check("_do_delete called", tool._do_delete.call_count == 1)
check("delete_order key forwarded",
      tool._do_delete.call_args.kwargs.get("key") == {"SalesOrder": "4500000001"})


# ===========================================================================
# 14. execute() dispatch — SalesOrderTool
# ===========================================================================

print("\n── 14. execute() dispatch ──")

tool = _make_tool()
tool._do_get.return_value = _make_result({"SalesOrder": "4500000001"})
result = tool.execute("get_order", sales_order="4500000001")
check("execute get_order dispatches", isinstance(result, dict))

tool2 = _make_tool()
tool2._do_get.return_value = _make_result([])
result2 = tool2.execute("list_orders", top=5)
check("execute list_orders dispatches", isinstance(result2, list))

tool3 = _make_tool()
tool3._do_get.return_value = _make_result([])
result3 = tool3.execute("search_orders", query="urgent")
check("execute search_orders dispatches", isinstance(result3, list))

tool4 = _make_tool()
tool4._do_post.return_value = _make_result({"SalesOrder": "4500000099"})
result4 = tool4.execute(
    "create_order",
    order_type="TA", sold_to_party="1000",
    sales_organization="1000", distribution_channel="10", division="00",
)
check("execute create_order dispatches", isinstance(result4, dict))

tool5 = _make_tool()
tool5._do_patch.return_value = _make_result({"SalesOrder": "1"})
result5 = tool5.execute("update_order", sales_order="4500000001", ShippingCondition="01")
check("execute update_order dispatches", isinstance(result5, dict))

tool6 = _make_tool()
tool6._do_delete.return_value = _make_result(None, 204)
result6 = tool6.execute("delete_order", sales_order="4500000001")
check("execute delete_order dispatches", result6 is None)

tool7 = _make_tool()
tool7._do_get.return_value = _make_result({"OverallSDProcessStatus": "C"})
result7 = tool7.execute("get_order_status", sales_order="4500000001")
check("execute get_order_status dispatches", isinstance(result7, dict))

tool8 = _make_tool()
tool8._do_patch.return_value = _make_result({"SalesOrder": "1"})
result8 = tool8.execute("block_order", sales_order="4500000001", block_reason="01")
check("execute block_order dispatches", isinstance(result8, dict))

tool9 = _make_tool()
tool9._do_get.return_value = _make_result([{"SalesOrder": "1", "SalesOrderItem": "000010"}])
tool9._do_patch.return_value = _make_result({})
result9 = tool9.execute("reject_order", sales_order="4500000001", rejection_reason="02")
check("execute reject_order dispatches", isinstance(result9, list))

toolA = _make_tool()
toolA._do_get.return_value = _make_result([], entity="SalesOrderItem")
resultA = toolA.execute("get_items", sales_order="4500000001")
check("execute get_items dispatches", isinstance(resultA, list))

toolB = _make_tool()
toolB._do_get.return_value = _make_result([], entity="SalesOrderPartner")
resultB = toolB.execute("get_partners", sales_order="4500000001")
check("execute get_partners dispatches", isinstance(resultB, list))

toolC = _make_tool()
toolC._do_get.return_value = _make_result([], entity="SalesOrderPricingElement")
resultC = toolC.execute("get_pricing", sales_order="4500000001")
check("execute get_pricing dispatches", isinstance(resultC, list))

# unknown operation raises SAPValidationError (not ValueError, not AttributeError)
toolD = _make_tool()
check("execute unknown op raises SAPValidationError",
      raises(SAPValidationError, toolD.execute, "__no_such_op__"))

# ===========================================================================
# 15. Payload validation — unknown fields rejected
# ===========================================================================

print("\n── 15. Payload validation ──")

tool = _make_tool()
# update_order with a completely invented field
check("update_order unknown field raises SAPValidationError",
      raises(SAPValidationError, tool.update_order, "4500000001", __FakeField__="x"))

# create_order with unknown extra field
tool2 = _make_tool()
check("create_order unknown field raises SAPValidationError",
      raises(
          SAPValidationError,
          tool2.create_order,
          "TA", "1000", "1000", "10", "00",
          __NotAField__="bad",
      ))

# SAPValidationError carries field_errors
try:
    tool._registry  # ensure registry is real
    from sap_tools.sales_tools import _validate_payload_fields
    _validate_payload_fields({"__Bad__": "x", "__Also__": "y"}, "SalesOrder", sales_reg)
    check("_validate_payload_fields raises on bad fields", False)
except SAPValidationError as e:
    check("_validate_payload_fields raises SAPValidationError", True)
    check("field_errors populated", "__Bad__" in e.field_errors)
    check("both bad fields in field_errors", "__Also__" in e.field_errors)
    check("field_errors len 2", len(e.field_errors) == 2)

# valid fields pass silently
try:
    _validate_payload_fields(
        {"SalesOrderType": "TA", "SoldToParty": "1000"},
        "SalesOrder", sales_reg,
    )
    check("_validate_payload_fields valid fields pass", True)
except SAPValidationError:
    check("_validate_payload_fields valid fields pass", False)

# ===========================================================================
# 16. Registry integration
# ===========================================================================

print("\n── 16. Registry integration ──")

# The registry is the real sales registry
tool = _make_tool()
check("tool._registry is sales_reg", tool._registry is sales_reg)

# SalesOrder entity exists in registry
check("SalesOrder entity in registry", sales_reg.entity_exists("SalesOrder"))
check("SalesOrderItem entity in registry", sales_reg.entity_exists("SalesOrderItem"))
check("SalesOrderPartner entity in registry", sales_reg.entity_exists("SalesOrderPartner"))
check("SalesOrderPricingElement entity in registry", sales_reg.entity_exists("SalesOrderPricingElement"))
check("SalesOrderItemPricingElement entity in registry", sales_reg.entity_exists("SalesOrderItemPricingElement"))

# SalesOrder properties validated by QueryBuilder
entry = sales_reg.get_entity("SalesOrder")
check("SoldToParty in SalesOrder props", entry.get_property("SoldToParty") is not None)
check("SalesOrganization in SalesOrder props", entry.get_property("SalesOrganization") is not None)
check("OverallSDProcessStatus in SalesOrder props", entry.get_property("OverallSDProcessStatus") is not None)
check("_Item nav in SalesOrder", any(n.name == "_Item" for n in entry.navigation))
check("_Partner nav in SalesOrder", any(n.name == "_Partner" for n in entry.navigation))
check("_PricingElement nav in SalesOrder", any(n.name == "_PricingElement" for n in entry.navigation))

item_entry = sales_reg.get_entity("SalesOrderItem")
check("SalesDocumentRjcnReason in SalesOrderItem props",
      item_entry.get_property("SalesDocumentRjcnReason") is not None)
check("RequestedQuantity in SalesOrderItem props",
      item_entry.get_property("RequestedQuantity") is not None)


# ===========================================================================
# 17. QueryBuilder integration
# ===========================================================================

print("\n── 17. QueryBuilder integration ──")

# list_orders builds proper OData query
tool = _make_tool()
tool._do_get.return_value = _make_result([])
tool.list_orders(sold_to_party="1000", sales_organization="1010", top=10, skip=5)
q = tool._do_get.call_args.kwargs.get("query")
check("list_orders query is Query object",
      type(q).__name__ == "Query")
dec = urllib.parse.unquote(q.raw_query_string)
check("list_orders $filter present", "$filter" in dec)
check("list_orders $top=10 in raw", "$top=10" in dec)
check("list_orders $skip=5 in raw", "$skip=5" in dec)

# get_items builds $filter=SalesOrder eq '...'
tool2 = _make_tool()
tool2._do_get.return_value = _make_result([])
tool2.get_items("4500000001")
q2 = tool2._do_get.call_args.kwargs.get("query")
dec2 = urllib.parse.unquote(q2.raw_query_string)
check("get_items $filter eq SalesOrder", "SalesOrder eq" in dec2)

# get_order_status selects specific fields
tool3 = _make_tool()
tool3._do_get.return_value = _make_result({})
tool3.get_order_status("4500000001")
q3 = tool3._do_get.call_args.kwargs.get("query")
check("get_order_status query has $select", len(q3.select) > 0)
check("get_order_status $select contains OverallSDProcessStatus",
      "OverallSDProcessStatus" in q3.select)

# ===========================================================================
# 18. SalesOrderItemTool
# ===========================================================================

print("\n── 18. SalesOrderItemTool ──")

itool = _make_item_tool()

# get_item
itool._do_get.return_value = _make_result(
    {"SalesOrder": "4500000001", "SalesOrderItem": "000010", "Product": "FG126"},
    entity="SalesOrderItem",
)
result = itool.get_item("4500000001", "000010")
check("get_item returns dict", isinstance(result, dict))
check("get_item Product present", result.get("Product") == "FG126")
check("get_item key forwarded",
      itool._do_get.call_args.kwargs.get("key") == {
          "SalesOrder": "4500000001", "SalesOrderItem": "000010"
      })

# list_items
itool2 = _make_item_tool()
itool2._do_get.return_value = _make_result(
    [{"SalesOrder": "4500000001", "SalesOrderItem": "000010"}],
    entity="SalesOrderItem",
)
result2 = itool2.list_items("4500000001")
check("list_items returns list", isinstance(result2, list))
q = itool2._do_get.call_args.kwargs.get("query")
check("list_items filter SalesOrder eq",
      "SalesOrder" in urllib.parse.unquote(q.raw_query_string))

# list_items with product
itool3 = _make_item_tool()
itool3._do_get.return_value = _make_result([])
itool3.list_items("4500000001", product="FG126")
q3 = itool3._do_get.call_args.kwargs.get("query")
dec3 = urllib.parse.unquote(q3.raw_query_string)
check("list_items product filter", "Product" in dec3)

# add_item
itool4 = _make_item_tool()
itool4._do_post.return_value = _make_result(
    {"SalesOrder": "4500000001", "SalesOrderItem": "000030"},
    entity="SalesOrderItem",
)
result4 = itool4.add_item("4500000001", "FG128", 10.0, "EA")
check("add_item returns dict", isinstance(result4, dict))
p4 = itool4._do_post.call_args.kwargs.get("payload") or itool4._do_post.call_args.args[1]
check("add_item Product in payload", p4.get("Product") == "FG128")
check("add_item RequestedQuantity in payload", p4.get("RequestedQuantity") == 10.0)
check("add_item RequestedQuantitySAPUnit in payload", p4.get("RequestedQuantitySAPUnit") == "EA")
check("add_item SalesOrder in payload", p4.get("SalesOrder") == "4500000001")

# add_item with unknown field raises
itool5 = _make_item_tool()
check("add_item unknown field raises SAPValidationError",
      raises(SAPValidationError, itool5.add_item, "4500000001", "FG128", 1.0, "EA",
             __BadField__="x"))

# update_item
itool6 = _make_item_tool()
itool6._do_patch.return_value = _make_result({}, entity="SalesOrderItem")
itool6.update_item("4500000001", "000010", RequestedQuantity=20.0)
k6 = itool6._do_patch.call_args.kwargs.get("key")
check("update_item key composite", k6 == {"SalesOrder": "4500000001", "SalesOrderItem": "000010"})
p6 = itool6._do_patch.call_args.kwargs.get("payload", {})
check("update_item payload has field", p6.get("RequestedQuantity") == 20.0)

# update_item no fields → raises
itool7 = _make_item_tool()
check("update_item no fields raises", raises(SAPValidationError, itool7.update_item, "4500000001", "000010"))

# reject_item
itool8 = _make_item_tool()
itool8._do_patch.return_value = _make_result({}, entity="SalesOrderItem")
itool8.reject_item("4500000001", "000010", "02")
p8 = itool8._do_patch.call_args.kwargs.get("payload", {})
check("reject_item SalesDocumentRjcnReason in payload", p8.get("SalesDocumentRjcnReason") == "02")

# delete_item
itool9 = _make_item_tool()
itool9._do_delete.return_value = _make_result(None, 204, entity="SalesOrderItem")
res9 = itool9.delete_item("4500000001", "000010")
check("delete_item returns None", res9 is None)
k9 = itool9._do_delete.call_args.kwargs.get("key")
check("delete_item key composite",
      k9 == {"SalesOrder": "4500000001", "SalesOrderItem": "000010"})

# ===========================================================================
# 19. SalesOrderItemTool.execute() dispatch
# ===========================================================================

print("\n── 19. SalesOrderItemTool.execute() ──")

itool = _make_item_tool()
itool._do_get.return_value = _make_result({"SalesOrder": "1", "SalesOrderItem": "000010"}, entity="SalesOrderItem")
r = itool.execute("get_item", sales_order="4500000001", sales_order_item="000010")
check("item execute get_item", isinstance(r, dict))

itool2 = _make_item_tool()
itool2._do_get.return_value = _make_result([], entity="SalesOrderItem")
r2 = itool2.execute("list_items", sales_order="4500000001")
check("item execute list_items", isinstance(r2, list))

itool3 = _make_item_tool()
itool3._do_post.return_value = _make_result({}, entity="SalesOrderItem")
r3 = itool3.execute("add_item", sales_order="4500000001", product="FG126", requested_quantity=1.0, quantity_unit="EA")
check("item execute add_item", isinstance(r3, dict))

itool4 = _make_item_tool()
itool4._do_patch.return_value = _make_result({}, entity="SalesOrderItem")
r4 = itool4.execute("update_item", sales_order="4500000001", sales_order_item="000010", RequestedQuantity=5.0)
check("item execute update_item", isinstance(r4, dict))

itool5 = _make_item_tool()
itool5._do_patch.return_value = _make_result({}, entity="SalesOrderItem")
r5 = itool5.execute("reject_item", sales_order="4500000001", sales_order_item="000010", rejection_reason="02")
check("item execute reject_item", isinstance(r5, dict))

itool6 = _make_item_tool()
itool6._do_delete.return_value = _make_result(None, 204, entity="SalesOrderItem")
r6 = itool6.execute("delete_item", sales_order="4500000001", sales_order_item="000010")
check("item execute delete_item returns None", r6 is None)

itool7 = _make_item_tool()
check("item execute unknown op raises SAPValidationError",
      raises(SAPValidationError, itool7.execute, "__fake__"))

# ===========================================================================
# 20. __repr__ and misc
# ===========================================================================

print("\n── 20. __repr__ ──")

tool = _make_tool()
check("SalesOrderTool __repr__ contains class",  "SalesOrderTool" in repr(tool))
check("SalesOrderTool __repr__ contains service", "sap.example.com" in repr(tool))

itool = _make_item_tool()
check("SalesOrderItemTool __repr__ contains class", "SalesOrderItemTool" in repr(itool))

# SAP__Messages stripped helper
from sap_tools.sales_tools import _strip_sap_messages
d = {"SalesOrder": "1", "SAP__Messages": [{"msg": "x"}], "SoldToParty": "1000"}
stripped = _strip_sap_messages(d)
check("_strip_sap_messages removes key", "SAP__Messages" not in stripped)
check("_strip_sap_messages keeps other keys", stripped.get("SalesOrder") == "1")
check("_strip_sap_messages len correct", len(stripped) == 2)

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
