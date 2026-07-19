"""
_verify_purchase_tool.py
========================
Smoke test for sap_tools/purchase_tools.py — >= 180 assertions.
All SAP network calls are mocked. No real HTTP traffic.
"""
from __future__ import annotations

import sys
import urllib.parse
from datetime import date
from typing import Any
from unittest.mock import MagicMock

print("\n── Importing ──")
from sap_tools.purchase_tools import PurchaseOrderTool, PurchaseOrderItemTool
from sap_tools.sales_tools import ToolMetadata
from sap_tools.base import SAPToolConfig, SAPResponseResult
from sap_tools.registry import Registry
from sap_tools.exceptions import SAPValidationError, SAPToolError
from sap_tools.purchase_tools import _PO_STATUS_FIELDS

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
# Fixtures
# ---------------------------------------------------------------------------

purchase_reg = Registry.from_service("purchase")

DUMMY_CFG = SAPToolConfig(
    service_url="https://sap.example.com/sap/opu/odata4/sap/api_purchaseorder_2/0001",
    username="USER", password="PASS", sap_client="100",
    verify_ssl=False, timeout_seconds=30,
)

def _make_result(data: Any = None, status: int = 200, entity: str = "PurchaseOrder") -> SAPResponseResult:
    return SAPResponseResult(
        success=True, status_code=status,
        headers={"x-request-id": "test-po-001"},
        data=data, request_id="test-po-001",
        elapsed_ms=5.0, entity=entity,
    )

def _make_tool() -> PurchaseOrderTool:
    tool = object.__new__(PurchaseOrderTool)
    tool._config = DUMMY_CFG
    tool._registry = purchase_reg
    tool._csrf_token = None
    tool._client = MagicMock()
    tool._do_get    = MagicMock(return_value=_make_result({}))
    tool._do_post   = MagicMock(return_value=_make_result({}))
    tool._do_patch  = MagicMock(return_value=_make_result({}))
    tool._do_delete = MagicMock(return_value=_make_result(None, 204))
    return tool

def _make_item_tool() -> PurchaseOrderItemTool:
    tool = object.__new__(PurchaseOrderItemTool)
    tool._config = DUMMY_CFG
    tool._registry = purchase_reg
    tool._csrf_token = None
    tool._client = MagicMock()
    tool._do_get    = MagicMock(return_value=_make_result({}, entity="PurchaseOrderItem"))
    tool._do_post   = MagicMock(return_value=_make_result({}, entity="PurchaseOrderItem"))
    tool._do_patch  = MagicMock(return_value=_make_result({}, entity="PurchaseOrderItem"))
    tool._do_delete = MagicMock(return_value=_make_result(None, 204, entity="PurchaseOrderItem"))
    return tool

check("imports clean", True)

# ===========================================================================
# 1. ToolMetadata
# ===========================================================================
print("\n── 1. ToolMetadata ──")
tool = _make_tool()
md = tool.metadata
check("metadata is ToolMetadata",                isinstance(md, ToolMetadata))
check("metadata.name",                           md.name == "purchase_order_tool")
check("metadata.entity",                         md.entity == "PurchaseOrder")
check("metadata.description non-empty",          bool(md.description))
check("metadata.supported_operations is tuple",  isinstance(md.supported_operations, tuple))
check("get_order in supported_operations",        "get_order" in md.supported_operations)
check("list_orders in supported_operations",      "list_orders" in md.supported_operations)
check("create_order in supported_operations",     "create_order" in md.supported_operations)
check("update_order in supported_operations",     "update_order" in md.supported_operations)
check("delete_order in supported_operations",     "delete_order" in md.supported_operations)
check("get_items in supported_operations",        "get_items" in md.supported_operations)
check("get_supplier in supported_operations",     "get_supplier" in md.supported_operations)
check("get_schedule_lines in supported_ops",      "get_schedule_lines" in md.supported_operations)
check("get_order_status in supported_ops",        "get_order_status" in md.supported_operations)
check("metadata.tags is tuple",                   isinstance(md.tags, tuple))
check("'purchase' in tags",                       "purchase" in md.tags)
check("'MM' in tags",                             "MM" in md.tags)
check("metadata.examples non-empty",              len(md.examples) > 0)
check("capabilities get",                         md.capabilities.get("get") is True)
check("capabilities post",                        md.capabilities.get("post") is True)
check("capabilities patch",                       md.capabilities.get("patch") is True)
check("capabilities delete",                      md.capabilities.get("delete") is True)
check("ToolMetadata is frozen",                   raises(Exception, setattr, md, "name", "x"))

