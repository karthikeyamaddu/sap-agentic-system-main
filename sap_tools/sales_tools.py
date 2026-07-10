
"""
sap_tools/sales_tools.py
========================
Business-level SAP Sales Order tool classes.

These classes contain ONLY business logic. All HTTP communication,
CSRF token management, URL construction, and error mapping are
handled by BaseTool. Business tools must never touch SAPClient.

Classes
-------
ToolMetadata     — frozen dataclass describing a tool's identity/capabilities
SalesOrderTool   — full CRUD + status/block/reject for SalesOrder entity
SalesOrderItemTool — full CRUD for SalesOrderItem entity

Dependency position::

    base.py
      ↑
    sales_tools.py   ← YOU ARE HERE
      ↑
    __init__.py
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from sap_tools.base import BaseTool, SAPToolConfig
from sap_tools.exceptions import SAPValidationError
from sap_tools.query_builder import QueryBuilder
from sap_tools.registry import Registry

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Status fields exposed by get_order_status()
# ---------------------------------------------------------------------------

_ORDER_STATUS_FIELDS: tuple[str, ...] = (
    "OverallSDProcessStatus",
    "OverallDeliveryBlockStatus",
    "OverallBillingBlockStatus",
    "OverallDeliveryStatus",
    "TotalCreditCheckStatus",
    "OverallSDDocumentRejectionSts",
    "TotalBlockStatus",
    "SalesDocApprovalStatus",
    "SalesOrderDownPaymentStatus",
    "OverallOrdReltdBillgStatus",
)


# ---------------------------------------------------------------------------
# ToolMetadata
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ToolMetadata:
    """Self-describing metadata for a SAP business tool.

    Used by Supervisor Agents, MCP adapters, and LangGraph routers to
    discover what a tool does, which operations it supports, and how to
    call it — without inspecting source code.

    Attributes
    ----------
    name:
        Short machine-readable identifier, e.g. ``"sales_order_tool"``.
    description:
        Human-readable summary of what this tool does.
    entity:
        Primary SAP OData entity-set name, e.g. ``"SalesOrder"``.
    supported_operations:
        Tuple of operation names this tool exposes, e.g.
        ``("get_order", "list_orders", "create_order", ...)``.
    tags:
        Free-text tags for discovery, e.g. ``("sales", "order", "SD")``.
    examples:
        Tuple of usage examples as plain strings.
    capabilities:
        Dict mapping each supported SAP capability to a bool, e.g.
        ``{"get": True, "post": True, "patch": True, "delete": True}``.
    """

    name: str
    description: str
    entity: str
    supported_operations: tuple[str, ...]
    tags: tuple[str, ...]
    examples: tuple[str, ...]
    capabilities: dict[str, bool]


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _validate_payload_fields(
    payload: dict[str, Any],
    entity_name: str,
    registry: Registry,
) -> None:
    """Reject any key in *payload* that is not a known OData property.

    Parameters
    ----------
    payload:
        The dict that will be sent to SAP as the request body.
    entity_name:
        Entity name to look up in the registry (any alias accepted).
    registry:
        The loaded :class:`~sap_tools.registry.Registry` instance.

    Raises
    ------
    SAPValidationError
        When one or more keys in *payload* are not valid properties of
        the entity.  ``field_errors`` contains every bad field name.
    """
    entry = registry.get_entity(entity_name)
    known = entry.property_names()
    bad: dict[str, str] = {
        k: f"Field '{k}' does not exist on entity '{entry.entity_name}'"
        for k in payload
        if k not in known
    }
    if bad:
        raise SAPValidationError(
            f"Payload contains {len(bad)} unknown field(s) for entity "
            f"'{entry.entity_set}': {sorted(bad.keys())}",
            field_errors=bad,
        )


def _strip_sap_messages(data: dict[str, Any]) -> dict[str, Any]:
    """Return *data* without the ``SAP__Messages`` key."""
    return {k: v for k, v in data.items() if k != "SAP__Messages"}


# ---------------------------------------------------------------------------
# SalesOrderTool
# ---------------------------------------------------------------------------

class SalesOrderTool(BaseTool):
    """Business-level tool for SAP Sales Order operations.

    Supports the ``SalesOrder`` entity set and related entities
    (``SalesOrderItem``, ``SalesOrderPartner``, ``SalesOrderPricingElement``).

    All reads use ``QueryBuilder`` for type-safe OData query construction.
    All writes validate payload fields against the registry before sending.
    No HTTP, URL, or OData string logic lives in this class.

    Parameters
    ----------
    config:
        :class:`~sap_tools.base.SAPToolConfig` with SAP credentials and
        the sales service URL.
    registry:
        Loaded :class:`~sap_tools.registry.Registry` for the sales service.

    Examples
    --------
    Typical construction::

        config   = SAPToolConfig.from_config_module("sales")
        registry = Registry.from_service("sales")
        tool     = SalesOrderTool(config, registry)

    Quick-start via factory::

        tool = SalesOrderTool.create()
    """

    # ------------------------------------------------------------------
    # Metadata
    # ------------------------------------------------------------------

    @property
    def metadata(self) -> ToolMetadata:
        """Return self-describing metadata for routing and discovery."""
        return ToolMetadata(
            name="sales_order_tool",
            description=(
                "Manages SAP Sales Orders (SD module). "
                "Supports listing, retrieval, creation, update, block, "
                "reject, and deletion of sales orders and their items, "
                "partners, and pricing elements."
            ),
            entity="SalesOrder",
            supported_operations=(
                "get_order",
                "list_orders",
                "count_orders",
                "search_orders",
                "create_order",
                "update_order",
                "delete_order",
                "get_order_status",
                "block_order",
                "reject_order",
                "get_items",
                "get_partners",
                "get_pricing",
            ),
            tags=("sales", "order", "SD", "SalesOrder", "SAP"),
            examples=(
                "get_order('4500000001')",
                "list_orders(sold_to_party='1000', top=20)",
                "list_orders(order_by='TotalNetAmount', descending=True, top=10)",
                "count_orders()",
                "search_orders(query='urgent')",
                "create_order(order_type='TA', sold_to_party='1000', "
                "sales_organization='1000', distribution_channel='10', division='00')",
                "update_order('4500000001', PurchaseOrderByCustomer='PO-99')",
                "block_order('4500000001', block_reason='01', block_type='delivery')",
                "reject_order('4500000001', rejection_reason='02')",
                "delete_order('4500000001')",
                "get_items('4500000001')",
                "get_partners('4500000001')",
                "get_pricing('4500000001')",
            ),
            capabilities={
                "get": True,
                "post": True,
                "patch": True,
                "delete": True,
            },
        )

    # ------------------------------------------------------------------
    # Factory
    # ------------------------------------------------------------------

    @classmethod
    def create(
        cls,
        service_name: str = "sales",
        config: SAPToolConfig | None = None,
    ) -> "SalesOrderTool":
        """Convenience factory that loads config and registry automatically.

        Parameters
        ----------
        service_name:
            Key in ``sap_explorer.config.SERVICES``. Default ``"sales"``.
        config:
            Optional explicit config; if ``None`` reads from
            ``sap_explorer.config``.

        Returns
        -------
        SalesOrderTool
        """
        cfg = config or SAPToolConfig.from_config_module(service_name)
        reg = Registry.from_service(service_name)
        return cls(cfg, reg)

    # ------------------------------------------------------------------
    # READ — SalesOrder
    # ------------------------------------------------------------------

    def get_order(
        self,
        sales_order: str,
        include_items: bool = False,
        include_partners: bool = False,
        include_pricing: bool = False,
    ) -> dict[str, Any]:
        """Retrieve a single Sales Order by its document number.

        Parameters
        ----------
        sales_order:
            The SAP Sales Order number, e.g. ``"4500000001"``.
        include_items:
            When ``True``, expands the ``_Item`` navigation property.
        include_partners:
            When ``True``, expands ``_Partner``.
        include_pricing:
            When ``True``, expands ``_PricingElement``.

        Returns
        -------
        dict[str, Any]
            Clean order dict.  Navigation expansions are nested under
            their property name when requested.

        Raises
        ------
        SAPNotFoundError
            When the order does not exist.
        SAPAuthenticationError / SAPAuthorizationError
            On credential / permission problems.
        """
        logger.info("get_order: sales_order=%s", sales_order)
        entry = self._registry.get_entity("SalesOrder")
        builder = QueryBuilder(entry)

        nav_props: list[str] = []
        if include_items:
            nav_props.append("_Item")
        if include_partners:
            nav_props.append("_Partner")
        if include_pricing:
            nav_props.append("_PricingElement")

        if nav_props:
            builder.expand(*nav_props)

        query = builder.build()
        result = self._do_get(
            "SalesOrder",
            key={"SalesOrder": sales_order},
            query=query if nav_props else None,
        )
        data = result.data or {}
        return _strip_sap_messages(data) if isinstance(data, dict) else data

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
        order_by: str | None = None,
        descending: bool = False,
    ) -> list[dict[str, Any]]:
        """List Sales Orders with optional filtering.

        All parameters are optional.  Combine them to narrow results.

        Parameters
        ----------
        sold_to_party:
            Filter by ``SoldToParty`` (sold-to customer number).
        sales_organization:
            Filter by ``SalesOrganization``.
        order_date_from:
            Lower bound on ``SalesOrderDate`` (inclusive).
        order_date_to:
            Upper bound on ``SalesOrderDate`` (inclusive).
        status:
            Filter by ``OverallSDProcessStatus``.
        fields:
            Restrict returned properties (``$select``).  When ``None``
            all properties are returned.
        top:
            Maximum number of records.  Defaults to 20.
        skip:
            Number of records to skip for pagination.  Defaults to 0.
        order_by:
            Optional OData property name for sorting, e.g. ``"SalesOrderDate"``
            or ``"TotalNetAmount"``.
        descending:
            Sort descending when ``True``. Defaults to ascending.

        Returns
        -------
        list[dict[str, Any]]
            List of order dicts.
        """
        logger.info(
            "list_orders: sold_to_party=%s org=%s top=%d skip=%d",
            sold_to_party, sales_organization, top, skip,
        )
        entry = self._registry.get_entity("SalesOrder")
        builder = QueryBuilder(entry)

        if sold_to_party:
            builder.filter_eq("SoldToParty", sold_to_party)
        if sales_organization:
            builder.filter_eq("SalesOrganization", sales_organization)
        if order_date_from:
            builder.filter_ge("SalesOrderDate", order_date_from)
        if order_date_to:
            builder.filter_le("SalesOrderDate", order_date_to)
        if status:
            builder.filter_eq("OverallSDProcessStatus", status)
        if fields:
            builder.select(*fields)
        if order_by:
            builder.order_by(order_by, descending=descending)

        builder.top(top).skip(skip)
        query = builder.build()

        result = self._do_get("SalesOrder", query=query)
        rows = result.data or []
        return [_strip_sap_messages(r) if isinstance(r, dict) else r for r in rows]

    def count_orders(
        self,
        sold_to_party: str | None = None,
        sales_organization: str | None = None,
        order_date_from: date | None = None,
        order_date_to: date | None = None,
        status: str | None = None,
    ) -> int:
        """Count Sales Orders with optional filtering."""
        logger.info(
            "count_orders: sold_to_party=%s org=%s",
            sold_to_party,
            sales_organization,
        )
        entry = self._registry.get_entity("SalesOrder")
        builder = QueryBuilder(entry)

        if sold_to_party:
            builder.filter_eq("SoldToParty", sold_to_party)
        if sales_organization:
            builder.filter_eq("SalesOrganization", sales_organization)
        if order_date_from:
            builder.filter_ge("SalesOrderDate", order_date_from)
        if order_date_to:
            builder.filter_le("SalesOrderDate", order_date_to)
        if status:
            builder.filter_eq("OverallSDProcessStatus", status)

        return self._do_count("SalesOrder", query=builder.build())

    def search_orders(
        self,
        query: str,
        fields: list[str] | None = None,
        top: int = 20,
        skip: int = 0,
        order_by: str | None = None,
        descending: bool = False,
    ) -> list[dict[str, Any]]:
        """Free-text search across Sales Orders using ``$search``.

        Parameters
        ----------
        query:
            Search expression, e.g. ``"urgent"`` or ``"bicycle OR bike"``.
        fields:
            Restrict returned properties.
        top:
            Max results.
        skip:
            Pagination offset.
        order_by:
            Optional OData property name for sorting.
        descending:
            Sort descending when ``True``.

        Returns
        -------
        list[dict[str, Any]]
        """
        logger.info("search_orders: query=%r top=%d", query, top)
        entry = self._registry.get_entity("SalesOrder")
        builder = QueryBuilder(entry)
        builder.search(query)
        if fields:
            builder.select(*fields)
        if order_by:
            builder.order_by(order_by, descending=descending)
        builder.top(top).skip(skip)

        result = self._do_get("SalesOrder", query=builder.build())
        rows = result.data or []
        return [_strip_sap_messages(r) if isinstance(r, dict) else r for r in rows]

    def get_order_status(self, sales_order: str) -> dict[str, str]:
        """Return only the status fields of a Sales Order.

        Parameters
        ----------
        sales_order:
            SAP Sales Order number.

        Returns
        -------
        dict[str, str]
            Mapping of status field name → value for the ten status
            fields tracked by SAP SD.

        Raises
        ------
        SAPNotFoundError
            When the order does not exist.
        """
        logger.info("get_order_status: sales_order=%s", sales_order)
        entry = self._registry.get_entity("SalesOrder")
        # Select only status fields that actually exist on the entity
        existing = set(entry.property_names())
        status_fields = [f for f in _ORDER_STATUS_FIELDS if f in existing]

        builder = QueryBuilder(entry)
        builder.select(*status_fields)

        result = self._do_get(
            "SalesOrder",
            key={"SalesOrder": sales_order},
            query=builder.build(),
        )
        data = result.data or {}
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if k in _ORDER_STATUS_FIELDS}
        return {}

    def get_items(
        self,
        sales_order: str,
        fields: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Return all items for a Sales Order.

        Parameters
        ----------
        sales_order:
            SAP Sales Order number.
        fields:
            Restrict returned item properties.

        Returns
        -------
        list[dict[str, Any]]
        """
        logger.info("get_items: sales_order=%s", sales_order)
        entry = self._registry.get_entity("SalesOrderItem")
        builder = QueryBuilder(entry)
        builder.filter_eq("SalesOrder", sales_order)
        if fields:
            builder.select(*fields)

        result = self._do_get("SalesOrderItem", query=builder.build())
        rows = result.data or []
        return [_strip_sap_messages(r) if isinstance(r, dict) else r for r in rows]

    def get_partners(self, sales_order: str) -> list[dict[str, Any]]:
        """Return all header-level partners for a Sales Order.

        Parameters
        ----------
        sales_order:
            SAP Sales Order number.

        Returns
        -------
        list[dict[str, Any]]
        """
        logger.info("get_partners: sales_order=%s", sales_order)
        entry = self._registry.get_entity("SalesOrderPartner")
        builder = QueryBuilder(entry)
        builder.filter_eq("SalesOrder", sales_order)

        result = self._do_get("SalesOrderPartner", query=builder.build())
        rows = result.data or []
        return [_strip_sap_messages(r) if isinstance(r, dict) else r for r in rows]

    def get_pricing(self, sales_order: str) -> list[dict[str, Any]]:
        """Return all header-level pricing elements for a Sales Order.

        Parameters
        ----------
        sales_order:
            SAP Sales Order number.

        Returns
        -------
        list[dict[str, Any]]
        """
        logger.info("get_pricing: sales_order=%s", sales_order)
        entry = self._registry.get_entity("SalesOrderPricingElement")
        builder = QueryBuilder(entry)
        builder.filter_eq("SalesOrder", sales_order)

        result = self._do_get("SalesOrderPricingElement", query=builder.build())
        rows = result.data or []
        return [_strip_sap_messages(r) if isinstance(r, dict) else r for r in rows]


    # ------------------------------------------------------------------
    # WRITE — SalesOrder
    # ------------------------------------------------------------------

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
    ) -> dict[str, Any]:
        """Create a new Sales Order.

        Parameters
        ----------
        order_type:
            SAP order type code, e.g. ``"TA"`` (standard order).
        sold_to_party:
            Sold-to customer number.
        sales_organization:
            Sales organisation key.
        distribution_channel:
            Distribution channel key.
        division:
            Division key.
        requested_delivery_date:
            Optional requested delivery date.
        purchase_order_by_customer:
            Optional customer purchase order reference.
        items:
            Optional list of item dicts for deep-insert via ``_Item``.
            Each dict should contain at minimum ``Product`` and
            ``RequestedQuantity``.
        **additional_header_fields:
            Any other valid ``SalesOrder`` header fields.  Unknown fields
            are rejected before the request is sent.

        Returns
        -------
        dict[str, Any]
            Created order dict including the generated ``SalesOrder`` key.

        Raises
        ------
        SAPValidationError
            When unknown fields are supplied or SAP rejects the payload.
        """
        logger.info(
            "create_order: type=%s sold_to=%s org=%s",
            order_type, sold_to_party, sales_organization,
        )
        payload: dict[str, Any] = {
            "SalesOrderType": order_type,
            "SoldToParty": sold_to_party,
            "SalesOrganization": sales_organization,
            "DistributionChannel": distribution_channel,
            "OrganizationDivision": division,
        }
        if requested_delivery_date is not None:
            payload["RequestedDeliveryDate"] = requested_delivery_date.isoformat()
        if purchase_order_by_customer is not None:
            payload["PurchaseOrderByCustomer"] = purchase_order_by_customer

        # Merge additional header fields — validate before touching the wire
        payload.update(additional_header_fields)
        _validate_payload_fields(payload, "SalesOrder", self._registry)

        # Deep-insert items via navigation property
        if items:
            payload["_Item"] = items

        result = self._do_post("SalesOrder", payload=payload)
        data = result.data or {}
        return _strip_sap_messages(data) if isinstance(data, dict) else data

    def update_order(
        self,
        sales_order: str,
        **fields: Any,
    ) -> dict[str, Any]:
        """Update header fields of an existing Sales Order.

        Parameters
        ----------
        sales_order:
            SAP Sales Order number.
        **fields:
            Header fields to update.  All keys are validated against the
            registry before the PATCH is sent.

        Returns
        -------
        dict[str, Any]
            Updated order dict.

        Raises
        ------
        SAPValidationError
            When unknown fields are supplied.
        SAPNotFoundError
            When the order does not exist.
        """
        logger.info("update_order: sales_order=%s fields=%s", sales_order, list(fields))
        if not fields:
            raise SAPValidationError(
                "update_order() requires at least one field to update.",
                field_errors={"fields": "No fields provided"},
            )
        _validate_payload_fields(fields, "SalesOrder", self._registry)

        result = self._do_patch(
            "SalesOrder",
            key={"SalesOrder": sales_order},
            payload=dict(fields),
        )
        data = result.data or {}
        return _strip_sap_messages(data) if isinstance(data, dict) else data

    def block_order(
        self,
        sales_order: str,
        block_reason: str,
        block_type: Literal["delivery", "billing"] = "delivery",
    ) -> dict[str, Any]:
        """Block a Sales Order for delivery or billing.

        Parameters
        ----------
        sales_order:
            SAP Sales Order number.
        block_reason:
            SAP block reason code (e.g. ``"01"``).
        block_type:
            ``"delivery"`` sets ``DeliveryBlockReason``;
            ``"billing"`` sets ``HeaderBillingBlockReason``.

        Returns
        -------
        dict[str, Any]
            Updated order dict.

        Raises
        ------
        SAPValidationError
            When an invalid ``block_type`` is supplied.
        """
        logger.info(
            "block_order: sales_order=%s reason=%s type=%s",
            sales_order, block_reason, block_type,
        )
        field_map = {
            "delivery": "DeliveryBlockReason",
            "billing": "HeaderBillingBlockReason",
        }
        if block_type not in field_map:
            raise SAPValidationError(
                f"block_type must be 'delivery' or 'billing', got {block_type!r}.",
                field_errors={"block_type": f"Invalid value: {block_type!r}"},
            )
        payload = {field_map[block_type]: block_reason}
        result = self._do_patch(
            "SalesOrder",
            key={"SalesOrder": sales_order},
            payload=payload,
        )
        data = result.data or {}
        return _strip_sap_messages(data) if isinstance(data, dict) else data

    def reject_order(
        self,
        sales_order: str,
        rejection_reason: str,
    ) -> list[dict[str, Any]]:
        """Reject all items of a Sales Order by setting the rejection reason.

        Fetches all items first, then PATCHes each one individually with
        ``SalesDocumentRjcnReason``.

        Parameters
        ----------
        sales_order:
            SAP Sales Order number.
        rejection_reason:
            SAP rejection reason code (e.g. ``"02"``).

        Returns
        -------
        list[dict[str, Any]]
            List of updated item dicts.

        Raises
        ------
        SAPNotFoundError
            When the order does not exist.
        """
        logger.info(
            "reject_order: sales_order=%s reason=%s", sales_order, rejection_reason
        )
        items = self.get_items(sales_order, fields=["SalesOrder", "SalesOrderItem"])
        updated: list[dict[str, Any]] = []
        for item in items:
            item_no = item.get("SalesOrderItem", "")
            res = self._do_patch(
                "SalesOrderItem",
                key={
                    "SalesOrder": sales_order,
                    "SalesOrderItem": item_no,
                },
                payload={"SalesDocumentRjcnReason": rejection_reason},
            )
            data = res.data or {}
            updated.append(_strip_sap_messages(data) if isinstance(data, dict) else data)
        return updated

    def delete_order(self, sales_order: str) -> None:
        """Delete a Sales Order.

        Parameters
        ----------
        sales_order:
            SAP Sales Order number.

        Raises
        ------
        SAPNotFoundError
            When the order does not exist.
        SAPConflictError
            When deliveries or invoices already exist for the order.
        """
        logger.info("delete_order: sales_order=%s", sales_order)
        self._do_delete("SalesOrder", key={"SalesOrder": sales_order})


    # ------------------------------------------------------------------
    # execute() — explicit dispatch for agent routing
    # ------------------------------------------------------------------

    def execute(self, operation: str, **kwargs: Any) -> Any:
        """Dispatch to a named operation by string.

        Designed for Supervisor Agents and MCP adapters that receive an
        operation name at runtime.  Uses explicit ``if/elif`` dispatch —
        no ``eval()``, no ``getattr`` magic.

        Parameters
        ----------
        operation:
            One of the names in ``metadata.supported_operations``.
        **kwargs:
            Arguments forwarded to the target method.

        Returns
        -------
        Any
            Whatever the target method returns.

        Raises
        ------
        SAPValidationError
            When *operation* is not a supported operation name.

        Examples
        --------
        ::

            result = tool.execute("get_order", sales_order="4500000001")
            result = tool.execute("list_orders", sold_to_party="1000", top=5)
        """
        logger.debug("execute: operation=%r kwargs=%s", operation, list(kwargs))

        if operation == "get_order":
            return self.get_order(**kwargs)
        if operation == "list_orders":
            return self.list_orders(**kwargs)
        if operation == "count_orders":
            return self.count_orders(**kwargs)
        if operation == "search_orders":
            return self.search_orders(**kwargs)
        if operation == "create_order":
            return self.create_order(**kwargs)
        if operation == "update_order":
            return self.update_order(**kwargs)
        if operation == "delete_order":
            return self.delete_order(**kwargs)
        if operation == "get_order_status":
            return self.get_order_status(**kwargs)
        if operation == "block_order":
            return self.block_order(**kwargs)
        if operation == "reject_order":
            return self.reject_order(**kwargs)
        if operation == "get_items":
            return self.get_items(**kwargs)
        if operation == "get_partners":
            return self.get_partners(**kwargs)
        if operation == "get_pricing":
            return self.get_pricing(**kwargs)

        supported = self.metadata.supported_operations
        raise SAPValidationError(
            f"Unknown operation '{operation}' for SalesOrderTool. "
            f"Supported: {supported}",
            field_errors={"operation": f"'{operation}' is not supported"},
        )

    # ------------------------------------------------------------------
    # Dunder
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        return (
            f"SalesOrderTool(service={self._config.service_url!r}, "
            f"entities={len(self._registry)})"
        )


