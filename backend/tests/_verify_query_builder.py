"""
_verify_query_builder.py
========================
Smoke test for sap_tools/query_builder.py  — >= 150 assertions.

Coverage
--------
  select / select_all
  filter_eq / ne / gt / ge / lt / le
  filter_contains / startswith / endswith
  filter_in / between / is_null / is_not_null
  filter_raw  (escape hatch)
  multiple filters (AND composition)
  order_by asc / desc / multiple
  expand (single + multiple)
  top / skip / count / search
  build() → Query
  Query.to_dict() / to_odata() / __str__
  Query immutability
  encoded output (URL encoding)
  invalid property → QueryBuilderError
  invalid navigation → QueryBuilderError
  invalid top/skip → QueryBuilderError
  builder reuse + clear()
  unvalidated mode (entry=None)
  _encode_value type coverage
  FilterCondition.to_odata() direct
  OrderBy.to_odata() direct

Prints ALL CHECKS PASSED on success.
"""

from __future__ import annotations

import datetime
import sys
import urllib.parse
from decimal import Decimal

# ---------------------------------------------------------------------------
# Tiny harness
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


def raises(exc_type: type, fn, *args, **kwargs) -> bool:
    """Return True if fn(*args,**kwargs) raises exc_type."""
    try:
        fn(*args, **kwargs)
        return False
    except exc_type:
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Imports
# ---------------------------------------------------------------------------

print("\n── Importing ──")
from sap_tools.query_builder import (
    FilterCondition, FilterOperator, OrderBy, Query, QueryBuilder,
    _encode_value,
)
from sap_tools.registry import Registry
from sap_tools.exceptions import QueryBuilderError

check("query_builder imports cleanly", True)

# ---------------------------------------------------------------------------
# Fixtures: load real RegistryEntry objects
# ---------------------------------------------------------------------------

sales_reg = Registry.from_service("sales")
so_entry = sales_reg.get_entity("SalesOrder")       # has _Item,_Partner,_PricingElement nav
item_entry = sales_reg.get_entity("SalesOrderItem")

purchase_reg = Registry.from_service("purchase")
po_entry = purchase_reg.get_entity("PurchaseOrder")

# ---------------------------------------------------------------------------
# 1. _encode_value
# ---------------------------------------------------------------------------

print("\n── 1. _encode_value ──")

check("str encoded with quotes",          _encode_value("1000") == "'1000'")
check("str with apostrophe escaped",      _encode_value("O'Brien") == "'O''Brien'")
check("int encoded as-is",                _encode_value(42) == "42")
check("float encoded as-is",             _encode_value(3.14) == "3.14")
check("Decimal encoded as-is",           _encode_value(Decimal("1.50")) == "1.50")
check("True encodes to 'true'",          _encode_value(True) == "true")
check("False encodes to 'false'",        _encode_value(False) == "false")
check("None encodes to 'null'",          _encode_value(None) == "null")
check("date encodes to ISO",             _encode_value(datetime.date(2025, 1, 15)) == "2025-01-15")
check("datetime encodes to ISO UTC",     _encode_value(datetime.datetime(2025, 1, 15, 12, 0, 0)) == "2025-01-15T12:00:00Z")
check("unsupported type raises",         raises(QueryBuilderError, _encode_value, object()))

# ---------------------------------------------------------------------------
# 2. FilterCondition.to_odata() — all operators
# ---------------------------------------------------------------------------

print("\n── 2. FilterCondition.to_odata() ──")

