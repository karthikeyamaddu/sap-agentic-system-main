# SAP Tool Layer — Architecture Proposal

## Context and Constraints

The Explorer layer is frozen. It produces these artifacts per service:

```
sap_explorer/output/{service}/
├── entity_registry.json     ← primary contract for the Tool Layer
├── capabilities.json
├── field_index.json
├── entity_aliases.json
└── samples/{EntitySet}.json
```

The `entity_registry.json` schema (confirmed from live output) is:

```json
{
  "EntityName": {
    "entity_set": "EntitySetName",
    "entity_type": "fully.qualified.TypeName",
    "keys": ["KeyField"],
    "properties": [{"name": "...", "type": "Edm.String", "nullable": false}],
    "navigation": [{"name": "_Item", "target_entity": "...", "collection": true}],
    "sample_file": "samples/EntitySet.json",
    "supports_get": true,
    "capabilities": {"get": true, "post": true, "patch": true, "delete": true}
  }
}
```

> NOTE: The sales registry uses plain strings for `properties`; the purchase registry
> uses rich property dicts. The Tool Layer registry reader must handle both formats.

---

## Module Tree

```
sap_tools/
├── __init__.py              Public package surface
├── base.py                  BaseTool — HTTP, auth, response normalisation
├── query_builder.py         ODataQueryBuilder — fluent filter/select/expand
├── registry.py              ToolRegistry — loads entity_registry.json
├── exceptions.py            Domain exception hierarchy
├── sales_tools.py           SalesOrderTool, SalesOrderItemTool
└── purchase_tools.py        PurchaseOrderTool, PurchaseOrderItemTool, ...
```

---

## 1. exceptions.py

### Responsibilities
Single source of truth for all error conditions. Agents and LangGraph nodes catch
these types — never `requests.HTTPError` or raw SAP JSON errors.

### Public Class Hierarchy

```
SAPToolError(Exception)                     # base — always safe to catch
  ├── SAPAuthError(SAPToolError)            # 401 / 403 from SAP
  ├── SAPNotFoundError(SAPToolError)        # 404 — entity key not found
  ├── SAPValidationError(SAPToolError)      # 400 — bad field value / missing required field
  │     └── .field_errors: dict[str, str]  # field → message, from SAP error body
  ├── SAPConflictError(SAPToolError)        # 409 — duplicate key, locked document
  ├── SAPServerError(SAPToolError)          # 5xx from SAP
  ├── RegistryError(SAPToolError)           # entity_registry.json missing or malformed
  │     ├── EntityNotFoundInRegistry        # entity name not in registry
  │     └── CapabilityNotSupported          # e.g. DELETE on entity without keys
  └── QueryBuilderError(SAPToolError)       # invalid filter expression / unknown field
```

### Attributes on every exception
- `entity_name: str | None` — which entity triggered the error
- `http_status: int | None` — original HTTP status code

### Design Notes
- `SAPValidationError.field_errors` is populated by parsing `error.innererror.errordetails`
  from the SAP OData error body, mapping each `target` field name to its message.
- No exception class imports anything else from `sap_tools` — zero circular dependencies.

### Future Extensibility
Add `SAPRateLimitError` and `SAPTimeoutError` without any changes to callers.

---

## 2. registry.py

### Responsibilities
- Load and cache `entity_registry.json` for one or more services.
- Answer schema questions: key fields, property list, capability flags.
- Accept entity lookup by clean name (`SalesOrder`), `_Type`-suffixed name
  (`SalesOrder_Type`), or alias (`sales order`, `SO`).
- Never make HTTP calls.

### Public Classes

#### PropertyMeta

```python
@dataclass(frozen=True)
class PropertyMeta:
    name: str
    edm_type: str          # "Edm.String", "Edm.Decimal", etc.
    nullable: bool
    max_length: str | None
    precision: str | None
    scale: str | None
```

#### NavigationMeta

```python
@dataclass(frozen=True)
class NavigationMeta:
    name: str
    target_entity: str
    target_type: str
    collection: bool
```

#### RegistryEntry

```python
@dataclass(frozen=True)
class RegistryEntry:
    entity_name: str
    entity_set: str
    entity_type: str
    keys: tuple[str, ...]
    properties: tuple[PropertyMeta, ...]
    navigation: tuple[NavigationMeta, ...]
    sample_file: str | None
    capabilities: dict[str, bool]

    def get_property(self, name: str) -> PropertyMeta | None: ...
    def key_dict(self, **values) -> dict[str, str]: ...
    # validates all keys are provided, raises SAPValidationError if not
    def supports(self, operation: Literal["get","post","patch","delete"]) -> bool: ...
```

#### ToolRegistry

```python
class ToolRegistry:
    def __init__(self, registry_path: Path | str) -> None: ...

    @classmethod
    def from_service(
        cls,
        service_name: str,
        base_path: Path | None = None,
    ) -> "ToolRegistry": ...
    # Loads from sap_explorer/output/{service_name}/entity_registry.json
    # base_path overrideable for deployment (S3 mount, container volume, etc.)

    @classmethod
    def merged(cls, *registries: "ToolRegistry") -> "ToolRegistry": ...
    # Merges sales + purchase into one lookup for cross-domain agents

    def get(self, entity_name: str) -> RegistryEntry: ...
    # Normalises: accepts "SalesOrder", "SalesOrder_Type", "sales order", "SO"
    # Raises EntityNotFoundInRegistry if not found

    def list_entities(self) -> list[str]: ...
    def has_entity(self, entity_name: str) -> bool: ...
    def keys_for(self, entity_name: str) -> tuple[str, ...]: ...
    def fields_for(self, entity_name: str) -> list[str]: ...
    def capabilities_for(self, entity_name: str) -> dict[str, bool]: ...
```

### Dependencies
- `pathlib`, `json` (stdlib only)
- `exceptions.py`

### Future Extensibility
- `ToolRegistry.from_remote(url)` to load artifacts from S3/Azure Blob without
  changing any tool code.
- Pluggable alias file loader using `entity_aliases.json` from Explorer output.

---

## 3. query_builder.py

### Responsibilities
- Build OData V4 `$filter`, `$select`, `$expand`, `$orderby`, `$top`, `$skip`
  query parameter dicts.
- Optionally validate field names against a `RegistryEntry`.
- Never make HTTP calls. Returns `dict[str, str]` of OData query parameters.
- Immutable builder — each method returns a new instance, so LangGraph nodes
  can fork a base query without mutation side-effects.

### Public Classes

#### ODataQueryBuilder

```python
class ODataQueryBuilder:
    def __init__(self, entry: RegistryEntry | None = None) -> None: ...
    # entry is optional; when provided, field names are validated on build()

    # Selection
    def select(self, *fields: str) -> "ODataQueryBuilder": ...
    def expand(self, *nav_properties: str) -> "ODataQueryBuilder": ...

    # Comparison filters
    def filter_eq(self, field: str, value: Any) -> "ODataQueryBuilder": ...
    def filter_ne(self, field: str, value: Any) -> "ODataQueryBuilder": ...
    def filter_gt(self, field: str, value: Any) -> "ODataQueryBuilder": ...
    def filter_lt(self, field: str, value: Any) -> "ODataQueryBuilder": ...
    def filter_ge(self, field: str, value: Any) -> "ODataQueryBuilder": ...
    def filter_le(self, field: str, value: Any) -> "ODataQueryBuilder": ...
    def filter_contains(self, field: str, value: str) -> "ODataQueryBuilder": ...
    def filter_startswith(self, field: str, value: str) -> "ODataQueryBuilder": ...
    def filter_raw(self, expression: str) -> "ODataQueryBuilder": ...
    # escape hatch — no validation, passes expression through as-is

    # Logical composition
    def and_(self, *builders: "ODataQueryBuilder") -> "ODataQueryBuilder": ...
    def or_(self, *builders: "ODataQueryBuilder") -> "ODataQueryBuilder": ...

    # Ordering and paging
    def order_by(self, field: str, descending: bool = False) -> "ODataQueryBuilder": ...
    def top(self, n: int) -> "ODataQueryBuilder": ...
    def skip(self, n: int) -> "ODataQueryBuilder": ...

    # Output
    def build(self) -> dict[str, str]: ...
    # Returns {"$filter": "SoldToParty eq '1000'", "$select": "SalesOrder,SoldToParty"}
    # Raises QueryBuilderError on invalid field names when entry is provided

    def build_url_params(self) -> str: ...
    # URL-encodes build() result — useful for logging and debugging
```

