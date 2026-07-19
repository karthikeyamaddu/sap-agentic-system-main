
"""
sap_tools/purchase_tools.py
============================
Business-level SAP Purchase Order tool classes.

Mirrors sales_tools.py in structure and quality.
All transport goes through BaseTool._do_get/_do_post/_do_patch/_do_delete.
No HTTP, no URL construction, no OData string concatenation here.

Classes
-------
PurchaseOrderTool       — full CRUD + status/supplier/schedule for PurchaseOrder
PurchaseOrderItemTool   — full CRUD for PurchaseOrderItem

Re-uses from sales_tools:
    ToolMetadata            — frozen self-describing metadata dataclass
    _validate_payload_fields — rejects unknown fields before the wire
    _strip_sap_messages     — removes SAP__Messages from response dicts

Dependency position::

    base.py
      ↑
    purchase_tools.py   ← YOU ARE HERE
      ↑
    __init__.py
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any

from sap_tools.base import BaseTool, SAPToolConfig
from sap_tools.exceptions import SAPValidationError
from sap_tools.query_builder import QueryBuilder
from sap_tools.registry import Registry
from sap_tools.sales_tools import (
    ToolMetadata,
    _strip_sap_messages,
    _validate_payload_fields,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Status fields returned by get_order_status()
# ---------------------------------------------------------------------------

_PO_STATUS_FIELDS: tuple[str, ...] = (
    "PurchasingProcessingStatus",
    "ReleaseIsNotCompleted",
    "PurchasingCompletenessStatus",
    "PurgReleaseSequenceStatus",
    "ReleaseCode",
    "PurchasingReleaseStrategy",
)


# ---------------------------------------------------------------------------
# PurchaseOrderTool
# ---------------------------------------------------------------------------

class PurchaseOrderTool(BaseTool):
    """Business-level tool for SAP Purchase Order operations.

    Supports ``PurchaseOrder`` and related entities:
    ``PurchaseOrderItem``, ``PurchaseOrderPartner``,
    ``PurchaseOrderSupplierAddress``, ``PurchaseOrderScheduleLine``.

    All reads use ``QueryBuilder`` for type-safe OData query construction.
    All writes validate payload fields against the registry before sending.
    No HTTP, URL, or OData string logic lives in this class.

    Parameters
    ----------
    config:
        :class:`~sap_tools.base.SAPToolConfig` for the purchase service.
    registry:
        Loaded :class:`~sap_tools.registry.Registry` for the purchase service.

    Examples
    --------
    Quick-start::

        tool = PurchaseOrderTool.create()
        po   = tool.get_order("4500000001", include_items=True)
    """

    # ------------------------------------------------------------------
    # Metadata
    # ------------------------------------------------------------------

    @property
    def metadata(self) -> ToolMetadata:
        """Return self-describing metadata for routing and discovery."""
        return ToolMetadata(
            name="purchase_order_tool",
            description=(
                "Manages SAP Purchase Orders (MM module). "
                "Supports listing, retrieval, creation, update, and deletion "
                "of purchase orders and their items, partners, supplier "
                "address, and delivery schedule lines."
            ),
            entity="PurchaseOrder",
            supported_operations=(
                "get_order",
                "list_orders",
                "count_orders",
                "search_orders",
                "create_order",
                "update_order",
                "delete_order",
                "get_order_status",
                "get_items",
                "get_supplier",
                "get_schedule_lines",
            ),
            tags=("purchase", "order", "MM", "PurchaseOrder", "SAP", "procurement"),
            examples=(
                "get_order('4500000001')",
                "get_order('4500000001', include_items=True)",
                "list_orders(supplier='1000', top=20)",
                "list_orders(order_by='PurchaseOrderDate', descending=True, top=10)",
                "count_orders()",
                "search_orders(query='steel')",
                "create_order(order_type='NB', supplier='1000', company_code='1000', "
                "purchasing_org='1000', purchasing_group='001', document_currency='EUR', items=[...])",
                "update_order('4500000001', PaymentTerms='0001')",
                "delete_order('4500000001')",
                "get_order_status('4500000001')",
                "get_items('4500000001')",
                "get_supplier('4500000001')",
                "get_schedule_lines('4500000001', '00010')",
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
        service_name: str = "purchase",
        config: SAPToolConfig | None = None,
    ) -> "PurchaseOrderTool":
        """Convenience factory that loads config and registry automatically.

        Parameters
        ----------
        service_name:
            Key in ``sap_explorer.config.SERVICES``. Default ``"purchase"``.
        config:
            Optional explicit config; if ``None`` reads from
            ``sap_explorer.config``.

        Returns
        -------
        PurchaseOrderTool
        """
        cfg = config or SAPToolConfig.from_config_module(service_name)
        reg = Registry.from_service(service_name)
        return cls(cfg, reg)

    # ------------------------------------------------------------------
    # READ — PurchaseOrder
    # ------------------------------------------------------------------

    def get_order(
        self,
        purchase_order: str,
        include_items: bool = False,
        include_notes: bool = False,
        include_partners: bool = False,
    ) -> dict[str, Any]:
        """Retrieve a single Purchase Order by document number.

        Parameters
        ----------
        purchase_order:
            SAP Purchase Order number, e.g. ``"4500000001"``.
        include_items:
            Expand ``_PurchaseOrderItem`` navigation property.
        include_notes:
            Expand ``_PurchaseOrderNote`` navigation property.
        include_partners:
            Expand ``_PurchaseOrderPartner`` navigation property.

        Returns
        -------
        dict[str, Any]
            Clean order dict.

        Raises
        ------
        SAPNotFoundError
            When the order does not exist.
        """
        logger.info("get_order: purchase_order=%s", purchase_order)
        entry = self._registry.get_entity("PurchaseOrder")
        builder = QueryBuilder(entry)

        nav_props: list[str] = []
        if include_items:
            nav_props.append("_PurchaseOrderItem")
        if include_notes:
            nav_props.append("_PurchaseOrderNote")
        if include_partners:
            nav_props.append("_PurchaseOrderPartner")

        if nav_props:
            builder.expand(*nav_props)

        result = self._do_get(
            "PurchaseOrder",
            key={"PurchaseOrder": purchase_order},
            query=builder.build() if nav_props else None,
        )
        data = result.data or {}
        return _strip_sap_messages(data) if isinstance(data, dict) else data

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
        order_by: str | None = None,
        descending: bool = False,
    ) -> list[dict[str, Any]]:
        """List Purchase Orders with optional filtering.

        Parameters
        ----------
        supplier:
            Filter by ``Supplier`` number.
        company_code:
            Filter by ``CompanyCode``.
        purchasing_org:
            Filter by ``PurchasingOrganization``.
        purchasing_group:
            Filter by ``PurchasingGroup``.
        order_date_from:
            Lower bound on ``PurchaseOrderDate`` (inclusive).
        order_date_to:
            Upper bound on ``PurchaseOrderDate`` (inclusive).
        processing_status:
            Filter by ``PurchasingProcessingStatus``.
        fields:
            Restrict returned properties (``$select``).
        top:
            Maximum records. Defaults to 20.
        skip:
            Pagination offset. Defaults to 0.
        order_by:
            Optional OData property name for sorting, e.g.
            ``"PurchaseOrderDate"`` or ``"CreationDate"``.
        descending:
            Sort descending when ``True``. Defaults to ascending.

        Returns
        -------
        list[dict[str, Any]]
        """
        logger.info(
            "list_orders: supplier=%s company=%s org=%s top=%d skip=%d",
            supplier, company_code, purchasing_org, top, skip,
        )
        entry = self._registry.get_entity("PurchaseOrder")
        builder = QueryBuilder(entry)

        if supplier:
            builder.filter_eq("Supplier", supplier)
        if company_code:
            builder.filter_eq("CompanyCode", company_code)
        if purchasing_org:
            builder.filter_eq("PurchasingOrganization", purchasing_org)
        if purchasing_group:
            builder.filter_eq("PurchasingGroup", purchasing_group)
        if order_date_from:
            builder.filter_ge("PurchaseOrderDate", order_date_from)
        if order_date_to:
            builder.filter_le("PurchaseOrderDate", order_date_to)
        if processing_status:
            builder.filter_eq("PurchasingProcessingStatus", processing_status)
        if fields:
            builder.select(*fields)
        if order_by:
            builder.order_by(order_by, descending=descending)

        builder.top(top).skip(skip)

        result = self._do_get("PurchaseOrder", query=builder.build())
        rows = result.data or []
        return [_strip_sap_messages(r) if isinstance(r, dict) else r for r in rows]

    def count_orders(
        self,
        supplier: str | None = None,
        company_code: str | None = None,
        purchasing_org: str | None = None,
        purchasing_group: str | None = None,
        order_date_from: date | None = None,
        order_date_to: date | None = None,
        processing_status: str | None = None,
    ) -> int:
        """Count Purchase Orders with optional filtering."""
        logger.info(
            "count_orders: supplier=%s company=%s org=%s",
            supplier,
            company_code,
            purchasing_org,
        )
        entry = self._registry.get_entity("PurchaseOrder")
        builder = QueryBuilder(entry)

        if supplier:
            builder.filter_eq("Supplier", supplier)
        if company_code:
            builder.filter_eq("CompanyCode", company_code)
        if purchasing_org:
            builder.filter_eq("PurchasingOrganization", purchasing_org)
        if purchasing_group:
            builder.filter_eq("PurchasingGroup", purchasing_group)
        if order_date_from:
            builder.filter_ge("PurchaseOrderDate", order_date_from)
        if order_date_to:
            builder.filter_le("PurchaseOrderDate", order_date_to)
        if processing_status:
            builder.filter_eq("PurchasingProcessingStatus", processing_status)

        return self._do_count("PurchaseOrder", query=builder.build())

    def search_orders(
        self,
        query: str,
        fields: list[str] | None = None,
        top: int = 20,
        skip: int = 0,
        order_by: str | None = None,
        descending: bool = False,
    ) -> list[dict[str, Any]]:
        """Free-text search across Purchase Orders using ``$search``.

        Parameters
        ----------
        query:
            Search expression, e.g. ``"steel"`` or ``"urgent OR critical"``.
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
        entry = self._registry.get_entity("PurchaseOrder")
        builder = QueryBuilder(entry)
        builder.search(query)
        if fields:
            builder.select(*fields)
        if order_by:
            builder.order_by(order_by, descending=descending)
        builder.top(top).skip(skip)

        result = self._do_get("PurchaseOrder", query=builder.build())
        rows = result.data or []
        return [_strip_sap_messages(r) if isinstance(r, dict) else r for r in rows]

    def get_order_status(self, purchase_order: str) -> dict[str, Any]:
        """Return only the status/release fields of a Purchase Order.

        Parameters
        ----------
        purchase_order:
            SAP Purchase Order number.

        Returns
        -------
        dict[str, Any]
            Mapping of status field name → value.

        Raises
        ------
        SAPNotFoundError
        """
        logger.info("get_order_status: purchase_order=%s", purchase_order)
        entry = self._registry.get_entity("PurchaseOrder")
        existing = set(entry.property_names())
        status_fields = [f for f in _PO_STATUS_FIELDS if f in existing]

        builder = QueryBuilder(entry)
        builder.select(*status_fields)

        result = self._do_get(
            "PurchaseOrder",
            key={"PurchaseOrder": purchase_order},
            query=builder.build(),
        )
        data = result.data or {}
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if k in _PO_STATUS_FIELDS}
        return {}

    def get_items(
        self,
        purchase_order: str,
        fields: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Return all items for a Purchase Order.

        Parameters
        ----------
        purchase_order:
            SAP Purchase Order number.
        fields:
            Restrict returned item properties.

        Returns
        -------
        list[dict[str, Any]]
        """
        logger.info("get_items: purchase_order=%s", purchase_order)
        entry = self._registry.get_entity("PurchaseOrderItem")
        builder = QueryBuilder(entry)
        builder.filter_eq("PurchaseOrder", purchase_order)
        if fields:
            builder.select(*fields)

        result = self._do_get("PurchaseOrderItem", query=builder.build())
        rows = result.data or []
        return [_strip_sap_messages(r) if isinstance(r, dict) else r for r in rows]

    def get_supplier(self, purchase_order: str) -> dict[str, Any]:
        """Return the supplier address record for a Purchase Order.

        Uses the ``_SupplierAddress`` navigation via a single-entity GET
        with ``$expand``.

        Parameters
        ----------
        purchase_order:
            SAP Purchase Order number.

        Returns
        -------
        dict[str, Any]
            Supplier address fields, or an empty dict when absent.
        """
        logger.info("get_supplier: purchase_order=%s", purchase_order)
        entry = self._registry.get_entity("PurchaseOrder")
        builder = QueryBuilder(entry)
        builder.expand("_SupplierAddress")

        result = self._do_get(
            "PurchaseOrder",
            key={"PurchaseOrder": purchase_order},
            query=builder.build(),
        )
        data = result.data or {}
        if isinstance(data, dict):
            supplier = data.get("_SupplierAddress") or {}
            if isinstance(supplier, dict):
                return _strip_sap_messages(supplier)
        return {}

    def get_schedule_lines(
        self,
        purchase_order: str,
        purchase_order_item: str,
        fields: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Return delivery schedule lines for a Purchase Order item.

        Parameters
        ----------
        purchase_order:
            SAP Purchase Order number.
        purchase_order_item:
            Item number, e.g. ``"00010"``.
        fields:
            Restrict returned schedule line properties.

        Returns
        -------
        list[dict[str, Any]]
        """
        logger.info(
            "get_schedule_lines: purchase_order=%s item=%s",
            purchase_order, purchase_order_item,
        )
        entry = self._registry.get_entity("PurchaseOrderScheduleLine")
        builder = QueryBuilder(entry)
        builder.filter_eq("PurchaseOrder", purchase_order)
        builder.filter_eq("PurchaseOrderItem", purchase_order_item)
        if fields:
            builder.select(*fields)

        result = self._do_get("PurchaseOrderScheduleLine", query=builder.build())
        rows = result.data or []
        return [_strip_sap_messages(r) if isinstance(r, dict) else r for r in rows]


    # ------------------------------------------------------------------
    # WRITE — PurchaseOrder
    # ------------------------------------------------------------------

    def create_order(
        self,
        order_type: str,
        supplier: str,
        company_code: str,
        purchasing_org: str,
        purchasing_group: str,
        document_currency: str,
        items: list[dict[str, Any]] | None = None,
        payment_terms: str | None = None,
        **additional_header_fields: Any,
    ) -> dict[str, Any]:
        """Create a new Purchase Order.

        Parameters
        ----------
        order_type:
            SAP order type code, e.g. ``"NB"`` (standard PO).
        supplier:
            Supplier account number.
        company_code:
            Company code key.
        purchasing_org:
            Purchasing organisation key.
        purchasing_group:
            Purchasing group key.
        document_currency:
            ISO currency code, e.g. ``"EUR"``.
        items:
            Optional list of item dicts for deep-insert via
            ``_PurchaseOrderItem``.
        payment_terms:
            Optional payment terms key.
        **additional_header_fields:
            Any other valid ``PurchaseOrder`` header fields. Unknown
            fields are rejected before the request is sent.

        Returns
        -------
        dict[str, Any]
            Created order dict including the generated ``PurchaseOrder`` key.

        Raises
        ------
        SAPValidationError
            On unknown fields or SAP rejection.
        """
        logger.info(
            "create_order: type=%s supplier=%s org=%s",
            order_type, supplier, purchasing_org,
        )
        payload: dict[str, Any] = {
            "PurchaseOrderType": order_type,
            "Supplier": supplier,
            "CompanyCode": company_code,
            "PurchasingOrganization": purchasing_org,
            "PurchasingGroup": purchasing_group,
            "DocumentCurrency": document_currency,
        }
        if payment_terms is not None:
            payload["PaymentTerms"] = payment_terms

        payload.update(additional_header_fields)
        _validate_payload_fields(payload, "PurchaseOrder", self._registry)

        if items:
            payload["_PurchaseOrderItem"] = items

        result = self._do_post("PurchaseOrder", payload=payload)
        data = result.data or {}
        return _strip_sap_messages(data) if isinstance(data, dict) else data

    def update_order(
        self,
        purchase_order: str,
        **fields: Any,
    ) -> dict[str, Any]:
        """Update header fields of an existing Purchase Order.

        Parameters
        ----------
        purchase_order:
            SAP Purchase Order number.
        **fields:
            Fields to update; all validated against the registry.

        Returns
        -------
        dict[str, Any]

        Raises
        ------
        SAPValidationError
            On unknown fields or empty update.
        SAPNotFoundError
        """
        logger.info(
            "update_order: purchase_order=%s fields=%s",
            purchase_order, list(fields),
        )
        if not fields:
            raise SAPValidationError(
                "update_order() requires at least one field to update.",
                field_errors={"fields": "No fields provided"},
            )
        _validate_payload_fields(fields, "PurchaseOrder", self._registry)

        result = self._do_patch(
            "PurchaseOrder",
            key={"PurchaseOrder": purchase_order},
            payload=dict(fields),
        )
        data = result.data or {}
        return _strip_sap_messages(data) if isinstance(data, dict) else data

    def delete_order(self, purchase_order: str) -> None:
        """Delete a Purchase Order.

        Parameters
        ----------
        purchase_order:
            SAP Purchase Order number.

        Raises
        ------
        SAPNotFoundError
        SAPConflictError
            When goods receipts or invoices already exist.
        """
        logger.info("delete_order: purchase_order=%s", purchase_order)
        self._do_delete("PurchaseOrder", key={"PurchaseOrder": purchase_order})

    # ------------------------------------------------------------------
    # execute() — explicit dispatch
    # ------------------------------------------------------------------

    def execute(self, operation: str, **kwargs: Any) -> Any:
        """Dispatch to a named operation by string.

        Parameters
        ----------
        operation:
            One of the names in ``metadata.supported_operations``.
        **kwargs:
            Forwarded to the target method.

        Raises
        ------
        SAPValidationError
            When *operation* is not a supported name.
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
        if operation == "get_items":
            return self.get_items(**kwargs)
        if operation == "get_supplier":
            return self.get_supplier(**kwargs)
        if operation == "get_schedule_lines":
            return self.get_schedule_lines(**kwargs)

        supported = self.metadata.supported_operations
        raise SAPValidationError(
            f"Unknown operation '{operation}' for PurchaseOrderTool. "
            f"Supported: {supported}",
            field_errors={"operation": f"'{operation}' is not supported"},
        )

    def __repr__(self) -> str:
        return (
            f"PurchaseOrderTool(service={self._config.service_url!r}, "
            f"entities={len(self._registry)})"
        )


# ---------------------------------------------------------------------------
# PurchaseOrderItemTool
# ---------------------------------------------------------------------------

class PurchaseOrderItemTool(BaseTool):
    """Business-level tool for SAP Purchase Order Item operations.

    Targets the ``PurchaseOrderItem`` entity set.

    Parameters
    ----------
    config:
        :class:`~sap_tools.base.SAPToolConfig` for the purchase service.
    registry:
        Loaded :class:`~sap_tools.registry.Registry` for the purchase service.
    """

    @property
    def metadata(self) -> ToolMetadata:
        """Return self-describing metadata."""
        return ToolMetadata(
            name="purchase_order_item_tool",
            description=(
                "Manages line items within SAP Purchase Orders. "
                "Supports listing, retrieval, creation, update, "
                "and deletion of individual purchase order items."
            ),
            entity="PurchaseOrderItem",
            supported_operations=(
                "get_item",
                "list_items",
                "add_item",
                "update_item",
                "delete_item",
            ),
            tags=("purchase", "order", "item", "PurchaseOrderItem", "SAP", "MM"),
            examples=(
                "get_item('4500000001', '00010')",
                "list_items('4500000001', material='RAW001')",
                "list_items('4500000001', plant='1000')",
                "add_item('4500000001', material='RAW001', plant='1000', "
                "order_quantity=100.0, order_quantity_unit='KG', "
                "net_price_amount=5.50, document_currency='EUR')",
                "update_item('4500000001', '00010', OrderQuantity=200.0)",
                "delete_item('4500000001', '00010')",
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
        service_name: str = "purchase",
        config: SAPToolConfig | None = None,
    ) -> "PurchaseOrderItemTool":
        """Convenience factory."""
        cfg = config or SAPToolConfig.from_config_module(service_name)
        reg = Registry.from_service(service_name)
        return cls(cfg, reg)

    # ------------------------------------------------------------------
    # READ
    # ------------------------------------------------------------------

    def get_item(
        self,
        purchase_order: str,
        purchase_order_item: str,
    ) -> dict[str, Any]:
        """Retrieve a single Purchase Order item.

        Parameters
        ----------
        purchase_order:
            SAP Purchase Order number.
        purchase_order_item:
            Item number, e.g. ``"00010"``.

        Returns
        -------
        dict[str, Any]

        Raises
        ------
        SAPNotFoundError
        """
        logger.info("get_item: %s / %s", purchase_order, purchase_order_item)
        result = self._do_get(
            "PurchaseOrderItem",
            key={
                "PurchaseOrder": purchase_order,
                "PurchaseOrderItem": purchase_order_item,
            },
        )
        data = result.data or {}
        return _strip_sap_messages(data) if isinstance(data, dict) else data

    def list_items(
        self,
        purchase_order: str,
        material: str | None = None,
        plant: str | None = None,
        fields: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """List items for a Purchase Order with optional filters.

        Parameters
        ----------
        purchase_order:
            SAP Purchase Order number.
        material:
            Optional material / SAP material number filter.
        plant:
            Optional plant filter.
        fields:
            Restrict returned properties.

        Returns
        -------
        list[dict[str, Any]]
        """
        logger.info(
            "list_items: purchase_order=%s material=%s plant=%s",
            purchase_order, material, plant,
        )
        entry = self._registry.get_entity("PurchaseOrderItem")
        builder = QueryBuilder(entry)
        builder.filter_eq("PurchaseOrder", purchase_order)
        if material:
            builder.filter_eq("Material", material)
        if plant:
            builder.filter_eq("Plant", plant)
        if fields:
            builder.select(*fields)

        result = self._do_get("PurchaseOrderItem", query=builder.build())
        rows = result.data or []
        return [_strip_sap_messages(r) if isinstance(r, dict) else r for r in rows]

    # ------------------------------------------------------------------
    # WRITE
    # ------------------------------------------------------------------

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
    ) -> dict[str, Any]:
        """Add a new item to an existing Purchase Order.

        Parameters
        ----------
        purchase_order:
            SAP Purchase Order number.
        material:
            SAP material number.
        plant:
            Plant key.
        order_quantity:
            Ordered quantity.
        order_quantity_unit:
            SAP unit of measure, e.g. ``"KG"``.
        net_price_amount:
            Net price per price unit.
        document_currency:
            ISO currency code for the price.
        **additional_fields:
            Any other valid ``PurchaseOrderItem`` fields.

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
            "add_item: purchase_order=%s material=%s qty=%s",
            purchase_order, material, order_quantity,
        )
        payload: dict[str, Any] = {
            "PurchaseOrder": purchase_order,
            "Material": material,
            "Plant": plant,
            "OrderQuantity": order_quantity,
            "PurchaseOrderQuantityUnit": order_quantity_unit,
            "NetPriceAmount": net_price_amount,
            "DocumentCurrency": document_currency,
        }
        payload.update(additional_fields)
        _validate_payload_fields(payload, "PurchaseOrderItem", self._registry)

        result = self._do_post("PurchaseOrderItem", payload=payload)
        data = result.data or {}
        return _strip_sap_messages(data) if isinstance(data, dict) else data

    def update_item(
        self,
        purchase_order: str,
        purchase_order_item: str,
        **fields: Any,
    ) -> dict[str, Any]:
        """Update fields of a Purchase Order item.

        Parameters
        ----------
        purchase_order:
            SAP Purchase Order number.
        purchase_order_item:
            Item number.
        **fields:
            Fields to update; all validated against the registry.

        Returns
        -------
        dict[str, Any]

        Raises
        ------
        SAPValidationError
            On unknown fields or empty update.
        SAPNotFoundError
        """
        logger.info(
            "update_item: %s / %s fields=%s",
            purchase_order, purchase_order_item, list(fields),
        )
        if not fields:
            raise SAPValidationError(
                "update_item() requires at least one field to update.",
                field_errors={"fields": "No fields provided"},
            )
        _validate_payload_fields(fields, "PurchaseOrderItem", self._registry)

        result = self._do_patch(
            "PurchaseOrderItem",
            key={
                "PurchaseOrder": purchase_order,
                "PurchaseOrderItem": purchase_order_item,
            },
            payload=dict(fields),
        )
        data = result.data or {}
        return _strip_sap_messages(data) if isinstance(data, dict) else data

    def delete_item(
        self,
        purchase_order: str,
        purchase_order_item: str,
    ) -> None:
        """Delete a Purchase Order item.

        Parameters
        ----------
        purchase_order:
            SAP Purchase Order number.
        purchase_order_item:
            Item number.

        Raises
        ------
        SAPNotFoundError
        SAPConflictError
            When goods receipts reference this item.
        """
        logger.info("delete_item: %s / %s", purchase_order, purchase_order_item)
        self._do_delete(
            "PurchaseOrderItem",
            key={
                "PurchaseOrder": purchase_order,
                "PurchaseOrderItem": purchase_order_item,
            },
        )

    # ------------------------------------------------------------------
    # execute() — explicit dispatch
    # ------------------------------------------------------------------

    def execute(self, operation: str, **kwargs: Any) -> Any:
        """Dispatch to a named item operation.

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
        if operation == "delete_item":
            return self.delete_item(**kwargs)

        supported = self.metadata.supported_operations
        raise SAPValidationError(
            f"Unknown operation '{operation}' for PurchaseOrderItemTool. "
            f"Supported: {supported}",
            field_errors={"operation": f"'{operation}' is not supported"},
        )

    def __repr__(self) -> str:
        return (
            f"PurchaseOrderItemTool(service={self._config.service_url!r}, "
            f"entities={len(self._registry)})"
        )


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------

__all__: list[str] = [
    "PurchaseOrderTool",
    "PurchaseOrderItemTool",
]