check("EQ",         FilterCondition("SoldToParty", FilterOperator.EQ, "1000").to_odata() == "SoldToParty eq '1000'")
check("NE",         FilterCondition("SoldToParty", FilterOperator.NE, "1000").to_odata() == "SoldToParty ne '1000'")
check("GT int",     FilterCondition("TotalNetAmount", FilterOperator.GT, 100).to_odata() == "TotalNetAmount gt 100")
check("GE int",     FilterCondition("TotalNetAmount", FilterOperator.GE, 0).to_odata()   == "TotalNetAmount ge 0")
check("LT int",     FilterCondition("TotalNetAmount", FilterOperator.LT, 999).to_odata() == "TotalNetAmount lt 999")
check("LE int",     FilterCondition("TotalNetAmount", FilterOperator.LE, 500).to_odata() == "TotalNetAmount le 500")
check("CONTAINS",   FilterCondition("SalesOrderType", FilterOperator.CONTAINS, "TA").to_odata() == "contains(SalesOrderType,'TA')")
check("STARTSWITH", FilterCondition("SalesOrderType", FilterOperator.STARTSWITH, "T").to_odata() == "startswith(SalesOrderType,'T')")
check("ENDSWITH",   FilterCondition("SalesOrderType", FilterOperator.ENDSWITH, "A").to_odata() == "endswith(SalesOrderType,'A')")
check("IN str list", FilterCondition("SalesOrderType", FilterOperator.IN, ["TA","OR"]).to_odata() == "SalesOrderType in ('TA','OR')")
check("IN int list", FilterCondition("TotalNetAmount", FilterOperator.IN, [100, 200]).to_odata() == "TotalNetAmount in (100,200)")
check("BETWEEN",    FilterCondition("TotalNetAmount", FilterOperator.BETWEEN, 100, 500).to_odata() == "(TotalNetAmount ge 100 and TotalNetAmount le 500)")
check("IS_NULL",    FilterCondition("DeliveryBlockReason", FilterOperator.IS_NULL).to_odata() == "DeliveryBlockReason eq null")
check("IS_NOT_NULL",FilterCondition("DeliveryBlockReason", FilterOperator.IS_NOT_NULL).to_odata() == "DeliveryBlockReason ne null")
check("BETWEEN missing value2 raises", raises(QueryBuilderError, FilterCondition("F", FilterOperator.BETWEEN, 1, None).to_odata))
check("IN non-list raises", raises(QueryBuilderError, FilterCondition("F", FilterOperator.IN, "bad").to_odata))

# ---------------------------------------------------------------------------
# 3. OrderBy.to_odata()
# ---------------------------------------------------------------------------

print("\n── 3. OrderBy.to_odata() ──")

check("asc",  OrderBy("SalesOrder").to_odata() == "SalesOrder asc")
check("desc", OrderBy("SalesOrder", descending=True).to_odata() == "SalesOrder desc")

# ---------------------------------------------------------------------------
# 4. select / select_all
# ---------------------------------------------------------------------------

print("\n── 4. select / select_all ──")

b = QueryBuilder(so_entry)
b.select("SalesOrder", "SoldToParty")
q = b.build()
check("select produces $select", "$select=SalesOrder%2CSoldToParty" in q.raw_query_string or "SalesOrder,SoldToParty" in urllib.parse.unquote(q.raw_query_string))
check("select tuple correct", set(q.select) == {"SalesOrder", "SoldToParty"})
check("to_dict select correct", set(q.to_dict()["select"]) == {"SalesOrder", "SoldToParty"})

b.clear()
b.select("SalesOrder", "SalesOrderType", "TotalNetAmount")
q2 = b.build()
check("select 3 fields", len(q2.select) == 3)

# select_all clears select
b.clear()
b.select("SalesOrder")
b.select_all()
q3 = b.build()
check("select_all clears $select", "$select" not in q3.raw_query_string)
check("select tuple empty after select_all", q3.select == ())

# deduplication: calling select twice with same field
b.clear()
b.select("SalesOrder").select("SalesOrder")
q4 = b.build()
check("select deduplicates fields", q4.select.count("SalesOrder") == 1)

# invalid field raises
b.clear()
check("select invalid field raises", raises(QueryBuilderError, b.select, "__NoSuch__"))

# ---------------------------------------------------------------------------
# 5. filter_eq
# ---------------------------------------------------------------------------

print("\n── 5. filter_eq ──")

b.clear()
b.filter_eq("SoldToParty", "1000")
q = b.build()
check("filter_eq in raw_query_string", "SoldToParty" in urllib.parse.unquote(q.raw_query_string))
check("filter_eq operator", q.filters[0].operator == FilterOperator.EQ)
check("filter_eq value", q.filters[0].value == "1000")
check("filter_eq odata fragment", q.filters[0].to_odata() == "SoldToParty eq '1000'")

# ---------------------------------------------------------------------------
# 6. filter_gt / ge / lt / le / ne
# ---------------------------------------------------------------------------

print("\n── 6. comparison filters ──")

b.clear(); b.filter_gt("TotalNetAmount", 1000)
check("filter_gt operator", b.build().filters[0].operator == FilterOperator.GT)

b.clear(); b.filter_ge("TotalNetAmount", 0)
check("filter_ge operator", b.build().filters[0].operator == FilterOperator.GE)