### Value Encoding (internal)

| EDM Type            | Python type          | OData literal          |
|---------------------|----------------------|------------------------|
| Edm.String          | str                  | `'value'`              |
| Edm.Decimal/Double  | float / Decimal      | `1.50`                 |
| Edm.Int32/Int64     | int                  | `42`                   |
| Edm.Boolean         | bool                 | `true` / `false`       |
| Edm.Date            | datetime.date        | `2024-01-15`           |
| Edm.DateTimeOffset  | datetime.datetime    | `2024-01-15T00:00:00Z` |
| Edm.Guid            | uuid.UUID            | `guid'...'`            |

### Dependencies
- `exceptions.py` (QueryBuilderError)
- `registry.py` (RegistryEntry) — optional import, only for validation

### Future Extensibility
- `count()` for `$count=true` (analytics agents).
- `search(text)` for `$search` (SAP HANA full-text search).
- `apply(aggregation)` for OData aggregations.

---

## 4. base.py

### Responsibilities
- Own the SAP HTTP session via the existing `sap_explorer.client.SAPClient`.
- Manage the CSRF token lifecycle for POST / PATCH / DELETE transparently.
- Normalize raw SAP JSON responses into clean `SAPResponseResult` objects,
  stripping `@odata.context`, `SAP__Messages`, and metadata noise.
- Parse SAP OData error bodies and raise the correct exception subtype.
- Expose `_get`, `_post`, `_patch`, `_delete` to subclass tools only.

### Public Classes

#### SAPToolConfig

```python
@dataclass(frozen=True)
class SAPToolConfig:
    service_url: str       # full base URL: config.SERVICES["sales"]
    username: str
    password: str
    sap_client: str
    verify_ssl: bool = False
    timeout_seconds: int = 60

    @classmethod
    def from_env(cls, service_name: str) -> "SAPToolConfig": ...
    # Reads SAP_HOST, SAP_USERNAME, SAP_PASSWORD, SAP_CLIENT from environment
    # Falls back to sap_explorer.config when env vars are absent

    @classmethod
    def from_config_module(cls, service_name: str) -> "SAPToolConfig": ...
    # Reads directly from sap_explorer.config.SERVICES[service_name]
```

#### SAPResponseResult

```python
@dataclass(frozen=True)
class SAPResponseResult:
    data: dict[str, Any] | list[dict[str, Any]]
    total_count: int | None    # from @odata.count when $count=true requested
    next_link: str | None      # from @odata.nextLink for pagination
    messages: list[dict]       # SAP__Messages stripped from payload
```

#### BaseTool

```python
class BaseTool:
    def __init__(
        self,
        config: SAPToolConfig,
        registry: ToolRegistry,
    ) -> None: ...

    # Protected — for subclass use only
    def _get(
        self,
        entity_set: str,
        key: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
    ) -> SAPResponseResult: ...
    # URL: {service_url}/{EntitySet} or {service_url}/{EntitySet}(key)
    # Raises SAPNotFoundError, SAPAuthError, SAPServerError as appropriate

    def _post(
        self,
        entity_set: str,
        body: dict[str, Any],
        params: dict[str, str] | None = None,
    ) -> SAPResponseResult: ...

    def _patch(
        self,
        entity_set: str,
        key: dict[str, str],
        body: dict[str, Any],
        params: dict[str, str] | None = None,
    ) -> SAPResponseResult: ...

    def _delete(
        self,
        entity_set: str,
        key: dict[str, str],
    ) -> None: ...

    def _ensure_csrf_token(self) -> None: ...
    # Fetched lazily on first mutation; re-fetched once on 403 with
    # X-CSRF-Token: Required response header

    def _build_key_segment(self, key: dict[str, str]) -> str: ...
    # Single key:    (4500000001)
    # Composite key: (PurchaseOrder='4500000001',PurchaseOrderItem='00010')

    def _parse_error(self, response) -> SAPToolError: ...
    # Inspects status + SAP error body, maps errordetails[*].target
    # to SAPValidationError.field_errors
```

### SAP Error Body Contract

```json
{
  "error": {
    "code": "...",
    "message": "...",
    "innererror": {
      "errordetails": [
        {"code": "...", "message": "...", "target": "FieldName"}
      ]
    }
  }
}
```

`_parse_error` maps each `target` entry to `SAPValidationError.field_errors`.

### Dependencies
- `sap_explorer.client.SAPClient` — reused, not reimplemented
- `sap_explorer.config` — for `from_config_module`
- `exceptions.py`
- `registry.py`

### Future Extensibility
- `_get_pages(entity_set, params)` generator — yields pages for large result sets.
- Drop-in async replacement: swap `SAPClient` for an `httpx.AsyncClient` version
  without touching any subclass method signatures.
- Inject a `CacheProtocol` for read result caching used by memory-aware agents.

---

## 5. sales_tools.py

### Responsibilities
Expose business-level Python functions for the SAP Sales Order OData service.
Each public method is one business action. All OData URL construction, query
parameters, key segments, and auth are hidden inside `BaseTool`.

### Registry Dependency
Loads from: `sap_explorer/output/sales/entity_registry.json`

Live entities: `SalesOrder`, `SalesOrderItem`, `SalesOrderPartner`,
`SalesOrderItemPartner`, `SalesOrderPricingElement`, `SalesOrderItemPricingElement`.

### Public Classes

#### SalesOrderTool(BaseTool)

```python
class SalesOrderTool(BaseTool):

    # READ

    def list_orders(
        self,
        sold_to_party: str | None = None,
        sales_organization: str | None = None,
        order_date_from: date | None = None,
        order_date_to: date | None = None,
        status: str | None = None,
        fields: list[str] | None = None,
        top: int = 20,
        skip: int = 0,
    ) -> list[dict[str, Any]]: ...
    # GET SalesOrder with $filter built from provided arguments
    # Returns list of order dicts, trimmed to requested fields

    def get_order(
        self,
        sales_order: str,
        include_items: bool = False,
        include_partners: bool = False,
        include_pricing: bool = False,
    ) -> dict[str, Any]: ...
    # GET SalesOrder('4500000001')
    # $expand=_Item,_Partner,_PricingElement as requested
    # Raises SAPNotFoundError if order does not exist

    def get_order_items(
        self,
        sales_order: str,
        fields: list[str] | None = None,
    ) -> list[dict[str, Any]]: ...
    # GET SalesOrderItem?$filter=SalesOrder eq '...'

    def get_order_status(self, sales_order: str) -> dict[str, str]: ...
    # Returns only status fields:
    #   OverallSDProcessStatus, OverallDeliveryStatus, OverallBillingBlockStatus,
    #   TotalCreditCheckStatus, OverallSDDocumentRejectionSts

    # WRITE

    def create_order(
        self,
        order_type: str,
        sold_to_party: str,
        sales_organization: str,
        distribution_channel: str,
        division: str,
        requested_delivery_date: date | None = None,
        purchase_order_by_customer: str | None = None,
        items: list[dict[str, Any]] | None = None,
        **additional_header_fields: Any,
    ) -> dict[str, Any]: ...
    # POST SalesOrder
    # items passed as deep-insert via _Item navigation property
    # Returns created order dict including generated SalesOrder number

    def update_order(
        self,
        sales_order: str,
        **fields: Any,
    ) -> dict[str, Any]: ...
    # PATCH SalesOrder('...')
    # Accepts any field present in the SalesOrder registry entry
    # Raises SAPValidationError with field_errors if SAP rejects a field

    def block_order(
        self,
        sales_order: str,
        block_reason: str,
        block_type: Literal["delivery", "billing"] = "delivery",
    ) -> dict[str, Any]: ...
    # PATCH SalesOrder with DeliveryBlockReason or HeaderBillingBlockReason

    def reject_order(
        self,
        sales_order: str,
        rejection_reason: str,
    ) -> dict[str, Any]: ...
    # PATCH all SalesOrderItems with SalesDocumentRjcnReason

    def delete_order(self, sales_order: str) -> None: ...
    # DELETE SalesOrder('...')
    # Raises SAPConflictError if deliveries or invoices already exist
```

#### SalesOrderItemTool(BaseTool)