itool = _make_item_tool()
imd = itool.metadata
check("item metadata name",                       imd.name == "purchase_order_item_tool")
check("item metadata entity",                     imd.entity == "PurchaseOrderItem")
check("get_item in item ops",                     "get_item" in imd.supported_operations)
check("add_item in item ops",                     "add_item" in imd.supported_operations)
check("'MM' in item tags",                        "MM" in imd.tags)

# ===========================================================================
# 2. get_order
# ===========================================================================
print("\n── 2. get_order ──")
tool = _make_tool()
po_data = {"PurchaseOrder": "4500000001", "Supplier": "1000", "SAP__Messages": []}
tool._do_get.return_value = _make_result(po_data)

result = tool.get_order("4500000001")
check("get_order returns dict",                   isinstance(result, dict))
check("get_order PurchaseOrder key",              result.get("PurchaseOrder") == "4500000001")
check("get_order SAP__Messages stripped",         "SAP__Messages" not in result)
check("_do_get called once",                      tool._do_get.call_count == 1)

ckw = tool._do_get.call_args
check("get_order key forwarded",                  ckw.kwargs.get("key") == {"PurchaseOrder": "4500000001"})
check("get_order no expand → query None",         ckw.kwargs.get("query") is None)

# with include_items
t2 = _make_tool(); t2._do_get.return_value = _make_result({"PurchaseOrder": "1"})
t2.get_order("4500000001", include_items=True)
q2 = t2._do_get.call_args.kwargs.get("query")
check("include_items query not None",             q2 is not None)
check("include_items _PurchaseOrderItem expanded","_PurchaseOrderItem" in (q2.expand if q2 else []))

# with include_notes
t3 = _make_tool(); t3._do_get.return_value = _make_result({"PurchaseOrder": "1"})
t3.get_order("4500000001", include_notes=True)
q3 = t3._do_get.call_args.kwargs.get("query")
check("include_notes _PurchaseOrderNote expanded","_PurchaseOrderNote" in (q3.expand if q3 else []))

# with include_partners
t4 = _make_tool(); t4._do_get.return_value = _make_result({"PurchaseOrder": "1"})
t4.get_order("4500000001", include_partners=True)
q4 = t4._do_get.call_args.kwargs.get("query")
check("include_partners expanded",                "_PurchaseOrderPartner" in (q4.expand if q4 else []))

# all three expands
t5 = _make_tool(); t5._do_get.return_value = _make_result({"PurchaseOrder": "1"})
t5.get_order("4500000001", include_items=True, include_notes=True, include_partners=True)
q5 = t5._do_get.call_args.kwargs.get("query")
check("all three expands len 3",                  q5 is not None and len(q5.expand) == 3)

# ===========================================================================
# 3. list_orders
# ===========================================================================
print("\n── 3. list_orders ──")
tool = _make_tool()
rows = [
    {"PurchaseOrder": "4500000001", "Supplier": "1000", "SAP__Messages": []},
    {"PurchaseOrder": "4500000002", "Supplier": "1000"},
]
tool._do_get.return_value = _make_result(rows)
result = tool.list_orders()
check("list_orders returns list",                 isinstance(result, list))
check("list_orders len 2",                        len(result) == 2)
check("list_orders SAP__Messages stripped",       "SAP__Messages" not in result[0])
q = tool._do_get.call_args.kwargs.get("query")
check("list_orders query forwarded",              q is not None)
check("list_orders top=20 default",               q.top == 20)
check("list_orders skip=0 default",               q.skip == 0)
check("list_orders no filters by default",        len(q.filters) == 0)