b.clear(); b.filter_lt("TotalNetAmount", 9999)
check("filter_lt operator", b.build().filters[0].operator == FilterOperator.LT)

b.clear(); b.filter_le("TotalNetAmount", 500)
check("filter_le operator", b.build().filters[0].operator == FilterOperator.LE)

b.clear(); b.filter_ne("SalesOrderType", "RET")
check("filter_ne operator", b.build().filters[0].operator == FilterOperator.NE)

# invalid field
b.clear()
check("filter_gt invalid field raises", raises(QueryBuilderError, b.filter_gt, "__Bad__", 1))

# ---------------------------------------------------------------------------
# 7. filter_contains / startswith / endswith
# ---------------------------------------------------------------------------

print("\n── 7. string function filters ──")

b.clear(); b.filter_contains("SalesOrderType", "TA")
frag = b.build().filters[0].to_odata()
check("filter_contains fragment", frag == "contains(SalesOrderType,'TA')")

b.clear(); b.filter_startswith("SalesOrderType", "T")
frag = b.build().filters[0].to_odata()
check("filter_startswith fragment", frag == "startswith(SalesOrderType,'T')")

b.clear(); b.filter_endswith("SalesOrderType", "A")
frag = b.build().filters[0].to_odata()
check("filter_endswith fragment", frag == "endswith(SalesOrderType,'A')")

# ---------------------------------------------------------------------------
# 8. filter_between
# ---------------------------------------------------------------------------

print("\n── 8. filter_between ──")

b.clear()
b.filter_between("TotalNetAmount", 100, 500)
q = b.build()
frag = q.filters[0].to_odata()
check("filter_between fragment", frag == "(TotalNetAmount ge 100 and TotalNetAmount le 500)")
check("filter_between operator stored", q.filters[0].operator == FilterOperator.BETWEEN)
check("filter_between value", q.filters[0].value == 100)
check("filter_between value2", q.filters[0].value2 == 500)
check("filter_between in raw string", "TotalNetAmount" in urllib.parse.unquote(q.raw_query_string))

# date range
b.clear()
b.filter_between("RequestedDeliveryDate", datetime.date(2025,1,1), datetime.date(2025,12,31))
q = b.build()
frag = q.filters[0].to_odata()
check("filter_between date fragment contains ge", "ge" in frag)
check("filter_between date fragment contains le", "le" in frag)
check("filter_between date lower bound", "2025-01-01" in frag)
check("filter_between date upper bound", "2025-12-31" in frag)

# ---------------------------------------------------------------------------
# 9. filter_is_null / is_not_null
# ---------------------------------------------------------------------------

print("\n── 9. null filters ──")

b.clear(); b.filter_is_null("DeliveryBlockReason")
check("filter_is_null fragment", b.build().filters[0].to_odata() == "DeliveryBlockReason eq null")

b.clear(); b.filter_is_not_null("DeliveryBlockReason")
check("filter_is_not_null fragment", b.build().filters[0].to_odata() == "DeliveryBlockReason ne null")

# ---------------------------------------------------------------------------
# 10. filter_raw (escape hatch)
# ---------------------------------------------------------------------------

print("\n── 10. filter_raw ──")

b.clear()
b.filter_raw("year(SalesOrderDate) eq 2025")
q = b.build()
check("filter_raw stored", len(q.filters) == 1)
frag = q.filters[0].to_odata()
check("filter_raw to_odata verbatim", frag == "year(SalesOrderDate) eq 2025")
check("filter_raw in raw_query_string", "year" in urllib.parse.unquote(q.raw_query_string))

# ---------------------------------------------------------------------------
# 11. Multiple filters (AND composition)
# ---------------------------------------------------------------------------

print("\n── 11. multiple filters ──")

b.clear()
b.filter_eq("SoldToParty", "1000")
b.filter_eq("SalesOrganization", "1010")
b.filter_gt("TotalNetAmount", 0)
q = b.build()
check("3 filters accumulated", len(q.filters) == 3)
raw = urllib.parse.unquote(q.raw_query_string)
check("multiple filters joined with ' and '", raw.count(" and ") >= 2)
check("first filter present", "SoldToParty" in raw)
check("second filter present", "SalesOrganization" in raw)
check("third filter present", "TotalNetAmount" in raw)
check("to_dict filters length", len(q.to_dict()["filters"]) == 3)
check("each to_dict filter has odata key", all("odata" in f for f in q.to_dict()["filters"]))