# ---------------------------------------------------------------------------
# SalesOrderItemTool
# ---------------------------------------------------------------------------

class SalesOrderItemTool(BaseTool):
    """Business-level tool for SAP Sales Order Item operations.

    Targets the ``SalesOrderItem`` entity set.

    Parameters
    ----------
    config:
        :class:`~sap_tools.base.SAPToolConfig` for the sales service.
    registry:
        Loaded :class:`~sap_tools.registry.Registry` for the sales service.
    """

    @property
    def metadata(self) -> ToolMetadata:
        """Return self-describing metadata."""
        return ToolMetadata(
            name="sales_order_item_tool",
            description=(
                "Manages line items within SAP Sales Orders. "
                "Supports listing, retrieval, creation, update, "
                "rejection, and deletion of individual order items."
            ),
            entity="SalesOrderItem",
            supported_operations=(
                "get_item",
                "list_items",
                "add_item",
                "update_item",
                "reject_item",
                "delete_item",
            ),
            tags=("sales", "order", "item", "SalesOrderItem", "SAP"),
            examples=(
                "get_item('4500000001', '000010')",
                "list_items('4500000001', product='FG126')",
                "add_item('4500000001', product='FG126', requested_quantity=5.0, "
                "quantity_unit='EA')",
                "update_item('4500000001', '000010', RequestedQuantity=10.0)",
                "reject_item('4500000001', '000010', rejection_reason='02')",
                "delete_item('4500000001', '000010')",
            ),
            capabilities={
                "get": True,
                "post": True,
                "patch": True,
                "delete": True,
            },
        )

    @classmethod
    def create(
        cls,
        service_name: str = "sales",
        config: SAPToolConfig | None = None,
    ) -> "SalesOrderItemTool":
        """Convenience factory."""
        cfg = config or SAPToolConfig.from_config_module(service_name)
        reg = Registry.from_service(service_name)
        return cls(cfg, reg)

    # ------------------------------------------------------------------
    # READ
    # ------------------------------------------------------------------

    def get_item(
        self,
        sales_order: str,
        sales_order_item: str,
    ) -> dict[str, Any]:
        """Retrieve a single Sales Order item.

        Parameters
        ----------
        sales_order:
            SAP Sales Order number.
        sales_order_item:
            Item number, e.g. ``"000010"``.

        Returns
        -------
        dict[str, Any]

        Raises
        ------
        SAPNotFoundError
        """
        logger.info("get_item: %s / %s", sales_order, sales_order_item)
        result = self._do_get(
            "SalesOrderItem",
            key={
                "SalesOrder": sales_order,
                "SalesOrderItem": sales_order_item,
            },
        )
        data = result.data or {}
        return _strip_sap_messages(data) if isinstance(data, dict) else data

    def list_items(
        self,
        sales_order: str,
        product: str | None = None,
        fields: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """List items for a Sales Order with optional product filter.

        Parameters
        ----------
        sales_order:
            SAP Sales Order number.
        product:
            Optional product / material number filter.
        fields:
            Restrict returned properties.

        Returns
        -------
        list[dict[str, Any]]
        """
        logger.info("list_items: sales_order=%s product=%s", sales_order, product)
        entry = self._registry.get_entity("SalesOrderItem")
        builder = QueryBuilder(entry)
        builder.filter_eq("SalesOrder", sales_order)
        if product:
            builder.filter_eq("Product", product)
        if fields:
            builder.select(*fields)

        result = self._do_get("SalesOrderItem", query=builder.build())
        rows = result.data or []
        return [_strip_sap_messages(r) if isinstance(r, dict) else r for r in rows]

    # ------------------------------------------------------------------
    # WRITE
    # ------------------------------------------------------------------

    def add_item(
        self,
        sales_order: str,
        product: str,
        requested_quantity: float,
        quantity_unit: str,
        **additional_fields: Any,
    ) -> dict[str, Any]:
        """Add a new item to an existing Sales Order.

        Parameters
        ----------
        sales_order:
            SAP Sales Order number.
        product:
            SAP product / material number.
        requested_quantity:
            Requested quantity.
        quantity_unit:
            SAP unit of measure code, e.g. ``"EA"``.
        **additional_fields:
            Any other valid ``SalesOrderItem`` fields.

        Returns
        -------
        dict[str, Any]
            Created item dict.

        Raises
        ------
        SAPValidationError
            On unknown fields or SAP rejection.
        """
        logger.info(
            "add_item: sales_order=%s product=%s qty=%s",
            sales_order, product, requested_quantity,
        )
        payload: dict[str, Any] = {
            "SalesOrder": sales_order,
            "Product": product,
            "RequestedQuantity": requested_quantity,
            "RequestedQuantitySAPUnit": quantity_unit,
        }
        payload.update(additional_fields)
        _validate_payload_fields(payload, "SalesOrderItem", self._registry)

        result = self._do_post("SalesOrderItem", payload=payload)
        data = result.data or {}
        return _strip_sap_messages(data) if isinstance(data, dict) else data

    def update_item(
        self,
        sales_order: str,
        sales_order_item: str,
        **fields: Any,
    ) -> dict[str, Any]:
        """Update fields of a Sales Order item.

        Parameters
        ----------
        sales_order:
            SAP Sales Order number.
        sales_order_item:
            Item number.
        **fields:
            Fields to update; all validated against the registry.

        Returns
        -------
        dict[str, Any]

        Raises
        ------
        SAPValidationError
            On unknown fields.
        SAPNotFoundError
            When the item does not exist.
        """
        logger.info(
            "update_item: %s / %s fields=%s",
            sales_order, sales_order_item, list(fields),
        )
        if not fields:
            raise SAPValidationError(
                "update_item() requires at least one field to update.",
                field_errors={"fields": "No fields provided"},
            )
        _validate_payload_fields(fields, "SalesOrderItem", self._registry)

        result = self._do_patch(
            "SalesOrderItem",
            key={
                "SalesOrder": sales_order,
                "SalesOrderItem": sales_order_item,
            },
            payload=dict(fields),
        )
        data = result.data or {}
        return _strip_sap_messages(data) if isinstance(data, dict) else data

    def reject_item(
        self,
        sales_order: str,
        sales_order_item: str,
        rejection_reason: str,
    ) -> dict[str, Any]:
        """Set the rejection reason on a single Sales Order item.

        Parameters
        ----------
        sales_order:
            SAP Sales Order number.
        sales_order_item:
            Item number.
        rejection_reason:
            SAP rejection reason code.

        Returns
        -------
        dict[str, Any]
            Updated item dict.
        """
        logger.info(
            "reject_item: %s / %s reason=%s",
            sales_order, sales_order_item, rejection_reason,
        )
        result = self._do_patch(
            "SalesOrderItem",
            key={
                "SalesOrder": sales_order,
                "SalesOrderItem": sales_order_item,
            },
            payload={"SalesDocumentRjcnReason": rejection_reason},
        )
        data = result.data or {}
        return _strip_sap_messages(data) if isinstance(data, dict) else data

    def delete_item(
        self,
        sales_order: str,
        sales_order_item: str,
    ) -> None:
        """Delete a Sales Order item.

        Parameters
        ----------
        sales_order:
            SAP Sales Order number.
        sales_order_item:
            Item number.

        Raises
        ------
        SAPNotFoundError
        SAPConflictError
            When deliveries or invoices reference this item.
        """
        logger.info("delete_item: %s / %s", sales_order, sales_order_item)
        self._do_delete(
            "SalesOrderItem",
            key={
                "SalesOrder": sales_order,
                "SalesOrderItem": sales_order_item,
            },
        )

    def execute(self, operation: str, **kwargs: Any) -> Any:
        """Dispatch to a named item operation.

        Parameters
        ----------
        operation:
            One of ``metadata.supported_operations``.
        **kwargs:
            Forwarded to the target method.

        Raises
        ------
        SAPValidationError
            When *operation* is not recognised.
        """
        if operation == "get_item":
            return self.get_item(**kwargs)
        if operation == "list_items":
            return self.list_items(**kwargs)
        if operation == "add_item":
            return self.add_item(**kwargs)
        if operation == "update_item":
            return self.update_item(**kwargs)
        if operation == "reject_item":
            return self.reject_item(**kwargs)
        if operation == "delete_item":
            return self.delete_item(**kwargs)

        supported = self.metadata.supported_operations
        raise SAPValidationError(
            f"Unknown operation '{operation}' for SalesOrderItemTool. "
            f"Supported: {supported}",
            field_errors={"operation": f"'{operation}' is not supported"},
        )

    def __repr__(self) -> str:
        return (
            f"SalesOrderItemTool(service={self._config.service_url!r}, "
            f"entities={len(self._registry)})"
        )


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------

__all__: list[str] = [
    "ToolMetadata",
    "SalesOrderTool",
    "SalesOrderItemTool",
]
