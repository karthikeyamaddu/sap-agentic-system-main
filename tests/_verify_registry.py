"""
_verify_registry.py
===================
Smoke test for sap_tools/registry.py.

Verifies:
  ✔ load()           — both services load without error
  ✔ entity lookup    — canonical key, entity-set name, lower-case
  ✔ alias lookup     — natural language, short code, _Type suffix
  ✔ field lookup     — field_exists(), find_field()
  ✔ capability lookup — supports_operation(), find_entities_by_capability()
  ✔ invalid entity   — EntityNotFoundInRegistry raised
  ✔ invalid field    — field_exists() returns False, find_field() returns []
  ✔ caching          — repeated calls return same object, no re-read
  ✔ merged()         — cross-domain registry contains entities from both services
  ✔ reload()         — state refreshes without error
  ✔ find_entities_by_tag()
  ✔ get_keys / get_properties / get_navigation
  ✔ RegistryEntry.get_property()
  ✔ CapabilityNotSupported on bad operation name

Prints ALL CHECKS PASSED on success.
"""

from __future__ import annotations

import sys
import time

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


# ---------------------------------------------------------------------------
# Import the modules under test
# ---------------------------------------------------------------------------

print("\n── Importing ──")
from sap_tools.registry import Registry, RegistryEntry, PropertyMeta, NavigationMeta
from sap_tools.exceptions import (
    EntityNotFoundInRegistry,
    CapabilityNotSupported,
    RegistryError,
)

check("sap_tools.registry imports cleanly", True)

# ---------------------------------------------------------------------------
# 1. load() — both services
# ---------------------------------------------------------------------------

print("\n── 1. load() ──")

sales_reg = Registry.from_service("sales")
check("sales registry loads", isinstance(sales_reg, Registry))
check("sales registry has entities", len(sales_reg) > 0)

purchase_reg = Registry.from_service("purchase")
check("purchase registry loads", isinstance(purchase_reg, Registry))
check("purchase registry has entities", len(purchase_reg) > 0)

print(f"       sales entities   : {len(sales_reg)}")
print(f"       purchase entities: {len(purchase_reg)}")

# list_entities() returns sorted list of strings
sales_entities = sales_reg.list_entities()
check("list_entities() returns list", isinstance(sales_entities, list))
check("list_entities() contains strings", all(isinstance(e, str) for e in sales_entities))
check("list_entities() is sorted", sales_entities == sorted(sales_entities))

# ---------------------------------------------------------------------------
# 2. Entity lookup — multiple input styles
# ---------------------------------------------------------------------------

print("\n── 2. Entity lookup ──")

# Canonical key
entry = sales_reg.get_entity("SalesOrder_Type")
check("get_entity(canonical key)", isinstance(entry, RegistryEntry))
check("entity_name is canonical key", entry.entity_name == "SalesOrder_Type")
check("entity_set == 'SalesOrder'", entry.entity_set == "SalesOrder")

# Entity-set name (no _Type suffix)
entry2 = sales_reg.get_entity("SalesOrder")
check("get_entity(entity-set name) resolves", entry2.entity_name == "SalesOrder_Type")

# Lower-case entity-set name
entry3 = sales_reg.get_entity("salesorder")
check("get_entity(lower-case) resolves", entry3.entity_name == "SalesOrder_Type")

# Lower-case canonical
entry4 = sales_reg.get_entity("salesorder_type")
check("get_entity(lower-case canonical) resolves", entry4.entity_name == "SalesOrder_Type")

# Purchase — entity-set name
po_entry = purchase_reg.get_entity("PurchaseOrder")
check("purchase get_entity(entity-set name)", po_entry.entity_name == "PurchaseOrder_Type")

# entity_exists() / supports_entity()
check("entity_exists(SalesOrder) True", sales_reg.entity_exists("SalesOrder"))
check("entity_exists(NoSuch) False", not sales_reg.entity_exists("NoSuchEntity"))
check("supports_entity alias works", sales_reg.supports_entity("SalesOrder"))

# __contains__
check("'SalesOrder' in sales_reg", "SalesOrder" in sales_reg)
check("'Bogus' not in sales_reg", "Bogus" not in sales_reg)