# ---------------------------------------------------------------------------
# 12. expand
# ---------------------------------------------------------------------------

print("\n── 12. expand ──")

b.clear()
b.expand("_Item")
q = b.build()
check("single expand in raw", "$expand=_Item" in urllib.parse.unquote(q.raw_query_string))
check("expand tuple correct", "_Item" in q.expand)

b.clear()
b.expand("_Item", "_Partner")
q = b.build()
check("two expands in tuple", set(q.expand) == {"_Item", "_Partner"})
raw = urllib.parse.unquote(q.raw_query_string)
check("two expands in raw string", "_Item" in raw and "_Partner" in raw)
check("expand deduplicated", q.expand.count("_Item") == 1)

# invalid navigation
b.clear()
check("expand invalid nav raises", raises(QueryBuilderError, b.expand, "__BadNav__"))

# to_dict
b.clear(); b.expand("_Item")
check("to_dict expand", b.build().to_dict()["expand"] == ["_Item"])

# ---------------------------------------------------------------------------
# 13. order_by asc / desc / multiple
# ---------------------------------------------------------------------------

print("\n── 13. order_by ──")

b.clear()
b.order_by("SalesOrder")
q = b.build()
check("order_by asc in raw", "$orderby=SalesOrder+asc" in q.raw_query_string or "SalesOrder asc" in urllib.parse.unquote(q.raw_query_string))
check("order_by descending=False by default", not q.order_by[0].descending)
check("order_by field correct", q.order_by[0].field == "SalesOrder")

b.clear()
b.order_by("TotalNetAmount", descending=True)
q = b.build()
check("order_by desc in raw", "TotalNetAmount desc" in urllib.parse.unquote(q.raw_query_string))
check("order_by descending=True", q.order_by[0].descending is True)

b.clear()
b.order_by("SalesOrder").order_by("TotalNetAmount", descending=True)
q = b.build()
check("multiple order_by length", len(q.order_by) == 2)
raw = urllib.parse.unquote(q.raw_query_string)
check("multiple order_by both in raw", "SalesOrder" in raw and "TotalNetAmount" in raw)
check("to_dict order_by length", len(q.to_dict()["order_by"]) == 2)
check("to_dict order_by has odata key", all("odata" in o for o in q.to_dict()["order_by"]))

# invalid field
b.clear()
check("order_by invalid field raises", raises(QueryBuilderError, b.order_by, "__Bad__"))

# ---------------------------------------------------------------------------
# 14. top / skip / count
# ---------------------------------------------------------------------------

print("\n── 14. top / skip / count ──")

b.clear(); b.top(20)
q = b.build()
check("top=20 in raw", "$top=20" in urllib.parse.unquote(q.raw_query_string))
check("top stored in Query", q.top == 20)

b.clear(); b.skip(40)
q = b.build()
check("skip=40 in raw", "$skip=40" in urllib.parse.unquote(q.raw_query_string))
check("skip stored in Query", q.skip == 40)

b.clear(); b.top(10).skip(0)
q = b.build()
check("top+skip both in raw", "$top=10" in urllib.parse.unquote(q.raw_query_string) and "$skip=0" in urllib.parse.unquote(q.raw_query_string))

b.clear(); b.count()
q = b.build()
check("count=true in raw", "$count=true" in urllib.parse.unquote(q.raw_query_string))
check("count stored True", q.count is True)

b.clear(); b.count(False)
check("count disabled", not b.build().count)

# invalid top
b.clear()
check("top 0 raises", raises(QueryBuilderError, b.top, 0))
check("top -1 raises", raises(QueryBuilderError, b.top, -1))
check("top str raises", raises(QueryBuilderError, b.top, "10"))

# invalid skip
b.clear()
check("skip -1 raises", raises(QueryBuilderError, b.skip, -1))
check("skip str raises", raises(QueryBuilderError, b.skip, "5"))

# skip 0 is valid
b.clear()
check("skip 0 is valid", b.skip(0).build().skip == 0)

# ---------------------------------------------------------------------------
# 15. search
# ---------------------------------------------------------------------------

print("\n── 15. search ──")

b.clear(); b.search("bicycle")
q = b.build()
check("search in raw", "bicycle" in urllib.parse.unquote(q.raw_query_string))
check("search stored in Query", q.search == "bicycle")
check("to_dict search", q.to_dict()["search"] == "bicycle")