```python
class SalesOrderItemTool(BaseTool):

    def get_item(self, sales_order: str, sales_order_item: str) -> dict[str, Any]: ...

    def list_items(
        self,
        sales_order: str,
        product: str | None = None,
        fields: list[str] | None = None,
    ) -> list[dict[str, Any]]: ...

    def add_item(
        self,
        sales_order: str,
        product: str,
        requested_quantity: float,
        quantity_unit: str,
        **additional_fields: Any,
    ) -> dict[str, Any]: ...

    def update_item(
        self,
        sales_order: str,
        sales_order_item: str,
        **fields: Any,
    ) -> dict[str, Any]: ...

    def reject_item(
        self,
        sales_order: str,
        sales_order_item: str,
        rejection_reason: str,
    ) -> dict[str, Any]: ...

    def delete_item(self, sales_order: str, sales_order_item: str) -> None: ...
```

### Dependencies
- `base.py`, `query_builder.py`, `registry.py`, `exceptions.py`

### Future Extensibility
- `get_order_pricing_summary` for condition/pricing analytics.
- `SalesScheduleLineTool` if schedule line entity sets become available.
- All methods are synchronous today. An `AsyncSalesOrderTool` subclass only
  needs to override `BaseTool._get/_post/_patch/_delete` — no method signatures change.

---

## 6. purchase_tools.py

### Responsibilities
Business-level functions for the SAP Purchase Order OData service.
13 entity sets confirmed live. Mirrors the `sales_tools.py` pattern.

### Registry Dependency
Loads from: `sap_explorer/output/purchase/entity_registry.json`

Live entities: `PurchaseOrder`, `PurchaseOrderItem`, `PurchaseOrderScheduleLine`,
`PurchaseOrderAccountAssignment`, `PurchaseOrderNote`, `PurchaseOrderPartner`,
`PurchaseOrderSupplierAddress`, `POSubcontractingComponent`, and supporting types.

### Public Classes

#### PurchaseOrderTool(BaseTool)

```python
class PurchaseOrderTool(BaseTool):

    # READ

    def list_orders(
        self,
        supplier: str | None = None,
        company_code: str | None = None,
        purchasing_org: str | None = None,
        purchasing_group: str | None = None,
        order_date_from: date | None = None,
        order_date_to: date | None = None,
        processing_status: str | None = None,
        fields: list[str] | None = None,
        top: int = 20,
        skip: int = 0,
    ) -> list[dict[str, Any]]: ...

    def get_order(
        self,
        purchase_order: str,
        include_items: bool = False,
        include_notes: bool = False,
        include_partners: bool = False,
    ) -> dict[str, Any]: ...
    # GET PurchaseOrder('4500000001')
    # Raises SAPNotFoundError if not found

    def get_order_items(
        self,
        purchase_order: str,
        fields: list[str] | None = None,
    ) -> list[dict[str, Any]]: ...

    def get_order_status(self, purchase_order: str) -> dict[str, str]: ...
    # Returns PurchasingProcessingStatus, ReleaseIsNotCompleted,
    # PurchasingCompletenessStatus, PurgReleaseSequenceStatus

    # WRITE

    def create_order(
        self,
        order_type: str,
        supplier: str,
        company_code: str,
        purchasing_org: str,
        purchasing_group: str,
        document_currency: str,
        items: list[dict[str, Any]],
        payment_terms: str | None = None,
        **additional_header_fields: Any,
    ) -> dict[str, Any]: ...

    def update_order(self, purchase_order: str, **fields: Any) -> dict[str, Any]: ...

    def delete_order(self, purchase_order: str) -> None: ...
    # Raises SAPConflictError if goods receipts or invoices exist
```

#### PurchaseOrderItemTool(BaseTool)

```python
class PurchaseOrderItemTool(BaseTool):

    def get_item(self, purchase_order: str, purchase_order_item: str) -> dict[str, Any]: ...

    def list_items(
        self,
        purchase_order: str,
        material: str | None = None,
        plant: str | None = None,
        fields: list[str] | None = None,
    ) -> list[dict[str, Any]]: ...

    def add_item(
        self,
        purchase_order: str,
        material: str,
        plant: str,
        order_quantity: float,
        order_quantity_unit: str,
        net_price_amount: float,
        document_currency: str,
        **additional_fields: Any,
    ) -> dict[str, Any]: ...

    def update_item(
        self,
        purchase_order: str,
        purchase_order_item: str,
        **fields: Any,
    ) -> dict[str, Any]: ...

    def delete_item(self, purchase_order: str, purchase_order_item: str) -> None: ...
```

#### PurchaseOrderAccountAssignmentTool(BaseTool)

```python
class PurchaseOrderAccountAssignmentTool(BaseTool):

    def list_assignments(
        self,
        purchase_order: str,
        purchase_order_item: str,
    ) -> list[dict[str, Any]]: ...

    def set_cost_center(
        self,
        purchase_order: str,
        purchase_order_item: str,
        assignment_number: str,
        cost_center: str,
        controlling_area: str,
        gl_account: str | None = None,
        amount: float | None = None,
    ) -> dict[str, Any]: ...

    def set_wbs_element(
        self,
        purchase_order: str,
        purchase_order_item: str,
        assignment_number: str,
        wbs_element_external_id: str,
        amount: float | None = None,
    ) -> dict[str, Any]: ...
```

### Dependencies
- `base.py`, `query_builder.py`, `registry.py`, `exceptions.py`

### Future Extensibility
- `PurchaseScheduleLineTool` for delivery schedule management.
- `POSubcontractingTool` for subcontracting component workflows.
- All three tool classes share the same `BaseTool` CSRF and error-handling logic.

---

## 7. __init__.py

### Responsibilities
Control the public API surface of the package. Agents and LangGraph nodes import
only from `sap_tools` — never from submodules directly. This allows internal
module reorganisation without breaking agent code.

### Public Exports

```python
from sap_tools.registry import ToolRegistry, RegistryEntry, PropertyMeta, NavigationMeta
from sap_tools.base import BaseTool, SAPToolConfig, SAPResponseResult
from sap_tools.query_builder import ODataQueryBuilder
from sap_tools.sales_tools import SalesOrderTool, SalesOrderItemTool
from sap_tools.purchase_tools import (
    PurchaseOrderTool,
    PurchaseOrderItemTool,
    PurchaseOrderAccountAssignmentTool,
)
from sap_tools.exceptions import (
    SAPToolError,
    SAPAuthError,
    SAPNotFoundError,
    SAPValidationError,
    SAPConflictError,
    SAPServerError,
    RegistryError,
    EntityNotFoundInRegistry,
    CapabilityNotSupported,
    QueryBuilderError,
)

__all__ = [
    # registry
    "ToolRegistry", "RegistryEntry", "PropertyMeta", "NavigationMeta",
    # base
    "BaseTool", "SAPToolConfig", "SAPResponseResult",
    # query
    "ODataQueryBuilder",
    # sales
    "SalesOrderTool", "SalesOrderItemTool",
    # purchase
    "PurchaseOrderTool", "PurchaseOrderItemTool", "PurchaseOrderAccountAssignmentTool",
    # exceptions
    "SAPToolError", "SAPAuthError", "SAPNotFoundError", "SAPValidationError",
    "SAPConflictError", "SAPServerError", "RegistryError",
    "EntityNotFoundInRegistry", "CapabilityNotSupported", "QueryBuilderError",
]
```

---

## Dependency Graph

```
exceptions.py          (no internal deps)
     ↑
registry.py
     ↑
query_builder.py  ←── registry.py (optional)
     ↑
base.py  ←──────────── registry.py
                        sap_explorer.client  (reused)
                        sap_explorer.config  (reused)
     ↑
sales_tools.py  ←───── base.py, query_builder.py, registry.py, exceptions.py
purchase_tools.py ←─── base.py, query_builder.py, registry.py, exceptions.py
     ↑
__init__.py  (re-exports everything)
```

No circular imports. `exceptions.py` is a pure leaf node.

---

## LangGraph / MCP / Memory / Deployment Compatibility

### LangGraph
Each tool class is a plain Python object. Wrap any method as a LangGraph
`ToolNode` without modifying `sap_tools`:

```python
from langchain_core.tools import tool
from sap_tools import SalesOrderTool, SAPToolConfig, ToolRegistry

_config = SAPToolConfig.from_config_module("sales")
_registry = ToolRegistry.from_service("sales")
_tool = SalesOrderTool(_config, _registry)

@tool
def get_sales_order(sales_order: str) -> dict:
    """Retrieve a SAP Sales Order by number."""
    return _tool.get_order(sales_order)
```

Stable named method signatures are the LangChain tool descriptions. No changes
to `sap_tools` are needed for LangGraph adoption.