# ---------------------------------------------------------------------------
# 3. Alias lookup
# ---------------------------------------------------------------------------

print("\n── 3. Alias lookup ──")

# Purchase has entity_aliases.json; test natural-language aliases
po_aliases = [
    "purchase order_type",
    "purchase order_types",
    "purchaseorder",
    "PurchaseOrder",
    "PurchaseOrder_Type",
]
for alias in po_aliases:
    try:
        result = purchase_reg.resolve_alias(alias)
        check(f"resolve_alias('{alias}')", result == "PurchaseOrder_Type",
              f"got '{result}'")
    except EntityNotFoundInRegistry as exc:
        check(f"resolve_alias('{alias}')", False, str(exc))

# get_aliases() returns a non-empty list
aliases_list = purchase_reg.get_aliases("PurchaseOrder_Type")
check("get_aliases() returns list", isinstance(aliases_list, list))
check("get_aliases() non-empty", len(aliases_list) > 0)
check("canonical key in get_aliases()", "purchaseorder_type" in aliases_list)

# Sales has no aliases file — auto-derived aliases only
so_resolved = sales_reg.resolve_alias("SalesOrder")
check("sales resolve_alias(entity-set name)", so_resolved == "SalesOrder_Type")

so_resolved2 = sales_reg.resolve_alias("salesorder")
check("sales resolve_alias(lower-case)", so_resolved2 == "SalesOrder_Type")

# ---------------------------------------------------------------------------
# 4. Key / property / navigation accessors
# ---------------------------------------------------------------------------

print("\n── 4. Keys / Properties / Navigation ──")

# Keys
so_keys = sales_reg.get_keys("SalesOrder")
check("get_keys() returns tuple", isinstance(so_keys, tuple))
check("SalesOrder key is ('SalesOrder',)", so_keys == ("SalesOrder",))

item_keys = sales_reg.get_keys("SalesOrderItem")
check("SalesOrderItem has 2 keys", len(item_keys) == 2)
check("'SalesOrder' in item keys", "SalesOrder" in item_keys)
check("'SalesOrderItem' in item keys", "SalesOrderItem" in item_keys)

# Properties
so_props = sales_reg.get_properties("SalesOrder")
check("get_properties() returns tuple of PropertyMeta", all(isinstance(p, PropertyMeta) for p in so_props))
check("properties non-empty", len(so_props) > 0)

# Sales properties are plain strings → normalised to PropertyMeta(name=..., edm_type="Edm.String")
so_prop_names = {p.name for p in so_props}
check("'SalesOrder' in property names", "SalesOrder" in so_prop_names)
check("'SoldToParty' in property names", "SoldToParty" in so_prop_names)

# Purchase properties are rich dicts → PropertyMeta with full metadata
po_props = purchase_reg.get_properties("PurchaseOrder")
check("purchase get_properties() non-empty", len(po_props) > 0)
typed_props = [p for p in po_props if p.edm_type != "Edm.String"]
# Some PO fields are Edm.Decimal / Edm.Boolean / Edm.Date
check("purchase has non-String EDM types", len(typed_props) > 0)

# RegistryEntry.get_property()
p = sales_reg.get_entity("SalesOrder").get_property("SoldToParty")
check("get_property('SoldToParty') not None", p is not None)
check("get_property returns PropertyMeta", isinstance(p, PropertyMeta))
p_none = sales_reg.get_entity("SalesOrder").get_property("__NoSuchField__")
check("get_property(missing) returns None", p_none is None)

# Navigation
so_nav = sales_reg.get_navigation("SalesOrder")
check("get_navigation() returns tuple of NavigationMeta", all(isinstance(n, NavigationMeta) for n in so_nav))
nav_names = {n.name for n in so_nav}
check("'_Item' in navigation", "_Item" in nav_names)
check("'_Partner' in navigation", "_Partner" in nav_names)

# ---------------------------------------------------------------------------
# 5. Field lookup
# ---------------------------------------------------------------------------

print("\n── 5. Field lookup ──")