b.clear()
check("search empty string raises", raises(QueryBuilderError, b.search, ""))
check("search whitespace raises", raises(QueryBuilderError, b.search, "   "))

# ---------------------------------------------------------------------------
# 16. build() → Query structure
# ---------------------------------------------------------------------------

print("\n── 16. build() → Query ──")

b.clear()
b.select("SalesOrder", "SoldToParty").filter_eq("SoldToParty", "1000").filter_gt("TotalNetAmount", 0).order_by("SalesOrder").top(20).skip(0).count().expand("_Item")
q = b.build()

check("Query is Query instance", isinstance(q, Query))
check("entity is entity_set name", q.entity == "SalesOrder")
check("filters tuple len 2", len(q.filters) == 2)
check("select tuple len 2", len(q.select) == 2)
check("expand tuple has _Item", "_Item" in q.expand)
check("order_by tuple len 1", len(q.order_by) == 1)
check("top 20", q.top == 20)
check("skip 0", q.skip == 0)
check("count True", q.count is True)
check("raw_query_string non-empty", bool(q.raw_query_string))

# ---------------------------------------------------------------------------
# 17. Query.to_dict()
# ---------------------------------------------------------------------------

print("\n── 17. Query.to_dict() ──")

d = q.to_dict()
required_keys = {"entity","filters","select","expand","order_by","top","skip","count","search","raw_query_string"}
check("to_dict has all keys", required_keys <= set(d.keys()))
check("to_dict entity", d["entity"] == "SalesOrder")
check("to_dict top", d["top"] == 20)
check("to_dict skip", d["skip"] == 0)
check("to_dict count", d["count"] is True)
check("to_dict filters list", isinstance(d["filters"], list))
check("to_dict select list", isinstance(d["select"], list))
check("to_dict expand list", isinstance(d["expand"], list))
check("to_dict order_by list", isinstance(d["order_by"], list))

# ---------------------------------------------------------------------------
# 18. Query.to_odata()
# ---------------------------------------------------------------------------

print("\n── 18. Query.to_odata() ──")

odata = q.to_odata()
check("to_odata returns string", isinstance(odata, str))
check("to_odata non-empty", bool(odata))
check("to_odata equals raw_query_string", odata == q.raw_query_string)
decoded = urllib.parse.unquote(odata)
check("decoded contains $filter", "$filter" in decoded)
check("decoded contains $select", "$select" in decoded)
check("decoded contains $expand", "$expand" in decoded)
check("decoded contains $orderby", "$orderby" in decoded)
check("decoded contains $top", "$top" in decoded)
check("decoded contains $skip", "$skip" in decoded)
check("decoded contains $count", "$count" in decoded)

# ---------------------------------------------------------------------------
# 19. Query.__str__ and __repr__
# ---------------------------------------------------------------------------

print("\n── 19. Query __str__ / __repr__ ──")

check("__str__ contains entity", "SalesOrder" in str(q))
check("__str__ contains ?", "?" in str(q))
check("__repr__ contains entity", "SalesOrder" in repr(q))
check("__repr__ contains filters", "filters=" in repr(q))

# ---------------------------------------------------------------------------
# 20. Immutable Query
# ---------------------------------------------------------------------------

print("\n── 20. Query immutability ──")

def _try_mutate():
    q.top = 99  # type: ignore[misc]

check("Query is frozen dataclass", raises(Exception, _try_mutate))

def _try_mutate_filters():
    q.filters = ()  # type: ignore[misc]

check("Query.filters is immutable", raises(Exception, _try_mutate_filters))

# FilterCondition is also frozen
fc = q.filters[0]
def _try_mutate_fc():
    fc.value = "changed"  # type: ignore[misc]

check("FilterCondition is immutable", raises(Exception, _try_mutate_fc))

# OrderBy is frozen
ob = q.order_by[0]
def _try_mutate_ob():
    ob.descending = True  # type: ignore[misc]

check("OrderBy is immutable", raises(Exception, _try_mutate_ob))

# ---------------------------------------------------------------------------
# 21. Builder reuse + clear()
# ---------------------------------------------------------------------------

print("\n── 21. Builder reuse / clear() ──")

b.clear()
q1 = b.select("SalesOrder").filter_eq("SoldToParty", "1000").top(5).build()
check("q1 select correct", "SalesOrder" in q1.select)
check("q1 top=5", q1.top == 5)