# with supplier filter
t2 = _make_tool(); t2._do_get.return_value = _make_result([])
t2.list_orders(supplier="1000")
dec = urllib.parse.unquote(t2._do_get.call_args.kwargs.get("query").raw_query_string)
check("list_orders supplier in filter",           "Supplier" in dec)
check("list_orders supplier value",               "'1000'" in dec)

# with date range
t3 = _make_tool(); t3._do_get.return_value = _make_result([])
t3.list_orders(order_date_from=date(2025,1,1), order_date_to=date(2025,12,31))
dec3 = urllib.parse.unquote(t3._do_get.call_args.kwargs.get("query").raw_query_string)
check("list_orders date_from",                    "2025-01-01" in dec3)
check("list_orders date_to",                      "2025-12-31" in dec3)

# all filters
t4 = _make_tool(); t4._do_get.return_value = _make_result([])
t4.list_orders(supplier="1000", company_code="1000", purchasing_org="1000",
               purchasing_group="001", processing_status="02", top=50, skip=10)
q4 = t4._do_get.call_args.kwargs.get("query")
check("list_orders 5 filters",                    len(q4.filters) == 5)
check("list_orders top=50",                       q4.top == 50)
check("list_orders skip=10",                      q4.skip == 10)

# ===========================================================================
# 4. search_orders
# ===========================================================================
print("\n── 4. search_orders ──")
tool = _make_tool(); tool._do_get.return_value = _make_result([{"PurchaseOrder": "1"}])
result = tool.search_orders("steel")
check("search_orders returns list",               isinstance(result, list))
q = tool._do_get.call_args.kwargs.get("query")
check("search_orders $search set",                q.search == "steel")
check("search_orders top=20",                     q.top == 20)

t2 = _make_tool(); t2._do_get.return_value = _make_result([])
t2.search_orders("urgent OR critical", fields=["PurchaseOrder","Supplier"], top=5)
q2 = t2._do_get.call_args.kwargs.get("query")
check("search_orders expression stored",          q2.search == "urgent OR critical")
check("search_orders select applied",             len(q2.select) > 0)
check("search_orders top=5",                      q2.top == 5)

# ===========================================================================
# 5. get_order_status
# ===========================================================================
print("\n── 5. get_order_status ──")
tool = _make_tool()
status_data = {"PurchaseOrder": "4500000001", "PurchasingProcessingStatus": "02",
               "ReleaseIsNotCompleted": False, "PurchasingCompletenessStatus": True,
               "PurgReleaseSequenceStatus": "", "SAP__Messages": []}
tool._do_get.return_value = _make_result(status_data)
result = tool.get_order_status("4500000001")
check("get_order_status returns dict",            isinstance(result, dict))
check("PurchasingProcessingStatus present",       "PurchasingProcessingStatus" in result)
check("ReleaseIsNotCompleted present",            "ReleaseIsNotCompleted" in result)
check("SAP__Messages absent",                     "SAP__Messages" not in result)
q = tool._do_get.call_args.kwargs.get("query")
check("get_order_status $select set",             len(q.select) > 0)
check("key forwarded",                            tool._do_get.call_args.kwargs.get("key") == {"PurchaseOrder": "4500000001"})