### MCP (Model Context Protocol)
Each public method maps directly to one MCP tool definition:
- `name`: e.g. `sap_sales_get_order`
- `description`: the method docstring
- `inputSchema`: derived from method signature type annotations
- `output`: the returned `dict` / `list[dict]`

A future `sap_tools/mcp_adapter.py` can introspect tool classes and auto-generate
MCP schemas from type annotations and `RegistryEntry.properties`, with no changes
to the core tool classes.

### Memory Agents
`SAPResponseResult.data` always returns clean dicts — no HTTP objects, no
`@odata.context`, no `SAP__Messages` noise. These are directly JSON-serializable
into any agent memory store (Redis, Chroma, Postgres, etc.).

### Deployment
- `SAPToolConfig.from_env()` reads credentials from environment variables,
  making the layer container-ready and Lambda-compatible.
- `ToolRegistry.from_service(base_path=...)` accepts an overrideable path,
  so registry files can be mounted from EFS, S3, or baked into a container image.
- No global state: every `BaseTool` instance owns its own HTTP session.

---

## Usage Preview

```python
from sap_tools import (
    SalesOrderTool, PurchaseOrderTool,
    SAPToolConfig, ToolRegistry,
    SAPNotFoundError, SAPValidationError,
)

# --- Sales ---
sales_config = SAPToolConfig.from_config_module("sales")
sales_registry = ToolRegistry.from_service("sales")
so_tool = SalesOrderTool(sales_config, sales_registry)

try:
    order = so_tool.get_order("4500000001", include_items=True)
except SAPNotFoundError:
    order = None

open_orders = so_tool.list_orders(
    sold_to_party="1000",
    order_date_from=date(2025, 1, 1),
    top=50,
)

new_order = so_tool.create_order(
    order_type="TA",
    sold_to_party="1000",
    sales_organization="1000",
    distribution_channel="10",
    division="00",
    items=[{"Product": "FG126", "RequestedQuantity": 5, "OrderQuantitySAPUnit": "EA"}],
)

# --- Purchase ---
po_config = SAPToolConfig.from_config_module("purchase")
po_registry = ToolRegistry.from_service("purchase")
po_tool = PurchaseOrderTool(po_config, po_registry)

try:
    po = po_tool.get_order("4500000002", include_items=True)
except SAPNotFoundError:
    po = None

# --- Cross-domain merged registry (for multi-domain agents) ---
from sap_tools import ToolRegistry
merged = ToolRegistry.merged(
    ToolRegistry.from_service("sales"),
    ToolRegistry.from_service("purchase"),
)
```

---

## Implementation Order (recommended)

When approved, implement one file at a time in this sequence:

1. `exceptions.py` — no deps, unblocks everything else
2. `registry.py` — unblocks base and tools
3. `query_builder.py` — can be built and tested in isolation
4. `base.py` — depends on 1 + 2 + sap_explorer.client
5. `sales_tools.py` — depends on 1-4
6. `purchase_tools.py` — depends on 1-4
7. `__init__.py` — wire up exports, verify import graph

---
---

# Part II — Future-Proof Extension: Self-Describing Tools

> This section extends the approved architecture without modifying anything above.
> No existing class, method, or dependency is changed. Only additions.

---

## Motivation: Why Self-Describing Tools

The original architecture exposes business methods (`get_order`, `list_orders`, etc.)
that are excellent for direct Python consumption. However, routing those methods to
the right tool at runtime requires one of two bad patterns:

- **Hardcoded routing**: `if intent == "get_sales_order": return so_tool.get_order(...)`
  — brittle, doesn't scale past a handful of tools.
- **Convention-based magic**: introspecting method names at runtime — fragile and
  invisible to static analysis.

The self-describing tool pattern solves this by embedding the tool's identity,
capabilities, parameters, and examples inside the tool object itself. A Supervisor
Agent, LangGraph router, or MCP adapter can then discover and dispatch tools
entirely through data — no hardcoded routing, no provider-specific glue.

---

## Updated Module Tree

```
sap_tools/
├── __init__.py              Public package surface  (extended)
├── base.py                  BaseTool — HTTP/auth layer  (unchanged)
├── query_builder.py         ODataQueryBuilder  (unchanged)
├── registry.py              ToolRegistry — OData schema  (unchanged)
├── exceptions.py            Domain exceptions  (unchanged)
├── tool_metadata.py         ToolMetadata, ParameterSpec  ← NEW
├── base_business_tool.py    BaseBusinessTool (abstract)  ← NEW
├── tool_catalog.py          ToolCatalog — discovery registry  ← NEW
├── sales_tools.py           SalesOrderTool, SalesOrderItemTool  (extended)
└── purchase_tools.py        PurchaseOrderTool, ...  (extended)
```

Three new modules. Zero modifications to existing modules.

---

## Extension 1 — tool_metadata.py

### Why it exists

Every business tool must be able to answer: *"What are you? What can you do?
What inputs do you need? What do you return?"* — purely from data, without
running any code. This is required by:

- **Supervisor Agents**: choose which tool to invoke based on a user intent string.
- **LangGraph**: build tool nodes and schema-validate inputs before dispatch.
- **MCP**: generate `tools/list` response entries from live tool objects.
- **Documentation generators**: produce API docs without touching SAP.
- **LLM function-calling**: all major providers (OpenAI, Gemini, Claude, Groq)
  consume a JSON schema describing the tool before calling it.

### Responsibilities
- Define `ParameterSpec` — typed description of one input or output parameter.
- Define `ToolMetadata` — complete self-description of one business operation.
- Provide `to_openai_function()`, `to_mcp_tool()`, `to_langchain_tool_schema()`
  — format adapters that convert a single `ToolMetadata` to each framework's
  required shape. These adapters live here so the business tools themselves
  have zero provider-specific code.

### Public Classes

#### ParameterSpec

```python
@dataclass(frozen=True)
class ParameterSpec:
    name: str
    python_type: str          # "str", "int", "float", "date", "list[str]", etc.
    description: str
    required: bool
    default: Any              # None means no default
    allowed_values: tuple[str, ...] = ()   # enum constraint, empty = unrestricted
    example: Any = None
```

#### ToolMetadata

```python
@dataclass(frozen=True)
class ToolMetadata:
    # Identity
    name: str
    # Unique snake_case identifier.
    # Convention: sap_{domain}_{operation}
    # Examples: sap_sales_get_order, sap_purchase_list_orders

    display_name: str
    # Human-readable label shown in UIs and agent traces.

    description: str
    # One or two sentences an LLM uses to decide whether this tool
    # is the right one to call. Must be precise and unambiguous.

    # Classification
    entity: str
    # Primary SAP entity this tool operates on.
    # Examples: "SalesOrder", "PurchaseOrder", "PurchaseOrderItem"

    domain: str
    # Business domain.  Examples: "sales", "purchase", "finance"

    tags: tuple[str, ...]
    # Free-form tags for discovery.
    # Examples: ("read", "order", "customer"), ("write", "purchase", "supplier")

    version: str
    # Semantic version of this tool definition.  Start at "1.0.0".

    # Capability flags
    supports_read: bool
    supports_create: bool
    supports_update: bool
    supports_delete: bool

    # Parameters
    required_parameters: tuple[ParameterSpec, ...]
    optional_parameters: tuple[ParameterSpec, ...]

    # Output description
    output_description: str
    # Describes what the tool returns in plain English.
    # Example: "List of SalesOrder dicts with header fields."

    # Usage examples — used by LLM few-shot prompting and docs
    examples: tuple[dict[str, Any], ...]
    # Each example is {"input": {...}, "output_summary": "..."}

    # Format adapters — pure data transformations, no I/O
    def to_openai_function(self) -> dict[str, Any]: ...
    # Returns OpenAI/Groq/OpenRouter function-calling schema:
    # {"name": ..., "description": ..., "parameters": {"type": "object", "properties": {...}}}

    def to_gemini_function(self) -> dict[str, Any]: ...
    # Returns Gemini FunctionDeclaration-compatible dict.
    # Structure is similar to OpenAI but field names differ slightly.

    def to_claude_tool(self) -> dict[str, Any]: ...
    # Returns Anthropic tool_use schema:
    # {"name": ..., "description": ..., "input_schema": {...}}

    def to_mcp_tool(self) -> dict[str, Any]: ...
    # Returns MCP tools/list entry:
    # {"name": ..., "description": ..., "inputSchema": {"type": "object", ...}}

    def to_langchain_tool_schema(self) -> dict[str, Any]: ...
    # Returns a LangChain StructuredTool-compatible args_schema dict.

    def to_dict(self) -> dict[str, Any]: ...
    # Returns fully serializable dict — for logging, caching, and API responses.
```

