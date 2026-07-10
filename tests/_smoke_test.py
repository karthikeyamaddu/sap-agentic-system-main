"""Quick smoke test for the enhanced registry and report modules."""
import sys
import pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))

from sap_explorer.metadata import Property, NavigationProperty, ReferentialConstraint
from sap_explorer.registry import (
    EntityRegistryBuilder,
    generate_aliases,
    _property_to_dict,
    _navigation_to_dict,
)

# ---- Alias generation ----
print("=== Alias Tests ===")
for name in ["SalesOrder", "SalesOrderItem", "PurchaseOrder", "PurchaseOrderItem"]:
    print(f"  {name}: {generate_aliases(name)}")

# ---- Property serialisation ----
print("\n=== Property dicts ===")
p1 = Property(name="SalesOrder", type_name="Edm.String", nullable=False, max_length="10")
print(f"  {_property_to_dict(p1)}")

p2 = Property(name="NetAmount", type_name="Edm.Decimal", nullable=True, precision="16", scale="2")
print(f"  {_property_to_dict(p2)}")

p3 = Property(name="CreationDate", type_name="Edm.DateTimeOffset", nullable=True)
print(f"  {_property_to_dict(p3)}")  # no optional facets → minimal dict

# ---- Navigation serialisation ----
print("\n=== Navigation dicts ===")
n1 = NavigationProperty(name="_Item", type_name="Collection(API_SALES.SalesOrderItem)")
print(f"  {_navigation_to_dict(n1, {'_Item': 'SalesOrderItem'})}")

n2 = NavigationProperty(name="_Header", type_name="API_SALES.SalesOrder", partner="_Item")
print(f"  {_navigation_to_dict(n2, {})}")

n3 = NavigationProperty(
    name="_Partner",
    type_name="API_SALES.SalesOrder",
    referential_constraints=(ReferentialConstraint(property_name="SalesOrder", referenced_property="SalesOrder"),),
)
print(f"  {_navigation_to_dict(n3, {'_Partner': 'SalesOrder'})}")

# ---- Field index ----
print("\n=== Field index ===")
registry = {
    "SalesOrder": {
        "properties": [
            {"name": "SalesOrder", "type": "Edm.String", "nullable": False},
            {"name": "CreationDate", "type": "Edm.DateTimeOffset", "nullable": True},
        ],
        "navigation": [],
        "keys": ["SalesOrder"],
        "capabilities": {},
        "entity_set": "SalesOrder",
        "entity_type": "SalesOrder",
        "sample_file": None,
        "supports_get": True,
    },
    "PurchaseOrder": {
        "properties": [
            {"name": "PurchaseOrder", "type": "Edm.String", "nullable": False},
            {"name": "CreationDate", "type": "Edm.DateTimeOffset", "nullable": True},
        ],
        "navigation": [],
        "keys": ["PurchaseOrder"],
        "capabilities": {},
        "entity_set": "PurchaseOrder",
        "entity_type": "PurchaseOrder",
        "sample_file": None,
        "supports_get": True,
    },
}
builder = EntityRegistryBuilder()
field_index = builder.build_field_index(registry)
print(f"  {field_index}")

# ---- Entity aliases ----
print("\n=== Entity aliases ===")
aliases = builder.build_entity_aliases(registry)
for k, v in aliases.items():
    print(f"  {k}: {v}")

print("\n✔ All smoke tests passed.")
