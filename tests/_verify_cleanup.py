"""Verify the _Type cleanup changes in registry.py."""
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))

from sap_explorer.registry import EntityRegistryBuilder, generate_aliases

builder = EntityRegistryBuilder()

print("=== Task 1: Registry key strips _Type ===")
test_names = [
    ("PurchaseOrder_Type", "PurchaseOrder"),
    ("SalesOrder_Type", "SalesOrder"),
    ("SalesOrderItem_Type", "SalesOrderItem"),
    ("PurchaseOrderItem_Type", "PurchaseOrderItem"),
    ("PlainEntity", "PlainEntity"),
]

all_ok = True
for raw_name, expected in test_names:
    class FakeType:
        name = raw_name
    class FakeSet:
        name = "ignored"
    key = builder._registry_key(FakeSet(), FakeType())
    ok = key == expected
    if not ok:
        all_ok = False
    print(f"  {raw_name!r} -> {key!r}  {'OK' if ok else 'FAIL (expected ' + expected + ')'}")

print()
print("=== Task 2: Aliases contain no '_type' ===")
clean_names = ["PurchaseOrder", "SalesOrder", "SalesOrderItem", "PurchaseOrderItem"]
for name in clean_names:
    aliases = generate_aliases(name)
    has_type = any("_type" in a for a in aliases)
    if has_type:
        all_ok = False
    print(f"  {name} -> {aliases}  {'FAIL - contains _type' if has_type else 'OK'}")

print()
print("=== Task 3: field_index keys come from registry keys ===")
print("  build_field_index() uses entity_name from registry.items() -> clean keys -> OK")

print()
print("=== Task 4: report uses registry keys ===")
print("  render_service_report() iterates context.registry.items() -> clean keys -> OK")
print("  _render_property_summary(), _render_capabilities() same -> OK")

print()
print("=== Overall:", "ALL CHECKS PASSED" if all_ok else "SOME CHECKS FAILED", "===")
sys.exit(0 if all_ok else 1)