### Design Notes

- All `to_*` methods are pure functions. They take `self` and return a dict.
  No network calls, no imports of OpenAI/Anthropic/Google SDKs.
- The LLM SDKs are intentionally **not** imported here. The caller (an adapter
  layer) passes the dict to the SDK. This keeps `sap_tools` provider-agnostic.
- `examples` field feeds LLM few-shot prompting and is also used to generate
  integration test fixtures — one source of truth.
- `version` follows semver. Changing a `required_parameter` name is a major bump.
  Adding an `optional_parameter` is a minor bump.

### Dependencies
- stdlib only: `dataclasses`, `typing`, `json`
- Zero imports from `sap_tools.*`

---

## Extension 2 — base_business_tool.py

### Why it exists

`BaseTool` (in `base.py`) is the **HTTP transport layer** — it manages sessions,
CSRF tokens, and response normalization. It has no concept of "what business
operation is being performed."

`BaseBusinessTool` is the **semantic layer** — it declares what the tool is,
what operations it supports, validates inputs, and provides a single
`execute()` entry point. This separation means:

- The HTTP layer can be swapped (sync → async, requests → httpx) without
  touching business tool logic.
- The semantic layer can be tested with a mock HTTP layer.
- A Supervisor Agent calls `tool.execute(operation, **params)` uniformly across
  all 50+ future tools, with no knowledge of their internal structure.

### Responsibilities
- Declare the abstract contract that every business tool must fulfill.
- Force every subclass to implement `metadata` and `execute()`.
- Provide `validate()` as a pre-flight check agents can call without side effects.
- Provide `available_operations()` so agents can inspect capabilities at runtime.

### Public Classes

#### ToolExecutionRequest

```python
@dataclass(frozen=True)
class ToolExecutionRequest:
    operation: str
    # The operation to perform.
    # Must match one of the tool's supported operations.
    # Examples: "list", "get", "create", "update", "delete",
    #           "get_status", "block", "reject"

    parameters: dict[str, Any]
    # Flat dict of all inputs.
    # The tool is responsible for extracting what it needs.

    request_id: str | None = None
    # Optional correlation ID for tracing in LangGraph / distributed systems.

    caller: str | None = None
    # Optional identifier of the calling agent node (for audit logs).
```

#### ToolExecutionResult

```python
@dataclass(frozen=True)
class ToolExecutionResult:
    success: bool
    operation: str
    data: dict[str, Any] | list[dict[str, Any]] | None
    # The business payload. None on delete or error.

    error: str | None
    # Human-readable error description. None on success.

    error_code: str | None
    # Machine-readable error code. None on success.
    # Examples: "NOT_FOUND", "VALIDATION_ERROR", "AUTH_ERROR", "CONFLICT"

    field_errors: dict[str, str] | None
    # Per-field validation errors from SAP. None unless error_code == "VALIDATION_ERROR".

    request_id: str | None
    # Echoed from ToolExecutionRequest for correlation.

    metadata_snapshot: dict[str, Any] | None = None
    # Optional: snapshot of ToolMetadata.to_dict() at call time.
    # Useful for agent memory and audit trails.

    def to_dict(self) -> dict[str, Any]: ...
    # Fully serializable. Safe to store in agent memory or return via MCP.
```

#### BaseBusinessTool (abstract)

```python
from abc import ABC, abstractmethod

class BaseBusinessTool(BaseTool, ABC):
    """
    Abstract base for all SAP business tools.

    Inherits HTTP transport from BaseTool.
    Adds: metadata contract, execute() dispatch, validate(), available_operations().

    Every concrete business tool (SalesOrderTool, PurchaseOrderTool, etc.)
    must inherit from BaseBusinessTool, not BaseTool directly.
    """

    # --- ABSTRACT CONTRACT ---

    @property
    @abstractmethod
    def metadata(self) -> ToolMetadata: ...
    # Returns the tool's complete self-description.
    # Must be a constant — same object on every call.
    # Concrete tools define this as a class-level cached property.

    @abstractmethod
    def execute(self, request: ToolExecutionRequest) -> ToolExecutionResult: ...
    # Primary entry point for all agent and MCP dispatch.
    #
    # Internally, execute() inspects request.operation and delegates to the
    # appropriate business method (list_orders, get_order, create_order, etc.)
    # Business methods remain public — they can still be called directly
    # by Python code that knows the tool type.
    #
    # execute() catches all SAPToolError subclasses and converts them to
    # ToolExecutionResult(success=False, error_code=...) so callers never
    # need to handle SAP-specific exceptions.

    # --- CONCRETE METHODS (provided by BaseBusinessTool) ---

    def validate(self, request: ToolExecutionRequest) -> list[str]: ...
    # Pre-flight validation. Returns a list of error strings.
    # Empty list means the request is valid.
    # Does NOT make HTTP calls.
    # Checks:
    #   1. operation is in available_operations()
    #   2. all required_parameters for that operation are present in request.parameters
    #   3. parameter types are coercible to declared python_type
    # Agents call this before execute() to give user-friendly feedback.

    def available_operations(self) -> list[str]: ...
    # Returns the list of valid operation strings for this tool.
    # Derived from metadata: if supports_read → ["list", "get", "get_status"]
    # if supports_create → ["create"], etc.
    # Concrete tools may override to add domain-specific operations
    # ("block", "reject", "approve").

    def describe(self) -> dict[str, Any]: ...
    # Returns metadata.to_dict() plus available_operations().
    # Used by ToolCatalog and Supervisor Agent for tool selection.

    def supports(self, operation: str) -> bool: ...
    # Convenience check: operation in available_operations()
```

### Relationship Between BaseTool and BaseBusinessTool

```
BaseTool                        (base.py — HTTP transport)
  _get(), _post(), _patch(), _delete()
  _ensure_csrf_token(), _build_key_segment(), _parse_error()
      ↑
BaseBusinessTool               (base_business_tool.py — semantic layer)
  metadata (abstract property)
  execute() (abstract)
  validate(), available_operations(), describe(), supports()
      ↑
SalesOrderTool                 (sales_tools.py)
  metadata → ToolMetadata(name="sap_sales_order", ...)
  execute() → dispatches to list_orders / get_order / create_order / ...
  list_orders(), get_order(), create_order(), ...  ← still public
      ↑
PurchaseOrderTool              (purchase_tools.py)
  metadata → ToolMetadata(name="sap_purchase_order", ...)
  execute() → dispatches to list_orders / get_order / create_order / ...
```

### execute() Dispatch Pattern

```
execute(ToolExecutionRequest(operation="get", parameters={"sales_order": "4500000001"}))
    │
    ├── validate(request)  → [] (empty = OK)
    │
    ├── dispatch map:
    │     "list"       → self.list_orders(**params)
    │     "get"        → self.get_order(**params)
    │     "create"     → self.create_order(**params)
    │     "update"     → self.update_order(**params)
    │     "delete"     → self.delete_order(**params)
    │     "get_status" → self.get_order_status(**params)
    │     "block"      → self.block_order(**params)      ← sales-specific
    │     "reject"     → self.reject_order(**params)     ← sales-specific
    │
    └── wraps SAPToolError → ToolExecutionResult(success=False, ...)
        wraps success      → ToolExecutionResult(success=True, data=...)
```

Business methods remain callable directly. `execute()` is an additional entry
point — not a replacement.

### Dependencies
- `base.py` (BaseTool) — via inheritance
- `tool_metadata.py` (ToolMetadata, ParameterSpec, ToolExecutionRequest, ToolExecutionResult)
- `exceptions.py` (SAPToolError and subtypes — for conversion in execute())

---

## Extension 3 — tool_catalog.py

### Why it exists

As tools grow from 5 to 50+, a Supervisor Agent needs to answer questions like:
- "Which tool handles PurchaseOrder?"
- "Which tools support create operations?"
- "Give me all tools tagged 'finance'."

Without a catalog, the agent either hardcodes answers (brittle) or introspects
all loaded modules (fragile). The `ToolCatalog` is a live, queryable index of
all registered `BaseBusinessTool` instances.

This is **distinct** from `ToolRegistry` in `registry.py`, which is an OData
schema registry (what fields does SalesOrder have?). `ToolCatalog` is a
business capability registry (what can my agents do?).