# field_exists()
check("field_exists('SalesOrder') True in sales", sales_reg.field_exists("SalesOrder"))
check("field_exists('__Bogus__') False in sales", not sales_reg.field_exists("__Bogus__"))
check("field_exists('PurchaseOrder') True in purchase", purchase_reg.field_exists("PurchaseOrder"))
check("field_exists('__Bogus__') False in purchase", not purchase_reg.field_exists("__Bogus__"))

# find_field() — purchase has field_index.json
po_field_result = purchase_reg.find_field("PurchaseOrder")
check("find_field('PurchaseOrder') non-empty", len(po_field_result) > 0)
check("find_field() returns list of strings", all(isinstance(s, str) for s in po_field_result))
check("PurchaseOrder_Type in find_field('PurchaseOrder')", "PurchaseOrder_Type" in po_field_result)

# find_field() — sales has no field_index; falls back to linear scan
so_field_result = sales_reg.find_field("SalesOrder")
check("find_field('SalesOrder') non-empty (linear)", len(so_field_result) > 0)
check("SalesOrder_Type in sales find_field", "SalesOrder_Type" in so_field_result)

# find_field() for nonexistent field returns empty list
bogus_result = sales_reg.find_field("__NoSuchField__")
check("find_field(nonexistent) returns []", bogus_result == [])

# ---------------------------------------------------------------------------
# 6. Capability lookup
# ---------------------------------------------------------------------------

print("\n── 6. Capability lookup ──")

check("supports_operation(SalesOrder, get) True", sales_reg.supports_operation("SalesOrder", "get"))
check("supports_operation(SalesOrder, post) True", sales_reg.supports_operation("SalesOrder", "post"))
check("supports_operation(SalesOrder, patch) True", sales_reg.supports_operation("SalesOrder", "patch"))
check("supports_operation(SalesOrder, delete) True", sales_reg.supports_operation("SalesOrder", "delete"))

# Case-insensitive operation name
check("supports_operation case-insensitive", sales_reg.supports_operation("SalesOrder", "GET"))

# find_entities_by_capability()
get_capable = sales_reg.find_entities_by_capability("get")
check("find_entities_by_capability('get') non-empty", len(get_capable) > 0)
check("find_entities_by_capability result is sorted", get_capable == sorted(get_capable))
check("SalesOrder_Type in get-capable list", "SalesOrder_Type" in get_capable)

post_capable = purchase_reg.find_entities_by_capability("post")
check("purchase find_entities_by_capability('post') non-empty", len(post_capable) > 0)

# ---------------------------------------------------------------------------
# 7. Tag-based lookup
# ---------------------------------------------------------------------------

print("\n── 7. find_entities_by_tag() ──")

tag_results = sales_reg.find_entities_by_tag("Pricing")
check("find_entities_by_tag('Pricing') non-empty", len(tag_results) > 0)
check("pricing results contain 'Pricing' in name", all("pricing" in r.lower() for r in tag_results))

tag_none = sales_reg.find_entities_by_tag("__zzzzNeverMatch__")
check("find_entities_by_tag(no match) returns []", tag_none == [])

po_tag = purchase_reg.find_entities_by_tag("PurchaseOrder")
check("find_entities_by_tag('PurchaseOrder') non-empty", len(po_tag) > 0)

# ---------------------------------------------------------------------------
# 8. Error handling — invalid entity
# ---------------------------------------------------------------------------

print("\n── 8. Error handling ──")

# EntityNotFoundInRegistry
raised_not_found = False
try:
    sales_reg.get_entity("TotallyFakeEntity_Type")
except EntityNotFoundInRegistry as exc:
    raised_not_found = True
    check("EntityNotFoundInRegistry message non-empty", bool(str(exc)))
check("get_entity(invalid) raises EntityNotFoundInRegistry", raised_not_found)

# resolve_alias also raises
raised_alias = False
try:
    sales_reg.resolve_alias("__no_such_alias__")
except EntityNotFoundInRegistry:
    raised_alias = True
check("resolve_alias(invalid) raises EntityNotFoundInRegistry", raised_alias)

# get_keys of invalid entity raises
raised_keys = False
try:
    sales_reg.get_keys("NotHere")