b.clear()
q2 = b.filter_eq("SalesOrderType", "TA").top(10).build()
check("q2 has no select from q1", q2.select == ())
check("q2 top=10", q2.top == 10)
check("q2 filter is TA not 1000", q2.filters[0].value == "TA")
check("q1 unaffected after clear", q1.top == 5)     # q1 is frozen, still correct
check("clear returns self", b.clear() is b)

# build multiple times without clear (state accumulates)
b.clear()
b.top(3)
q_a = b.build()
q_b = b.build()
check("build idempotent (same state)", q_a.top == q_b.top == 3)
check("build returns new Query each time", q_a is not q_b)

# ---------------------------------------------------------------------------
# 22. Unvalidated mode (entry=None)
# ---------------------------------------------------------------------------

print("\n── 22. Unvalidated mode (entry=None) ──")

ub = QueryBuilder(None)
ub.select("AnyField").filter_eq("AnyField", "val").order_by("AnyField").expand("AnyNav").top(5)
q_u = ub.build()
check("unvalidated mode builds ok", isinstance(q_u, Query))
check("unvalidated select stored", "AnyField" in q_u.select)
check("unvalidated entity is empty string", q_u.entity == "")
check("unvalidated filter stored", len(q_u.filters) == 1)

# ---------------------------------------------------------------------------
# 23. Encoded output — special characters
# ---------------------------------------------------------------------------

print("\n── 23. Encoded output ──")

b.clear()
b.filter_eq("SoldToParty", "O'Brien & Co")
raw = b.build().raw_query_string
decoded = urllib.parse.unquote(raw)
# OData single-quote escaping: apostrophe → '' ; then URL-encoded
check("special chars encoded properly", "O''Brien" in decoded)
check("raw_query_string is URL-encoded string", isinstance(raw, str))

# Verify urllib can parse it back cleanly
parsed = dict(urllib.parse.parse_qsl(raw))
check("parse_qsl round-trips $filter key", "$filter" in parsed)

# ---------------------------------------------------------------------------
# 24. Full realistic SalesOrder query
# ---------------------------------------------------------------------------

print("\n── 24. Realistic SalesOrder query ──")

b.clear()
b.select("SalesOrder", "SoldToParty", "SalesOrganization", "TotalNetAmount", "OverallSDProcessStatus")
b.filter_eq("SoldToParty", "1000")
b.filter_eq("SalesOrganization", "1010")
b.filter_between("TotalNetAmount", 0, 999999)
b.filter_is_not_null("RequestedDeliveryDate")
b.order_by("SalesOrder", descending=True)
b.top(50)
b.skip(0)
b.count()
q = b.build()

check("realistic: entity", q.entity == "SalesOrder")
check("realistic: 4 filters", len(q.filters) == 4)
check("realistic: 5 selects", len(q.select) == 5)
check("realistic: count True", q.count is True)
check("realistic: top 50", q.top == 50)
decoded = urllib.parse.unquote(q.raw_query_string)
check("realistic: $filter present", "$filter=" in decoded)
check("realistic: $orderby desc", "SalesOrder desc" in decoded)
check("realistic: between fragment", "TotalNetAmount ge 0" in decoded)
check("realistic: is_not_null fragment", "RequestedDeliveryDate ne null" in decoded)

# to_dict round-trip
d = q.to_dict()
check("realistic: to_dict entity", d["entity"] == "SalesOrder")
check("realistic: to_dict 4 filters", len(d["filters"]) == 4)

# ---------------------------------------------------------------------------
# 25. Full realistic PurchaseOrder query (purchase registry)
# ---------------------------------------------------------------------------

print("\n── 25. Realistic PurchaseOrder query ──")

pb = QueryBuilder(po_entry)
pb.filter_eq("PurchaseOrderType", "NB")
pb.filter_ge("PurchaseOrderDate", datetime.date(2025, 1, 1))
pb.top(20).skip(0)
pq = pb.build()

check("po: entity is PurchaseOrder", pq.entity == "PurchaseOrder")
check("po: 2 filters", len(pq.filters) == 2)
check("po: top 20", pq.top == 20)
decoded = urllib.parse.unquote(pq.raw_query_string)
check("po: PurchaseOrderType in filter", "PurchaseOrderType" in decoded)
check("po: date in filter", "2025-01-01" in decoded)

# ---------------------------------------------------------------------------
# Final result
# ---------------------------------------------------------------------------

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