# ===========================================================================
# 6. get_items
# ===========================================================================
print("\n── 6. get_items ──")
tool = _make_tool()
item_rows = [{"PurchaseOrder":"4500000001","PurchaseOrderItem":"00010","Material":"RAW001"}]
tool._do_get.return_value = _make_result(item_rows, entity="PurchaseOrderItem")
result = tool.get_items("4500000001")
check("get_items returns list",                   isinstance(result, list))
check("get_items entity PurchaseOrderItem",       tool._do_get.call_args.args[0] == "PurchaseOrderItem")
dec = urllib.parse.unquote(tool._do_get.call_args.kwargs.get("query").raw_query_string)
check("get_items filter PurchaseOrder eq",        "PurchaseOrder eq" in dec)

t2 = _make_tool(); t2._do_get.return_value = _make_result([])
t2.get_items("4500000001", fields=["PurchaseOrder","PurchaseOrderItem"])
check("get_items select applied",                 len(t2._do_get.call_args.kwargs.get("query").select) == 2)

# ===========================================================================
# 7. get_supplier
# ===========================================================================
print("\n── 7. get_supplier ──")
tool = _make_tool()
po_with_supplier = {
    "PurchaseOrder": "4500000001",
    "_SupplierAddress": {"SupplierAddressID": "1000", "CityName": "Berlin"},
    "SAP__Messages": []
}
tool._do_get.return_value = _make_result(po_with_supplier)
result = tool.get_supplier("4500000001")
check("get_supplier returns dict",                isinstance(result, dict))
check("get_supplier SupplierAddressID present",   result.get("SupplierAddressID") == "1000")

q = tool._do_get.call_args.kwargs.get("query")
check("get_supplier _SupplierAddress expanded",   "_SupplierAddress" in (q.expand if q else []))

# absent supplier address
tool2 = _make_tool()
tool2._do_get.return_value = _make_result({"PurchaseOrder": "1"})
result2 = tool2.get_supplier("4500000001")
check("get_supplier missing returns {}",          result2 == {})

# ===========================================================================
# 8. get_schedule_lines
# ===========================================================================
print("\n── 8. get_schedule_lines ──")
tool = _make_tool()
sched = [{"PurchaseOrder":"4500000001","PurchaseOrderItem":"00010","ScheduleLine":"0001"}]
tool._do_get.return_value = _make_result(sched, entity="PurchaseOrderScheduleLine")
result = tool.get_schedule_lines("4500000001", "00010")
check("get_schedule_lines returns list",          isinstance(result, list))
check("entity PurchaseOrderScheduleLine",         tool._do_get.call_args.args[0] == "PurchaseOrderScheduleLine")
dec = urllib.parse.unquote(tool._do_get.call_args.kwargs.get("query").raw_query_string)
check("schedule filter PurchaseOrder",            "PurchaseOrder" in dec)
check("schedule filter PurchaseOrderItem",        "PurchaseOrderItem" in dec)

# ===========================================================================
# 9. create_order
# ===========================================================================
print("\n── 9. create_order ──")
tool = _make_tool()
tool._do_post.return_value = _make_result({"PurchaseOrder": "4500000099"})
result = tool.create_order(
    order_type="NB", supplier="1000", company_code="1000",
    purchasing_org="1000", purchasing_group="001", document_currency="EUR",
)
check("create_order returns dict",                isinstance(result, dict))
check("create_order PurchaseOrder key",           result.get("PurchaseOrder") == "4500000099")
check("_do_post called",                          tool._do_post.call_count == 1)

p = tool._do_post.call_args.kwargs.get("payload") or tool._do_post.call_args.args[1]
check("PurchaseOrderType in payload",             p.get("PurchaseOrderType") == "NB")
check("Supplier in payload",                      p.get("Supplier") == "1000")
check("CompanyCode in payload",                   p.get("CompanyCode") == "1000")
check("PurchasingOrganization in payload",        p.get("PurchasingOrganization") == "1000")
check("PurchasingGroup in payload",               p.get("PurchasingGroup") == "001")
check("DocumentCurrency in payload",              p.get("DocumentCurrency") == "EUR")