### Responsibilities
- Accept tool registration at startup.
- Provide typed discovery APIs: find by name, entity, tag, domain, capability.
- Return `ToolMetadata` for inspection without instantiating a full tool.
- Support auto-registration via a decorator.
- Generate the full MCP `tools/list` payload from registered tools.
- Generate the full LangGraph tool node list from registered tools.
- Generate the OpenAI / Gemini / Claude function schemas from registered tools.

### Public Classes

#### ToolCatalog

```python
class ToolCatalog:
    def __init__(self) -> None: ...

    # --- Registration ---

    def register(self, tool: BaseBusinessTool) -> None: ...
    # Registers a live tool instance.
    # Raises ValueError if tool.metadata.name already registered.

    def register_all(self, *tools: BaseBusinessTool) -> None: ...
    # Convenience batch registration.

    # --- Retrieval ---

    def get(self, name: str) -> BaseBusinessTool: ...
    # Exact match on metadata.name.
    # Raises ToolNotFoundError if not registered.

    def get_metadata(self, name: str) -> ToolMetadata: ...
    # Returns metadata without the tool instance.

    # --- Discovery ---

    def find_by_name(self, name: str) -> BaseBusinessTool | None: ...
    # Fuzzy: returns first tool whose name contains the query.

    def find_by_entity(self, entity: str) -> list[BaseBusinessTool]: ...
    # Returns all tools whose metadata.entity matches.
    # Case-insensitive. "salesorder" matches "SalesOrder".

    def find_by_tag(self, tag: str) -> list[BaseBusinessTool]: ...
    # Returns all tools that include the tag.

    def find_by_domain(self, domain: str) -> list[BaseBusinessTool]: ...
    # Returns all tools in a domain ("sales", "purchase", "finance").

    def find_capable(
        self,
        read: bool = False,
        create: bool = False,
        update: bool = False,
        delete: bool = False,
    ) -> list[BaseBusinessTool]: ...
    # Returns tools matching ALL specified capability flags.

    def list_tools(self) -> list[ToolMetadata]: ...
    # Returns metadata for all registered tools, sorted by name.

    def list_entities(self) -> list[str]: ...
    # Returns sorted list of unique entity names across all tools.

    def list_domains(self) -> list[str]: ...
    # Returns sorted list of unique domain names.

    def list_tags(self) -> list[str]: ...
    # Returns sorted, deduplicated list of all tags across all tools.

    # --- Framework Export ---

    def to_mcp_tools_list(self) -> list[dict[str, Any]]: ...
    # Returns full MCP tools/list payload.
    # Each entry: tool.metadata.to_mcp_tool()

    def to_openai_functions(self) -> list[dict[str, Any]]: ...
    # Returns list of OpenAI function-calling schemas.

    def to_gemini_functions(self) -> list[dict[str, Any]]: ...
    # Returns list of Gemini FunctionDeclaration dicts.

    def to_claude_tools(self) -> list[dict[str, Any]]: ...
    # Returns list of Anthropic tool_use schemas.

    def to_catalog_dict(self) -> dict[str, Any]: ...
    # Returns fully serializable catalog snapshot.
    # Useful for caching, admin APIs, and debug endpoints.

    # --- Execution ---

    def execute(
        self,
        tool_name: str,
        operation: str,
        parameters: dict[str, Any],
        request_id: str | None = None,
        caller: str | None = None,
    ) -> ToolExecutionResult: ...
    # Looks up tool by name and calls tool.execute(ToolExecutionRequest(...)).
    # This is the Supervisor Agent's single call point.
    # Raises ToolNotFoundError if tool_name is not registered.

    def validate(
        self,
        tool_name: str,
        operation: str,
        parameters: dict[str, Any],
    ) -> list[str]: ...
    # Pre-flight validation via tool.validate().
    # Returns list of error strings, empty = valid.
```

#### ToolNotFoundError

```python
class ToolNotFoundError(RegistryError):
    """Raised when a tool name is not found in the ToolCatalog."""
    tool_name: str
```

Added to `exceptions.py` hierarchy under `RegistryError`.

#### `@register_tool` decorator

```python
def register_tool(catalog: ToolCatalog):
    """Class decorator that auto-registers a BaseBusinessTool subclass."""
    def decorator(cls: type[BaseBusinessTool]) -> type[BaseBusinessTool]:
        ...
    return decorator
```

Usage example (no implementation required now):
```python
@register_tool(catalog)
class SalesOrderTool(BaseBusinessTool):
    ...
```

### Design Notes
- `ToolCatalog` holds live instances, not classes. Instantiation (with config
  and registry) happens at application startup, outside the catalog.
- A single global `ToolCatalog` instance is recommended but not enforced.
  Multiple catalogs can coexist (e.g. one per SAP landscape).
- `execute()` on the catalog is the **single call point** for Supervisor Agents.
  The agent never needs to import a tool class or know which module it lives in.

### Dependencies
- `base_business_tool.py` (BaseBusinessTool)
- `tool_metadata.py` (ToolMetadata, ToolExecutionRequest, ToolExecutionResult)
- `exceptions.py` (ToolNotFoundError — new addition)

---

---

## Extension 4 — How Business Tools Change (sales_tools.py / purchase_tools.py)

Existing business tools gain three additions. Nothing is removed or renamed.

### Change 1: Inherit from BaseBusinessTool instead of BaseTool

```python
# Before (approved architecture)
class SalesOrderTool(BaseTool):
    ...

# After (extended architecture)
class SalesOrderTool(BaseBusinessTool):
    ...
```

`BaseBusinessTool` inherits `BaseTool`, so all `_get`, `_post`, `_patch`,
`_delete` methods remain available. Zero behaviour change for existing callers.

### Change 2: Implement the metadata property

Each tool defines its own `ToolMetadata` constant. Example shape only
(not final field values — those are set during implementation):

```python
class SalesOrderTool(BaseBusinessTool):

    @property
    def metadata(self) -> ToolMetadata:
        return ToolMetadata(
            name="sap_sales_order",
            display_name="SAP Sales Order",
            description=(
                "Manage SAP Sales Orders. Supports listing, retrieving, "
                "creating, updating, blocking, rejecting, and deleting orders."
            ),
            entity="SalesOrder",
            domain="sales",
            tags=("sales", "order", "customer", "sd"),
            version="1.0.0",
            supports_read=True,
            supports_create=True,
            supports_update=True,
            supports_delete=True,
            required_parameters=(
                # populated per operation during implementation
            ),
            optional_parameters=(
                # populated per operation during implementation
            ),
            output_description="SalesOrder dict or list of SalesOrder dicts.",
            examples=(
                {
                    "input": {"operation": "get", "sales_order": "4500000001"},
                    "output_summary": "Returns SalesOrder header with status fields.",
                },
            ),
        )
```

### Change 3: Implement execute()

```python
class SalesOrderTool(BaseBusinessTool):

    _OPERATION_MAP: dict[str, str] = {
        "list":       "list_orders",
        "get":        "get_order",
        "get_status": "get_order_status",
        "get_items":  "get_order_items",
        "create":     "create_order",
        "update":     "update_order",
        "delete":     "delete_order",
        "block":      "block_order",
        "reject":     "reject_order",
    }

    def execute(self, request: ToolExecutionRequest) -> ToolExecutionResult:
        errors = self.validate(request)
        if errors:
            return ToolExecutionResult(
                success=False,
                operation=request.operation,
                data=None,
                error="; ".join(errors),
                error_code="VALIDATION_ERROR",
                field_errors=None,
                request_id=request.request_id,
            )
        method_name = self._OPERATION_MAP.get(request.operation)
        method = getattr(self, method_name)
        try:
            result = method(**request.parameters)
            return ToolExecutionResult(
                success=True,
                operation=request.operation,
                data=result,
                error=None,
                error_code=None,
                field_errors=None,
                request_id=request.request_id,
            )
        except SAPNotFoundError as e:
            return ToolExecutionResult(success=False, ..., error_code="NOT_FOUND", ...)
        except SAPValidationError as e:
            return ToolExecutionResult(success=False, ..., error_code="VALIDATION_ERROR",
                                       field_errors=e.field_errors, ...)
        except SAPConflictError as e:
            return ToolExecutionResult(success=False, ..., error_code="CONFLICT", ...)
        except SAPToolError as e:
            return ToolExecutionResult(success=False, ..., error_code="SAP_ERROR", ...)
```