except EntityNotFoundInRegistry:
    raised_keys = True
check("get_keys(invalid) raises EntityNotFoundInRegistry", raised_keys)

# CapabilityNotSupported for invalid operation name
raised_bad_op = False
try:
    sales_reg.supports_operation("SalesOrder", "fly")
except CapabilityNotSupported as exc:
    raised_bad_op = True
    check("CapabilityNotSupported message non-empty", bool(str(exc)))
check("supports_operation(bad op) raises CapabilityNotSupported", raised_bad_op)

raised_bad_cap = False
try:
    sales_reg.find_entities_by_capability("explode")
except CapabilityNotSupported:
    raised_bad_cap = True
check("find_entities_by_capability(bad op) raises CapabilityNotSupported", raised_bad_cap)

# RegistryError for bad path
raised_bad_path = False
try:
    Registry("/nonexistent/path/entity_registry.json")
except RegistryError:
    raised_bad_path = True
check("Registry(bad path) raises RegistryError", raised_bad_path)

# ---------------------------------------------------------------------------
# 9. Caching — repeated calls hit memory, no re-read
# ---------------------------------------------------------------------------

print("\n── 9. Caching ──")

# Same RegistryEntry object returned on repeated calls
entry_a = sales_reg.get_entity("SalesOrder")
entry_b = sales_reg.get_entity("SalesOrder")
check("repeated get_entity() returns same object", entry_a is entry_b)

# Time many lookups — all should be sub-millisecond (memory only)
start = time.perf_counter()
for _ in range(10_000):
    sales_reg.get_entity("SalesOrder")
elapsed_ms = (time.perf_counter() - start) * 1000
check(
    "10,000 lookups complete in < 500 ms",
    elapsed_ms < 500,
    f"took {elapsed_ms:.1f} ms",
)
print(f"       10,000 lookups in {elapsed_ms:.1f} ms")

# reload() refreshes without raising
sales_reg.reload()
check("reload() does not raise", True)
entry_after_reload = sales_reg.get_entity("SalesOrder")
check("get_entity() works after reload()", isinstance(entry_after_reload, RegistryEntry))

# ---------------------------------------------------------------------------
# 10. merged() — cross-domain registry
# ---------------------------------------------------------------------------

print("\n── 10. merged() ──")

merged = Registry.merged(sales_reg, purchase_reg)
check("merged registry is Registry", isinstance(merged, Registry))
check(
    "merged has at least as many entities as both",
    len(merged) >= len(sales_reg) + len(purchase_reg),
)

# Both domains accessible
merged_so = merged.get_entity("SalesOrder")
check("merged contains SalesOrder", merged_so.entity_name == "SalesOrder_Type")

merged_po = merged.get_entity("PurchaseOrder")
check("merged contains PurchaseOrder", merged_po.entity_name == "PurchaseOrder_Type")

# merged requires >= 2 registries
raised_merge_err = False
try:
    Registry.merged(sales_reg)
except RegistryError:
    raised_merge_err = True
check("merged(single) raises RegistryError", raised_merge_err)

# ---------------------------------------------------------------------------
# 11. RegistryEntry immutability
# ---------------------------------------------------------------------------

print("\n── 11. RegistryEntry immutability ──")

entry = sales_reg.get_entity("SalesOrder")
try:
    entry.entity_name = "Hacked"  # type: ignore[misc]
    check("RegistryEntry is immutable (frozen dataclass)", False, "mutation succeeded unexpectedly")
except Exception:
    check("RegistryEntry is immutable (frozen dataclass)", True)

prop = entry.properties[0]
try:
    prop.name = "Hacked"  # type: ignore[misc]
    check("PropertyMeta is immutable", False, "mutation succeeded unexpectedly")
except Exception:
    check("PropertyMeta is immutable", True)

# ---------------------------------------------------------------------------
# 12. __repr__ and __len__
# ---------------------------------------------------------------------------

print("\n── 12. __repr__ / __len__ ──")

check("__repr__ contains 'Registry'", "Registry" in repr(sales_reg))
check("__len__ matches list_entities", len(sales_reg) == len(sales_reg.list_entities()))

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