# with payment_terms
t2 = _make_tool(); t2._do_post.return_value = _make_result({"PurchaseOrder": "4500000100"})
t2.create_order("NB","1000","1000","1000","001","EUR", payment_terms="0001")
p2 = t2._do_post.call_args.kwargs.get("payload") or t2._do_post.call_args.args[1]
check("PaymentTerms in payload",                  p2.get("PaymentTerms") == "0001")

# with deep-insert items
t3 = _make_tool(); t3._do_post.return_value = _make_result({"PurchaseOrder": "4500000101"})
items = [{"Material": "RAW001", "OrderQuantity": 10}]
t3.create_order("NB","1000","1000","1000","001","EUR", items=items)
p3 = t3._do_post.call_args.kwargs.get("payload") or t3._do_post.call_args.args[1]
check("_PurchaseOrderItem nav in payload",        "_PurchaseOrderItem" in p3)
check("items list forwarded",                     p3["_PurchaseOrderItem"] == items)

# unknown field → rejected before wire
t4 = _make_tool()
check("create_order unknown field raises",        raises(SAPValidationError, t4.create_order,
      "NB","1000","1000","1000","001","EUR", __FakeField__="x"))

# ===========================================================================
# 10. update_order
# ===========================================================================
print("\n── 10. update_order ──")
tool = _make_tool()
tool._do_patch.return_value = _make_result({"PurchaseOrder":"4500000001"})
result = tool.update_order("4500000001", PaymentTerms="0002")
check("update_order returns dict",                isinstance(result, dict))
kw = tool._do_patch.call_args.kwargs
check("update_order key forwarded",               kw.get("key") == {"PurchaseOrder": "4500000001"})
check("update_order payload",                     kw.get("payload",{}).get("PaymentTerms") == "0002")

t2 = _make_tool(); t2._do_patch.return_value = _make_result({})
t2.update_order("4500000001", PaymentTerms="0002", IncotermsClassification="EXW")
check("update_order multiple fields",             len(t2._do_patch.call_args.kwargs.get("payload",{})) == 2)

check("update_order no fields raises",            raises(SAPValidationError, tool.update_order, "4500000001"))
check("update_order unknown field raises",        raises(SAPValidationError, tool.update_order, "4500000001", __Bad__="x"))

# ===========================================================================
# 11. delete_order
# ===========================================================================
print("\n── 11. delete_order ──")
tool = _make_tool()
tool._do_delete.return_value = _make_result(None, 204)
result = tool.delete_order("4500000001")
check("delete_order returns None",                result is None)
check("_do_delete called",                        tool._do_delete.call_count == 1)
check("delete_order key",                         tool._do_delete.call_args.kwargs.get("key") == {"PurchaseOrder":"4500000001"})

# ===========================================================================
# 12. execute() dispatch — PurchaseOrderTool
# ===========================================================================
print("\n── 12. execute() dispatch ──")
t = _make_tool(); t._do_get.return_value = _make_result({"PurchaseOrder":"1"})
check("execute get_order",                        isinstance(t.execute("get_order", purchase_order="4500000001"), dict))

t = _make_tool(); t._do_get.return_value = _make_result([])
check("execute list_orders",                      isinstance(t.execute("list_orders"), list))

t = _make_tool(); t._do_get.return_value = _make_result([])
check("execute search_orders",                    isinstance(t.execute("search_orders", query="steel"), list))

t = _make_tool(); t._do_post.return_value = _make_result({"PurchaseOrder":"1"})
check("execute create_order",                     isinstance(t.execute("create_order",
      order_type="NB", supplier="1000", company_code="1000",
      purchasing_org="1000", purchasing_group="001", document_currency="EUR"), dict))

t = _make_tool(); t._do_patch.return_value = _make_result({})
check("execute update_order",                     isinstance(t.execute("update_order",
      purchase_order="4500000001", PaymentTerms="0001"), dict))

