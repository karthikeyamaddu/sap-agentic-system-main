"""
sap_tools
=========
Enterprise SAP OData Tool Layer — public SDK surface.

Import everything from here.  Never import internal sub-modules directly.

Example
-------
::

    from sap_tools import (
        SalesOrderTool, PurchaseOrderTool,
        SAPToolConfig, Registry,
        SAPNotFoundError, SAPValidationError,
    )

    config   = SAPToolConfig.from_config_module("sales")
    registry = Registry.from_service("sales")
    tool     = SalesOrderTool(config, registry)

    order = tool.get_order("4500000001", include_items=True)
"""

__version__ = "1.0.0"

# ---------------------------------------------------------------------------
# Exceptions  (leaf — no internal dependencies)
# ---------------------------------------------------------------------------

from sap_tools.exceptions import (
    SAPToolError,
    SAPConnectionError,
    SAPAuthenticationError,
    SAPAuthorizationError,
    SAPAuthError,                  # alias for SAPAuthenticationError
    SAPValidationError,
    SAPNotFoundError,
    SAPConflictError,
    SAPTimeoutError,
    SAPRateLimitError,
    SAPServerError,
    SAPSerializationError,
    SAPConfigurationError,
    SAPUnexpectedError,
    RegistryError,
    EntityNotFoundInRegistry,
    CapabilityNotSupported,
    QueryBuilderError,
    exception_from_status,
)

# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

from sap_tools.registry import (
    PropertyMeta,
    NavigationMeta,
    RegistryEntry,
    Registry,
)

# ---------------------------------------------------------------------------
# Query builder
# ---------------------------------------------------------------------------

from sap_tools.query_builder import (
    FilterOperator,
    FilterCondition,
    OrderBy,
    Query,
    QueryBuilder,
)

# ---------------------------------------------------------------------------
# Base tool
# ---------------------------------------------------------------------------

from sap_tools.base import (
    SAPToolConfig,
    SAPResponseResult,
    BaseTool,
)

# ---------------------------------------------------------------------------
# Sales tools
# ---------------------------------------------------------------------------

from sap_tools.sales_tools import (
    ToolMetadata,
    SalesOrderTool,
    SalesOrderItemTool,
)

# ---------------------------------------------------------------------------
# Purchase tools
# ---------------------------------------------------------------------------

from sap_tools.purchase_tools import (
    PurchaseOrderTool,
    PurchaseOrderItemTool,
)

# ---------------------------------------------------------------------------
# __all__ — the complete public surface
# ---------------------------------------------------------------------------

__all__: list[str] = [
    # version
    "__version__",

    # exceptions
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

    # registry
    "PropertyMeta",
    "NavigationMeta",
    "RegistryEntry",
    "Registry",

    # query builder
    "FilterOperator",
    "FilterCondition",
    "OrderBy",
    "Query",
    "QueryBuilder",

    # base
    "SAPToolConfig",
    "SAPResponseResult",
    "BaseTool",

    # sales
    "ToolMetadata",
    "SalesOrderTool",
    "SalesOrderItemTool",

    # purchase
    "PurchaseOrderTool",
    "PurchaseOrderItemTool",
]