This pattern is identical for every business tool. The only differences are
`_OPERATION_MAP` and the `metadata` property.

---

## Full Class Diagram

```
                    ┌─────────────────────────────┐
                    │         BaseTool             │
                    │  (base.py)                   │
                    │                              │
                    │  + config: SAPToolConfig     │
                    │  + registry: ToolRegistry    │
                    │                              │
                    │  # _get()                    │
                    │  # _post()                   │
                    │  # _patch()                  │
                    │  # _delete()                 │
                    │  # _ensure_csrf_token()      │
                    │  # _build_key_segment()      │
                    │  # _parse_error()            │
                    └──────────────┬──────────────┘
                                   │ inherits
                    ┌──────────────▼──────────────┐
                    │     BaseBusinessTool         │
                    │  (base_business_tool.py)     │
                    │  <<abstract>>                │
                    │                              │
                    │  @property metadata()  [abs] │
                    │  execute()             [abs] │
                    │                              │
                    │  validate()                  │
                    │  available_operations()      │
                    │  describe()                  │
                    │  supports()                  │
                    └──────┬──────────────┬────────┘
                           │              │
           ┌───────────────▼──┐      ┌────▼─────────────────┐
           │  SalesOrderTool  │      │  PurchaseOrderTool    │
           │  (sales_tools)   │      │  (purchase_tools)     │
           │                  │      │                        │
           │  metadata →      │      │  metadata →            │
           │  ToolMetadata(   │      │  ToolMetadata(         │
           │   name=          │      │   name=                │
           │   "sap_sales_    │      │   "sap_purchase_       │
           │    order")       │      │    order")             │
           │                  │      │                        │
           │  execute()       │      │  execute()             │
           │  list_orders()   │      │  list_orders()         │
           │  get_order()     │      │  get_order()           │
           │  create_order()  │      │  create_order()        │
           │  update_order()  │      │  update_order()        │
           │  delete_order()  │      │  delete_order()        │
           │  block_order()   │      │  get_order_status()    │
           │  reject_order()  │      │                        │
           └──────────────────┘      └────────────────────────┘

                    ┌──────────────────────────────┐
                    │        ToolMetadata           │
                    │  (tool_metadata.py)           │
                    │                              │
                    │  name, display_name           │
                    │  description, entity          │
                    │  domain, tags, version        │
                    │  supports_read/create/        │
                    │    update/delete              │
                    │  required_parameters          │
                    │  optional_parameters          │
                    │  output_description           │
                    │  examples                     │
                    │                              │
                    │  to_openai_function()         │
                    │  to_gemini_function()         │
                    │  to_claude_tool()             │
                    │  to_mcp_tool()                │
                    │  to_langchain_tool_schema()   │
                    │  to_dict()                    │
                    └──────────────────────────────┘

                    ┌──────────────────────────────┐
                    │        ToolCatalog            │
                    │  (tool_catalog.py)            │
                    │                              │
                    │  _tools: dict[str, BBTool]   │
                    │                              │
                    │  register()                  │
                    │  get()                        │
                    │  find_by_name()              │
                    │  find_by_entity()            │
                    │  find_by_tag()               │
                    │  find_by_domain()            │
                    │  find_capable()              │
                    │  list_tools()                │
                    │  list_entities()             │
                    │  list_domains()              │
                    │  list_tags()                 │
                    │  to_mcp_tools_list()         │
                    │  to_openai_functions()       │
                    │  to_gemini_functions()       │
                    │  to_claude_tools()           │
                    │  execute()                   │
                    │  validate()                  │
                    └──────────────────────────────┘

                    ┌──────────────────────────────┐
                    │     ToolExecutionRequest      │
                    │                              │
                    │  operation: str              │
                    │  parameters: dict            │
                    │  request_id: str | None      │
                    │  caller: str | None          │
                    └──────────────────────────────┘

                    ┌──────────────────────────────┐
                    │     ToolExecutionResult       │
                    │                              │
                    │  success: bool               │
                    │  operation: str              │
                    │  data: dict | list | None    │
                    │  error: str | None           │
                    │  error_code: str | None      │
                    │  field_errors: dict | None   │
                    │  request_id: str | None      │
                    │  metadata_snapshot: dict|None│
                    │                              │
                    │  to_dict()                   │
                    └──────────────────────────────┘
```

---

## Updated Dependency Graph

```
exceptions.py          (no internal deps)
     ↑
registry.py            (stdlib + exceptions.py)
     ↑
query_builder.py       (exceptions.py, registry.py optional)
     ↑
tool_metadata.py       (stdlib only)           ← NEW (no internal deps)
     ↑
base.py                (registry.py, exceptions.py, sap_explorer.client)
     ↑
base_business_tool.py  (base.py, tool_metadata.py, exceptions.py) ← NEW
     ↑
sales_tools.py         (base_business_tool.py, query_builder.py, registry.py)
purchase_tools.py      (base_business_tool.py, query_builder.py, registry.py)
     ↑
tool_catalog.py        (base_business_tool.py, tool_metadata.py, exceptions.py) ← NEW
     ↑
__init__.py            (re-exports all public symbols)
```

`tool_metadata.py` is a second leaf node alongside `exceptions.py`.
No new circular dependencies are introduced.

---

---

## Interaction Diagrams

### Diagram 1 — Supervisor Agent dispatches to SalesOrderTool via ToolCatalog

```
Supervisor Agent
      │
      │  1. catalog.find_by_entity("SalesOrder")
      │     → [SalesOrderTool, SalesOrderItemTool]
      │
      │  2. catalog.validate(
      │         tool_name="sap_sales_order",
      │         operation="get",
      │         parameters={"sales_order": "4500000001"}
      │     )
      │     → []  (empty = valid)
      │
      │  3. catalog.execute(
      │         tool_name="sap_sales_order",
      │         operation="get",
      │         parameters={"sales_order": "4500000001"},
      │         request_id="req-001",
      │         caller="supervisor_node"
      │     )
      │
      ▼
ToolCatalog
      │
      │  looks up "sap_sales_order" → SalesOrderTool instance
      │
      │  builds ToolExecutionRequest(
      │      operation="get",
      │      parameters={"sales_order": "4500000001"},
      │      request_id="req-001",
      │      caller="supervisor_node"
      │  )
      │
      │  calls tool.execute(request)
      │
      ▼
SalesOrderTool.execute()
      │
      │  validate(request) → []
      │  dispatch "get" → self.get_order(sales_order="4500000001")
      │
      ▼
SalesOrderTool.get_order()
      │
      │  builds ODataQueryBuilder params
      │  calls self._get("SalesOrder", key={"SalesOrder": "4500000001"})
      │
      ▼
BaseTool._get()
      │
      │  SAPClient.get(service_path, "SalesOrder('4500000001')", ...)
      │  normalizes response → SAPResponseResult
      │
      ▼
SalesOrderTool.execute()
      │
      │  wraps SAPResponseResult.data →
      │  ToolExecutionResult(success=True, data={...}, request_id="req-001")
      │
      ▼
ToolCatalog → Supervisor Agent
      │
      │  result.success == True
      │  result.data == {"SalesOrder": "4500000001", "SoldToParty": "1000", ...}
```

---

### Diagram 2 — LangGraph Node using ToolCatalog

```
LangGraph Graph
      │
      ├── supervisor_node
      │       │ reads state["user_intent"]
      │       │ calls catalog.list_tools() → picks sap_sales_order
      │       │ writes state["selected_tool"] = "sap_sales_order"
      │       │ writes state["operation"]    = "list"
      │       │ writes state["parameters"]   = {"sold_to_party": "1000"}
      │       │
      ├── execution_node
      │       │ reads state["selected_tool"], state["operation"], state["parameters"]
      │       │ result = catalog.execute(...)
      │       │ writes state["tool_result"] = result.to_dict()
      │       │
      ├── memory_node
      │       │ reads state["tool_result"]
      │       │ stores result.data in agent memory (Redis/Chroma/Postgres)
      │       │
      └── response_node
              │ formats result.data for final LLM response
```

The graph nodes never import `SalesOrderTool` or any tool class directly.
They interact exclusively with `ToolCatalog.execute()`.

---

### Diagram 3 — MCP Server generating tools/list