t = _make_tool(); t._do_delete.return_value = _make_result(None, 204)
check("execute delete_order returns None",        t.execute("delete_order", purchase_order="4500000001") is None)

t = _make_tool()
t._do_get.return_value = _make_result({"PurchasingProcessingStatus":"02","ReleaseIsNotCompleted":False})
check("execute get_order_status",                 isinstance(t.execute("get_order_status", purchase_order="4500000001"), dict))

t = _make_tool(); t._do_get.return_value = _make_result([], entity="PurchaseOrderItem")
check("execute get_items",                        isinstance(t.execute("get_items", purchase_order="4500000001"), list))

t = _make_tool(); t._do_get.return_value = _make_result({"PurchaseOrder":"1"})
check("execute get_supplier",                     isinstance(t.execute("get_supplier", purchase_order="4500000001"), dict))

t = _make_tool(); t._do_get.return_value = _make_result([], entity="PurchaseOrderScheduleLine")
check("execute get_schedule_lines",               isinstance(t.execute("get_schedule_lines",
      purchase_order="4500000001", purchase_order_item="00010"), list))

t = _make_tool()
check("execute unknown raises SAPValidationError",raises(SAPValidationError, t.execute, "__fake__"))

# ===========================================================================
# 13. PurchaseOrderItemTool — get_item
# ===========================================================================
print("\n── 13. PurchaseOrderItemTool ──")
itool = _make_item_tool()
itool._do_get.return_value = _make_result(
    {"PurchaseOrder":"4500000001","PurchaseOrderItem":"00010","Material":"RAW001"},
    entity="PurchaseOrderItem"
)
r = itool.get_item("4500000001","00010")
check("get_item returns dict",                    isinstance(r, dict))
check("get_item Material present",                r.get("Material") == "RAW001")
check("get_item key forwarded",                   itool._do_get.call_args.kwargs.get("key") == {
      "PurchaseOrder":"4500000001","PurchaseOrderItem":"00010"})

# list_items
it2 = _make_item_tool(); it2._do_get.return_value = _make_result([{"PurchaseOrder":"1","PurchaseOrderItem":"00010"}])
r2 = it2.list_items("4500000001")
check("list_items returns list",                  isinstance(r2, list))
q2 = it2._do_get.call_args.kwargs.get("query")
check("list_items filter PurchaseOrder",          "PurchaseOrder" in urllib.parse.unquote(q2.raw_query_string))

it3 = _make_item_tool(); it3._do_get.return_value = _make_result([])
it3.list_items("4500000001", material="RAW001", plant="1000")
dec3 = urllib.parse.unquote(it3._do_get.call_args.kwargs.get("query").raw_query_string)
check("list_items material filter",               "Material" in dec3)
check("list_items plant filter",                  "Plant" in dec3)

# add_item
it4 = _make_item_tool(); it4._do_post.return_value = _make_result({"PurchaseOrder":"1","PurchaseOrderItem":"00020"})
r4 = it4.add_item("4500000001","RAW001","1000",100.0,"KG",5.50,"EUR")
check("add_item returns dict",                    isinstance(r4, dict))
p4 = it4._do_post.call_args.kwargs.get("payload") or it4._do_post.call_args.args[1]
check("add_item Material in payload",             p4.get("Material") == "RAW001")
check("add_item Plant in payload",                p4.get("Plant") == "1000")
check("add_item OrderQuantity in payload",        p4.get("OrderQuantity") == 100.0)
check("add_item PurchaseOrderQuantityUnit",       p4.get("PurchaseOrderQuantityUnit") == "KG")
check("add_item NetPriceAmount",                  p4.get("NetPriceAmount") == 5.50)
check("add_item DocumentCurrency",                p4.get("DocumentCurrency") == "EUR")

# add_item unknown field raises
it5 = _make_item_tool()
check("add_item unknown field raises",            raises(SAPValidationError, it5.add_item,
      "4500000001","RAW001","1000",1.0,"KG",1.0,"EUR",__Bad__="x"))

# update_item
it6 = _make_item_tool(); it6._do_patch.return_value = _make_result({})
it6.update_item("4500000001","00010", OrderQuantity=200.0)
k6 = it6._do_patch.call_args.kwargs.get("key")
check("update_item key composite",                k6 == {"PurchaseOrder":"4500000001","PurchaseOrderItem":"00010"})
check("update_item payload",                      it6._do_patch.call_args.kwargs.get("payload",{}).get("OrderQuantity") == 200.0)

check("update_item no fields raises",             raises(SAPValidationError, _make_item_tool().update_item,"4500000001","00010"))
check("update_item unknown field raises",         raises(SAPValidationError, _make_item_tool().update_item,
      "4500000001","00010",__Bad__="x"))

# delete_item
it7 = _make_item_tool(); it7._do_delete.return_value = _make_result(None, 204)
r7 = it7.delete_item("4500000001","00010")
check("delete_item returns None",                 r7 is None)
check("delete_item key composite",                it7._do_delete.call_args.kwargs.get("key") == {
      "PurchaseOrder":"4500000001","PurchaseOrderItem":"00010"})

# item execute() dispatch
it8 = _make_item_tool(); it8._do_get.return_value = _make_result({},entity="PurchaseOrderItem")
check("item execute get_item",                    isinstance(it8.execute("get_item",purchase_order="1",purchase_order_item="00010"),dict))
it9 = _make_item_tool(); it9._do_get.return_value = _make_result([])
check("item execute list_items",                  isinstance(it9.execute("list_items",purchase_order="1"),list))
it10 = _make_item_tool(); it10._do_post.return_value = _make_result({})
check("item execute add_item",                    isinstance(it10.execute("add_item",purchase_order="1",
      material="RAW001",plant="1000",order_quantity=1.0,order_quantity_unit="KG",
      net_price_amount=1.0,document_currency="EUR"),dict))
it11 = _make_item_tool(); it11._do_patch.return_value = _make_result({})
check("item execute update_item",                 isinstance(it11.execute("update_item",
      purchase_order="1",purchase_order_item="00010",OrderQuantity=5.0),dict))
it12 = _make_item_tool(); it12._do_delete.return_value = _make_result(None,204)
check("item execute delete_item returns None",    it12.execute("delete_item",purchase_order="1",purchase_order_item="00010") is None)
check("item execute unknown raises",              raises(SAPValidationError, _make_item_tool().execute,"__x__"))

# ===========================================================================
# 14. Registry integration
# ===========================================================================
print("\n── 14. Registry integration ──")
check("tool._registry is purchase_reg",           _make_tool()._registry is purchase_reg)
check("PurchaseOrder in registry",                purchase_reg.entity_exists("PurchaseOrder"))
check("PurchaseOrderItem in registry",            purchase_reg.entity_exists("PurchaseOrderItem"))
check("PurchaseOrderScheduleLine in registry",    purchase_reg.entity_exists("PurchaseOrderScheduleLine"))
check("PurchaseOrderAccountAssignment in reg",    purchase_reg.entity_exists("PurchaseOrderAccountAssignment"))

po_entry = purchase_reg.get_entity("PurchaseOrder")
check("Supplier in PO props",                     po_entry.get_property("Supplier") is not None)
check("PurchasingOrganization in PO props",       po_entry.get_property("PurchasingOrganization") is not None)
check("PurchasingProcessingStatus in PO props",   po_entry.get_property("PurchasingProcessingStatus") is not None)
check("_PurchaseOrderItem nav in PO",             any(n.name == "_PurchaseOrderItem" for n in po_entry.navigation))
check("_PurchaseOrderNote nav in PO",             any(n.name == "_PurchaseOrderNote" for n in po_entry.navigation))
check("_PurchaseOrderPartner nav in PO",          any(n.name == "_PurchaseOrderPartner" for n in po_entry.navigation))
check("_SupplierAddress nav in PO",               any(n.name == "_SupplierAddress" for n in po_entry.navigation))