```
MCP Server startup
      │
      │  catalog = ToolCatalog()
      │  catalog.register_all(
      │      SalesOrderTool(sales_config, sales_registry),
      │      SalesOrderItemTool(sales_config, sales_registry),
      │      PurchaseOrderTool(po_config, po_registry),
      │      PurchaseOrderItemTool(po_config, po_registry),
      │      PurchaseOrderAccountAssignmentTool(po_config, po_registry),
      │  )
      │
MCP Client sends: {"method": "tools/list"}
      │
MCP Server handles:
      │  return catalog.to_mcp_tools_list()
      │  → [
      │      {"name": "sap_sales_order",    "description": "...", "inputSchema": {...}},
      │      {"name": "sap_sales_order_item","description": "...", "inputSchema": {...}},
      │      {"name": "sap_purchase_order", "description": "...", "inputSchema": {...}},
      │      ...
      │    ]
      │
MCP Client sends: {"method": "tools/call", "params": {"name": "sap_sales_order",
                   "arguments": {"operation": "get", "sales_order": "4500000001"}}}
      │
MCP Server handles:
      │  result = catalog.execute(
      │      tool_name="sap_sales_order",
      │      operation="get",
      │      parameters={"sales_order": "4500000001"}
      │  )
      │  return {"content": [{"type": "text", "text": json.dumps(result.to_dict())}]}
```

The MCP server has no knowledge of SAP, OData, or any specific tool class.
It only knows `ToolCatalog`.

---

### Diagram 4 — LLM Function Calling (provider-agnostic)

```
# Same flow for OpenAI, Gemini, Claude, Groq, OpenRouter

tools_payload = catalog.to_openai_functions()   # or to_gemini_functions() / to_claude_tools()
# → list of function schemas derived from ToolMetadata

llm_response = llm_client.chat(
    messages=[{"role": "user", "content": "Get sales order 4500000001"}],
    tools=tools_payload,
)

# LLM returns a tool call:
# {"name": "sap_sales_order", "arguments": {"operation": "get", "sales_order": "4500000001"}}

tool_name = llm_response.tool_call.name
arguments = llm_response.tool_call.arguments

result = catalog.execute(tool_name, arguments["operation"], arguments)
# → ToolExecutionResult(success=True, data={...})

# Feed result back to LLM
llm_client.chat(messages=[..., {"role": "tool", "content": json.dumps(result.to_dict())}])
```

`to_openai_functions()`, `to_gemini_functions()`, `to_claude_tools()` produce
different JSON shapes but all derive from the same `ToolMetadata` source.
Switching LLM providers requires changing one line (`catalog.to_X_functions()`),
not the tools themselves.

---

## Updated __init__.py Exports

```python
# Existing exports — unchanged
from sap_tools.registry import ToolRegistry, RegistryEntry, PropertyMeta, NavigationMeta
from sap_tools.base import BaseTool, SAPToolConfig, SAPResponseResult
from sap_tools.query_builder import ODataQueryBuilder
from sap_tools.sales_tools import SalesOrderTool, SalesOrderItemTool
from sap_tools.purchase_tools import (
    PurchaseOrderTool,
    PurchaseOrderItemTool,
    PurchaseOrderAccountAssignmentTool,
)
from sap_tools.exceptions import (
    SAPToolError, SAPAuthError, SAPNotFoundError, SAPValidationError,
    SAPConflictError, SAPServerError, RegistryError,
    EntityNotFoundInRegistry, CapabilityNotSupported, QueryBuilderError,
)

# New exports — extension only
from sap_tools.tool_metadata import (
    ToolMetadata,
    ParameterSpec,
    ToolExecutionRequest,
    ToolExecutionResult,
)
from sap_tools.base_business_tool import BaseBusinessTool
from sap_tools.tool_catalog import ToolCatalog
from sap_tools.exceptions import ToolNotFoundError   # new exception

__all__ = [
    # --- existing ---
    "ToolRegistry", "RegistryEntry", "PropertyMeta", "NavigationMeta",
    "BaseTool", "SAPToolConfig", "SAPResponseResult",
    "ODataQueryBuilder",
    "SalesOrderTool", "SalesOrderItemTool",
    "PurchaseOrderTool", "PurchaseOrderItemTool", "PurchaseOrderAccountAssignmentTool",
    "SAPToolError", "SAPAuthError", "SAPNotFoundError", "SAPValidationError",
    "SAPConflictError", "SAPServerError", "RegistryError",
    "EntityNotFoundInRegistry", "CapabilityNotSupported", "QueryBuilderError",
    # --- new ---
    "ToolMetadata", "ParameterSpec", "ToolExecutionRequest", "ToolExecutionResult",
    "BaseBusinessTool",
    "ToolCatalog",
    "ToolNotFoundError",
]
```

---

## Updated Implementation Order

```
Phase 1 — Foundation (no changes from approved order)
  1. exceptions.py          add ToolNotFoundError at the end
  2. registry.py            unchanged
  3. query_builder.py       unchanged
  4. tool_metadata.py       NEW — stdlib only, no deps

Phase 2 — Base layer
  5. base.py                unchanged
  6. base_business_tool.py  NEW — inherits base.py, uses tool_metadata.py

Phase 3 — Business tools (extended but not changed in interface)
  7. sales_tools.py         add metadata property + execute()
  8. purchase_tools.py      add metadata property + execute()

Phase 4 — Catalog
  9. tool_catalog.py        NEW — depends on 6, 4, 1

Phase 5 — Package surface
 10. __init__.py            add new exports
```

---

## Why This Architecture Scales to 50+ SAP Business Tools

### The problem it solves

Adding a 51st SAP tool to a hardcoded routing system means editing a central
dispatch file, updating the LLM function schema list, updating the MCP
tools/list handler, and updating the LangGraph node selection logic — in four
separate places, with four opportunities for inconsistency.

With this architecture, adding a 51st tool requires:

1. Create a new file (e.g. `finance_tools.py`).
2. Define a class that inherits `BaseBusinessTool`.
3. Implement `metadata` and `execute()`.
4. Call `catalog.register(FinancialDocumentTool(...))` at startup.

That is all. No other file changes. The Supervisor Agent, LangGraph graph,
MCP server, and all LLM adapters pick up the new tool automatically through
the catalog.

### Specific scaling evidence

| Concern | How it scales |
|---|---|
| Routing to the right tool | `catalog.execute(tool_name, ...)` — the name comes from LLM tool call or agent intent matching |
| Adding a new SAP domain | New `*_tools.py` file. Register at startup. Zero other changes. |
| Supporting a new LLM provider | Add `to_newllm_functions()` on `ToolMetadata`. All 50+ tools automatically supported. |
| MCP tools/list growing | `catalog.to_mcp_tools_list()` — iterates all registered tools dynamically |
| Agent memory serialization | `ToolExecutionResult.to_dict()` — all tools return the same structure |
| Input validation before SAP calls | `catalog.validate()` — uniform pre-flight check across all tools |
| Documentation generation | Iterate `catalog.list_tools()`, call `metadata.to_dict()` on each |
| Integration test fixtures | `metadata.examples` field — one source of truth per tool |
| Multi-LLM support | `ToolMetadata.to_openai_function()` / `to_gemini_function()` / `to_claude_tool()` |
| Cross-domain discovery | `catalog.find_by_tag("finance")` returns all finance tools regardless of file |
| Versioning | `metadata.version` — bump on breaking changes, agents can reject stale schemas |

### What would require a redesign

Nothing in this architecture requires redesign to reach 50+ tools. The only
practical limit is operational (how many SAP OData services are configured)
rather than architectural. The design has been intentionally kept free of:

- Hardcoded tool counts or name lists
- Hardcoded operation strings outside the tool's own `_OPERATION_MAP`
- Provider-specific imports inside tool classes
- Global mutable state (the catalog is injected, not a singleton import)

### Conclusion

The architecture supports 50+ tools without redesign because:

- **Registration is open-ended**: `catalog.register()` accepts any
  `BaseBusinessTool` subclass without modifying the catalog itself.
- **Discovery is data-driven**: Agents query the catalog at runtime;
  no agent code references specific tool classes or operation names.
- **Formats are generated, not maintained**: LLM schemas, MCP payloads,
  and documentation are all derived from `ToolMetadata` at call time.
- **Failures are uniform**: Every tool failure produces the same
  `ToolExecutionResult` shape regardless of which SAP entity failed.
- **The transport layer is isolated**: Moving from sync to async, or from
  OData V4 to GraphQL, or from on-premise to cloud SAP, only affects
  `BaseTool` — zero changes to `BaseBusinessTool`, `ToolMetadata`,
  `ToolCatalog`, or any concrete business tool.