item_entry = purchase_reg.get_entity("PurchaseOrderItem")
check("Material in POItem props",                 item_entry.get_property("Material") is not None)
check("OrderQuantity in POItem props",            item_entry.get_property("OrderQuantity") is not None)
check("Plant in POItem props",                    item_entry.get_property("Plant") is not None)

# ===========================================================================
# 15. QueryBuilder integration
# ===========================================================================
print("\n── 15. QueryBuilder integration ──")
tool = _make_tool(); tool._do_get.return_value = _make_result([])
tool.list_orders(supplier="1000", top=10, skip=5)
q = tool._do_get.call_args.kwargs.get("query")
check("list_orders query is Query",               type(q).__name__ == "Query")
dec = urllib.parse.unquote(q.raw_query_string)
check("$filter in raw",                           "$filter" in dec)
check("$top=10 in raw",                           "$top=10" in dec)
check("$skip=5 in raw",                           "$skip=5" in dec)

tool2 = _make_tool(); tool2._do_get.return_value = _make_result([])
tool2.get_items("4500000001")
q2 = tool2._do_get.call_args.kwargs.get("query")
check("get_items $filter PurchaseOrder eq",       "PurchaseOrder eq" in urllib.parse.unquote(q2.raw_query_string))

tool3 = _make_tool(); tool3._do_get.return_value = _make_result({})
tool3.get_order_status("4500000001")
q3 = tool3._do_get.call_args.kwargs.get("query")
check("get_order_status $select set",             len(q3.select) > 0)
check("PurchasingProcessingStatus in select",     "PurchasingProcessingStatus" in q3.select)

# ===========================================================================
# 16. Payload validation
# ===========================================================================
print("\n── 16. Payload validation ──")
from sap_tools.sales_tools import _validate_payload_fields
try:
    _validate_payload_fields({"__Bad1__":"x","__Bad2__":"y"},"PurchaseOrder",purchase_reg)
    check("_validate raises on bad fields",       False)
except SAPValidationError as e:
    check("_validate raises SAPValidationError",  True)
    check("field_errors populated",               "__Bad1__" in e.field_errors)
    check("both bad fields in errors",            "__Bad2__" in e.field_errors)

try:
    _validate_payload_fields({"PurchaseOrderType":"NB","Supplier":"1000"},"PurchaseOrder",purchase_reg)
    check("_validate valid fields pass",          True)
except SAPValidationError:
    check("_validate valid fields pass",          False)

# ===========================================================================
# 17. __repr__ and misc
# ===========================================================================
print("\n── 17. __repr__ ──")
tool = _make_tool()
check("PurchaseOrderTool __repr__",               "PurchaseOrderTool" in repr(tool))
check("__repr__ has service url",                 "sap.example.com" in repr(tool))
itool = _make_item_tool()
check("PurchaseOrderItemTool __repr__",           "PurchaseOrderItemTool" in repr(itool))

# _strip_sap_messages from sales_tools reused
from sap_tools.sales_tools import _strip_sap_messages
d = {"PurchaseOrder":"1","SAP__Messages":[{"msg":"w"}],"Supplier":"1000"}
s = _strip_sap_messages(d)
check("_strip_sap_messages removes key",          "SAP__Messages" not in s)
check("_strip_sap_messages keeps other keys",     s.get("PurchaseOrder") == "1")

# ===========================================================================
# Final result
# ===========================================================================
total = len(_CHECKS)
passed = total - len(_FAILURES)
print(f"\n── Results: {passed}/{total} checks passed ──\n")
if _FAILURES:
    print("FAILURES:")
    for f in _FAILURES:
        print(f"  {f}")
    sys.exit(1)
else:
    print("ALL CHECKS PASSED")
