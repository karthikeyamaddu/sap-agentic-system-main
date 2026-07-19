"""
sap_tools/query_builder.py
==========================
Strongly-typed, immutable OData V4 Query Object Model for the SAP Tool Layer.

Design
------
QueryBuilder collects query intent through a fluent API.
``build()`` produces a frozen ``Query`` object — the only place where
OData string serialisation happens.

No HTTP calls. No JSON parsing. No SAP client imports.

Dependency graph position:
    exceptions.py (leaf)
         ↑
    registry.py
         ↑
    query_builder.py   ← YOU ARE HERE
         ↑
    base.py
         ↑
    sales_tools.py / purchase_tools.py

Classes
-------
FilterOperator   — enum of supported OData filter operators
FilterCondition  — frozen dataclass representing one filter predicate
OrderBy          — frozen dataclass for a single order-by clause
Query            — frozen dataclass; the final immutable result of build()
QueryBuilder     — mutable builder; every method returns self; reusable
"""

from __future__ import annotations

import logging
import urllib.parse
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from sap_tools.exceptions import QueryBuilderError
from sap_tools.registry import RegistryEntry

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# OData value encoder
# ---------------------------------------------------------------------------

def _encode_value(value: Any) -> str:
    """Encode a Python value into its OData V4 literal representation.

    Supported types
    ---------------
    str       → ``'value'``  (single-quotes, internal quotes escaped)
    int       → ``42``
    float     → ``3.14``
    bool      → ``true`` / ``false``
    None      → ``null``
    date      → ``2024-01-15``               (datetime.date)
    datetime  → ``2024-01-15T00:00:00Z``     (datetime.datetime, UTC)
    Decimal   → ``1.50``

    Parameters
    ----------
    value:
        The Python value to encode.

    Returns
    -------
    str
        An OData V4 literal string ready for embedding in a ``$filter``
        expression.

    Raises
    ------
    QueryBuilderError
        When the value type is not supported.
    """
    import datetime
    from decimal import Decimal

    if value is None:
        return "null"
    if isinstance(value, bool):
        # bool must come before int because bool is a subclass of int
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, str):
        escaped = value.replace("'", "''")
        return f"'{escaped}'"
    if isinstance(value, datetime.datetime):
        # Ensure UTC marker
        iso = value.strftime("%Y-%m-%dT%H:%M:%SZ")
        return iso
    if isinstance(value, datetime.date):
        return value.strftime("%Y-%m-%d")
    raise QueryBuilderError(
        f"Unsupported value type for OData encoding: "
        f"{type(value).__name__!r} (value={value!r})"
    )


# ---------------------------------------------------------------------------
# FilterOperator enum
# ---------------------------------------------------------------------------

class FilterOperator(str, Enum):
    """OData V4 filter operators supported by :class:`QueryBuilder`.

    Each member's value is the OData operator token used in the
    serialised ``$filter`` string.
    """

    EQ          = "eq"
    NE          = "ne"
    GT          = "gt"
    GE          = "ge"
    LT          = "lt"
    LE          = "le"
    CONTAINS    = "contains"
    STARTSWITH  = "startswith"
    ENDSWITH    = "endswith"
    IN          = "in"
    BETWEEN     = "between"      # synthetic — expanded to (field ge lo and field le hi)
    IS_NULL     = "is_null"      # synthetic — field eq null
    IS_NOT_NULL = "is_not_null"  # synthetic — field ne null


# ---------------------------------------------------------------------------
# Immutable data objects
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class FilterCondition:
    """A single OData filter predicate.

    Attributes
    ----------
    field:
        The OData property name to filter on.
    operator:
        The :class:`FilterOperator` to apply.
    value:
        The primary comparison value.  ``None`` for ``IS_NULL`` /
        ``IS_NOT_NULL`` operators.
    value2:
        The upper bound for ``BETWEEN`` (``value`` is the lower bound).
    """

    field: str
    operator: FilterOperator
    value: Any = None
    value2: Any = None

    def to_odata(self) -> str:
        """Serialise this condition to an OData ``$filter`` fragment.

        Returns
        -------
        str
            E.g. ``"SoldToParty eq '1000'"`` or
            ``"contains(SalesOrderType,'TA')"``
        """
        op = self.operator
        f = self.field

        # Handle operators that need special serialisation before encoding value
        if op == FilterOperator.IN:
            # value must be a list/tuple
            if not isinstance(self.value, (list, tuple)):
                raise QueryBuilderError(
                    f"IN operator requires a list/tuple for field '{f}', "
                    f"got {type(self.value).__name__!r}."
                )
            encoded = ",".join(_encode_value(item) for item in self.value)
            return f"{f} in ({encoded})"
        if op == FilterOperator.BETWEEN:
            if self.value2 is None:
                raise QueryBuilderError(
                    f"BETWEEN operator requires value2 for field '{f}'."
                )
            v = _encode_value(self.value)
            v2 = _encode_value(self.value2)
            return f"({f} ge {v} and {f} le {v2})"
        if op == FilterOperator.IS_NULL:
            return f"{f} eq null"
        if op == FilterOperator.IS_NOT_NULL:
            return f"{f} ne null"

        # All remaining operators need the value encoded
        v = _encode_value(self.value)

        if op == FilterOperator.EQ:
            return f"{f} eq {v}"
        if op == FilterOperator.NE:
            return f"{f} ne {v}"
        if op == FilterOperator.GT:
            return f"{f} gt {v}"
        if op == FilterOperator.GE:
            return f"{f} ge {v}"
        if op == FilterOperator.LT:
            return f"{f} lt {v}"
        if op == FilterOperator.LE:
            return f"{f} le {v}"
        if op == FilterOperator.CONTAINS:
            return f"contains({f},{v})"
        if op == FilterOperator.STARTSWITH:
            return f"startswith({f},{v})"
        if op == FilterOperator.ENDSWITH:
            return f"endswith({f},{v})"

        raise QueryBuilderError(f"Unknown FilterOperator: {op!r}")  # pragma: no cover


@dataclass(frozen=True)
class OrderBy:
    """A single OData ``$orderby`` clause.

    Attributes
    ----------
    field:
        The OData property name to sort by.
    descending:
        When ``True`` emits ``desc``; otherwise ``asc``.
    """

    field: str
    descending: bool = False

    def to_odata(self) -> str:
        """Return the OData fragment, e.g. ``"SalesOrder desc"``."""
        direction = "desc" if self.descending else "asc"
        return f"{self.field} {direction}"


# ---------------------------------------------------------------------------
# Immutable Query object
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Query:
    """The immutable result of :meth:`QueryBuilder.build`.

    Produced exclusively by :meth:`QueryBuilder.build`.  Never
    instantiate directly in tool or agent code.

    Attributes
    ----------
    entity:
        The OData entity-set name (e.g. ``"SalesOrder"``).
    filters:
        Tuple of :class:`FilterCondition` objects (ANDed together).
    select:
        Tuple of property names for ``$select``, or empty tuple for *.
    expand:
        Tuple of navigation property names for ``$expand``.
    order_by:
        Tuple of :class:`OrderBy` clauses.
    top:
        Value for ``$top``, or ``None``.
    skip:
        Value for ``$skip``, or ``None``.
    count:
        When ``True``, appends ``$count=true``.
    search:
        Free-text search string for ``$search``, or ``None``.
    raw_query_string:
        The pre-built ``$filter=...&$select=...`` string.  Populated
        automatically by ``build()``.
    """

    entity: str
    filters: tuple[FilterCondition, ...]
    select: tuple[str, ...]
    expand: tuple[str, ...]
    order_by: tuple[OrderBy, ...]
    top: int | None
    skip: int | None
    count: bool
    search: str | None
    raw_query_string: str

    # ------------------------------------------------------------------
    # Serialisation
    # ------------------------------------------------------------------

    def to_odata(self) -> str:
        """Return the URL-encoded OData query parameter string.

        Returns
        -------
        str
            E.g. ``"$filter=SoldToParty+eq+%271000%27&$top=20"``
        """
        return self.raw_query_string

    def to_dict(self) -> dict[str, Any]:
        """Return a structured, JSON-serialisable representation.

        Keys present:  ``entity``, ``filters``, ``select``, ``expand``,
        ``order_by``, ``top``, ``skip``, ``count``, ``search``,
        ``raw_query_string``.

        Returns
        -------
        dict[str, Any]
        """
        return {
            "entity": self.entity,
            "filters": [
                {
                    "field": fc.field,
                    "operator": fc.operator.value,
                    "value": fc.value,
                    "value2": fc.value2,
                    "odata": fc.to_odata(),
                }
                for fc in self.filters
            ],
            "select": list(self.select),
            "expand": list(self.expand),
            "order_by": [
                {"field": ob.field, "descending": ob.descending, "odata": ob.to_odata()}
                for ob in self.order_by
            ],
            "top": self.top,
            "skip": self.skip,
            "count": self.count,
            "search": self.search,
            "raw_query_string": self.raw_query_string,
        }

    def __str__(self) -> str:
        return f"Query({self.entity}?{self.raw_query_string})"

    def __repr__(self) -> str:
        return (
            f"Query(entity={self.entity!r}, "
            f"filters={len(self.filters)}, "
            f"select={list(self.select)!r}, "
            f"top={self.top!r}, skip={self.skip!r})"
        )


# ---------------------------------------------------------------------------
# QueryBuilder
# ---------------------------------------------------------------------------

class QueryBuilder:
    """Fluent, reusable OData V4 query builder.

    Receives an optional :class:`~sap_tools.registry.RegistryEntry` for
    field/navigation validation.  When *entry* is ``None``, validation is
    skipped and the builder operates in unvalidated mode — useful for
    testing or for generic proxy tools.

    Every mutating method returns ``self`` so calls can be chained::

        query = (
            QueryBuilder(entry)
            .select("SalesOrder", "SoldToParty", "TotalNetAmount")
            .filter_eq("SoldToParty", "1000")
            .filter_ge("RequestedDeliveryDate", date(2025, 1, 1))
            .order_by("SalesOrder", descending=True)
            .top(20)
            .build()
        )

    After ``build()`` the builder state is preserved.  Call
    :meth:`clear` to reset and reuse::

        builder = QueryBuilder(entry)
        q1 = builder.select("SalesOrder").top(5).build()
        builder.clear()
        q2 = builder.filter_eq("SalesOrderType", "TA").top(10).build()

    Parameters
    ----------
    entry:
        A :class:`~sap_tools.registry.RegistryEntry` used for
        property and navigation validation.  Pass ``None`` to disable
        validation.

    Raises
    ------
    QueryBuilderError
        On any validation failure during method calls or ``build()``.
    """

    def __init__(self, entry: RegistryEntry | None = None) -> None:
        self._entry = entry
        self._filters: list[FilterCondition] = []
        self._select: list[str] = []
        self._expand: list[str] = []
        self._order_by: list[OrderBy] = []
        self._top: int | None = None
        self._skip: int | None = None
        self._count: bool = False
        self._search: str | None = None

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _validate_field(self, field_name: str) -> None:
        """Raise :exc:`QueryBuilderError` when *field_name* is unknown."""
        if self._entry is None:
            return
        if self._entry.get_property(field_name) is None:
            raise QueryBuilderError(
                f"Field '{field_name}' does not exist on entity "
                f"'{self._entry.entity_name}'. "
                f"Available fields: {self._entry.property_names()}"
            )

    def _validate_navigation(self, nav_name: str) -> None:
        """Raise :exc:`QueryBuilderError` when *nav_name* is unknown."""
        if self._entry is None:
            return
        nav_names = {n.name for n in self._entry.navigation}
        if nav_name not in nav_names:
            raise QueryBuilderError(
                f"Navigation property '{nav_name}' does not exist on entity "
                f"'{self._entry.entity_name}'. "
                f"Available navigation: {sorted(nav_names)}"
            )

    def _add_filter(self, condition: FilterCondition) -> "QueryBuilder":
        self._filters.append(condition)
        return self

    # ------------------------------------------------------------------
    # Select
    # ------------------------------------------------------------------

    def select(self, *fields: str) -> "QueryBuilder":
        """Add one or more properties to the ``$select`` clause.

        Parameters
        ----------
        *fields:
            OData property names.

        Returns
        -------
        QueryBuilder
            ``self`` for method chaining.

        Raises
        ------
        QueryBuilderError
            When a field is not found in the registry entry.
        """
        for f in fields:
            self._validate_field(f)
            if f not in self._select:
                self._select.append(f)
        return self

    def select_all(self) -> "QueryBuilder":
        """Clear any ``$select`` clause, requesting all fields (default OData behaviour).

        Returns
        -------
        QueryBuilder
            ``self`` for method chaining.
        """
        self._select.clear()
        return self

    # ------------------------------------------------------------------
    # Expand
    # ------------------------------------------------------------------

    def expand(self, *nav_properties: str) -> "QueryBuilder":
        """Add one or more navigation properties to the ``$expand`` clause.

        Parameters
        ----------
        *nav_properties:
            Navigation property names (e.g. ``"_Item"``, ``"_Partner"``).

        Returns
        -------
        QueryBuilder
            ``self`` for method chaining.

        Raises
        ------
        QueryBuilderError
            When a navigation property is not found in the registry entry.
        """
        for nav in nav_properties:
            self._validate_navigation(nav)
            if nav not in self._expand:
                self._expand.append(nav)
        return self

    # ------------------------------------------------------------------
    # Filter methods
    # ------------------------------------------------------------------

    def filter_eq(self, field: str, value: Any) -> "QueryBuilder":
        """Add ``field eq value`` to the filter."""
        self._validate_field(field)
        return self._add_filter(FilterCondition(field, FilterOperator.EQ, value))

    def filter_ne(self, field: str, value: Any) -> "QueryBuilder":
        """Add ``field ne value`` to the filter."""
        self._validate_field(field)
        return self._add_filter(FilterCondition(field, FilterOperator.NE, value))

    def filter_gt(self, field: str, value: Any) -> "QueryBuilder":
        """Add ``field gt value`` to the filter."""
        self._validate_field(field)
        return self._add_filter(FilterCondition(field, FilterOperator.GT, value))

    def filter_ge(self, field: str, value: Any) -> "QueryBuilder":
        """Add ``field ge value`` to the filter."""
        self._validate_field(field)
        return self._add_filter(FilterCondition(field, FilterOperator.GE, value))

    def filter_lt(self, field: str, value: Any) -> "QueryBuilder":
        """Add ``field lt value`` to the filter."""
        self._validate_field(field)
        return self._add_filter(FilterCondition(field, FilterOperator.LT, value))

    def filter_le(self, field: str, value: Any) -> "QueryBuilder":
        """Add ``field le value`` to the filter."""
        self._validate_field(field)
        return self._add_filter(FilterCondition(field, FilterOperator.LE, value))

    def filter_contains(self, field: str, value: str) -> "QueryBuilder":
        """Add ``contains(field,'value')`` to the filter."""
        self._validate_field(field)
        return self._add_filter(FilterCondition(field, FilterOperator.CONTAINS, value))

    def filter_startswith(self, field: str, value: str) -> "QueryBuilder":
        """Add ``startswith(field,'value')`` to the filter."""
        self._validate_field(field)
        return self._add_filter(FilterCondition(field, FilterOperator.STARTSWITH, value))

    def filter_endswith(self, field: str, value: str) -> "QueryBuilder":
        """Add ``endswith(field,'value')`` to the filter."""
        self._validate_field(field)
        return self._add_filter(FilterCondition(field, FilterOperator.ENDSWITH, value))

    def filter_in(self, field: str, values: list[Any]) -> "QueryBuilder":
        """Add ``field in (v1,v2,...)`` to the filter."""
        self._validate_field(field)
        return self._add_filter(FilterCondition(field, FilterOperator.IN, values))

    def filter_between(self, field: str, low: Any, high: Any) -> "QueryBuilder":
        """Add ``(field ge low and field le high)`` to the filter.

        Parameters
        ----------
        field:
            OData property name.
        low:
            Lower bound (inclusive).
        high:
            Upper bound (inclusive).
        """
        self._validate_field(field)
        return self._add_filter(FilterCondition(field, FilterOperator.BETWEEN, low, high))

    def filter_is_null(self, field: str) -> "QueryBuilder":
        """Add ``field eq null`` to the filter."""
        self._validate_field(field)
        return self._add_filter(FilterCondition(field, FilterOperator.IS_NULL))

    def filter_is_not_null(self, field: str) -> "QueryBuilder":
        """Add ``field ne null`` to the filter."""
        self._validate_field(field)
        return self._add_filter(FilterCondition(field, FilterOperator.IS_NOT_NULL))

    def filter_raw(self, expression: str) -> "QueryBuilder":
        """Append a raw, pre-formed OData filter expression without validation.

        Use as an escape hatch when the typed filter methods do not cover
        an edge case.  The expression is passed through as-is.

        Parameters
        ----------
        expression:
            A valid OData ``$filter`` fragment (e.g.
            ``"year(SalesOrderDate) eq 2025"``).
        """
        # Raw filter stored as a FilterCondition with EQ operator but the
        # field encodes the full expression; serialisation handled specially.
        self._filters.append(_RawFilterCondition(expression))
        return self

    # ------------------------------------------------------------------
    # Order by
    # ------------------------------------------------------------------

    def order_by(self, field: str, descending: bool = False) -> "QueryBuilder":
        """Add an ``$orderby`` clause.

        Parameters
        ----------
        field:
            OData property name.
        descending:
            ``True`` for descending order; ``False`` (default) for ascending.

        Returns
        -------
        QueryBuilder
            ``self`` for method chaining.

        Raises
        ------
        QueryBuilderError
            When the field is not found in the registry entry.
        """
        self._validate_field(field)
        self._order_by.append(OrderBy(field=field, descending=descending))
        return self

    # ------------------------------------------------------------------
    # Paging
    # ------------------------------------------------------------------

    def top(self, n: int) -> "QueryBuilder":
        """Set the ``$top`` (page size) value.

        Parameters
        ----------
        n:
            Maximum number of records to return.  Must be > 0.

        Raises
        ------
        QueryBuilderError
            When *n* is not a positive integer.
        """
        if not isinstance(n, int) or n <= 0:
            raise QueryBuilderError(
                f"top() requires a positive integer, got {n!r}."
            )
        self._top = n
        return self

    def skip(self, n: int) -> "QueryBuilder":
        """Set the ``$skip`` (offset) value.

        Parameters
        ----------
        n:
            Number of records to skip.  Must be >= 0.

        Raises
        ------
        QueryBuilderError
            When *n* is negative.
        """
        if not isinstance(n, int) or n < 0:
            raise QueryBuilderError(
                f"skip() requires a non-negative integer, got {n!r}."
            )
        self._skip = n
        return self

    def count(self, enabled: bool = True) -> "QueryBuilder":
        """Include ``$count=true`` in the request.

        Parameters
        ----------
        enabled:
            ``True`` (default) to request a count; ``False`` to remove it.
        """
        self._count = enabled
        return self

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------

    def search(self, text: str) -> "QueryBuilder":
        """Set the ``$search`` free-text search expression.

        Parameters
        ----------
        text:
            The search term or expression (e.g. ``"bicycle"`` or
            ``"mountain OR bike"``).

        Raises
        ------
        QueryBuilderError
            When *text* is empty or not a string.
        """
        if not isinstance(text, str) or not text.strip():
            raise QueryBuilderError(
                f"search() requires a non-empty string, got {text!r}."
            )
        self._search = text.strip()
        return self

    # ------------------------------------------------------------------
    # Clear / reset
    # ------------------------------------------------------------------

    def clear(self) -> "QueryBuilder":
        """Reset all builder state, preserving the registry entry.

        Call this between :meth:`build` invocations to reuse the same
        builder for a different query against the same entity.

        Returns
        -------
        QueryBuilder
            ``self`` for method chaining.
        """
        self._filters.clear()
        self._select.clear()
        self._expand.clear()
        self._order_by.clear()
        self._top = None
        self._skip = None
        self._count = False
        self._search = None
        return self

    # ------------------------------------------------------------------
    # Build
    # ------------------------------------------------------------------

    def build(self) -> Query:
        """Assemble and return an immutable :class:`Query` object.

        Serialises all accumulated query parts into a URL-encoded
        ``raw_query_string``.  The builder state is not modified, so the
        same builder can be used to produce additional queries after
        calling :meth:`clear`.

        Returns
        -------
        Query
            A frozen, JSON-serialisable query object.

        Raises
        ------
        QueryBuilderError
            When the accumulated state cannot produce a valid OData query.
        """
        entity = self._entry.entity_set if self._entry is not None else ""
        params: dict[str, str] = {}

        # $filter — AND-join all conditions
        if self._filters:
            parts = [fc.to_odata() for fc in self._filters]
            filter_str = " and ".join(parts) if len(parts) > 1 else parts[0]
            params["$filter"] = filter_str

        # $select
        if self._select:
            params["$select"] = ",".join(self._select)

        # $expand
        if self._expand:
            params["$expand"] = ",".join(self._expand)

        # $orderby
        if self._order_by:
            params["$orderby"] = ",".join(ob.to_odata() for ob in self._order_by)

        # $top
        if self._top is not None:
            params["$top"] = str(self._top)

        # $skip
        if self._skip is not None:
            params["$skip"] = str(self._skip)

        # $count
        if self._count:
            params["$count"] = "true"

        # $search
        if self._search is not None:
            params["$search"] = self._search

        raw_query_string = urllib.parse.urlencode(params, quote_via=urllib.parse.quote)

        logger.debug(
            "QueryBuilder.build() entity=%r params=%r", entity, params
        )

        return Query(
            entity=entity,
            filters=tuple(self._filters),
            select=tuple(self._select),
            expand=tuple(self._expand),
            order_by=tuple(self._order_by),
            top=self._top,
            skip=self._skip,
            count=self._count,
            search=self._search,
            raw_query_string=raw_query_string,
        )

    # ------------------------------------------------------------------
    # Dunder
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        entity = self._entry.entity_name if self._entry else "unvalidated"
        return (
            f"QueryBuilder(entity={entity!r}, "
            f"filters={len(self._filters)}, "
            f"select={self._select!r}, "
            f"top={self._top!r})"
        )


# ---------------------------------------------------------------------------
# Internal: raw filter condition (escape hatch)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _RawFilterCondition:
    """Internal dataclass used by :meth:`QueryBuilder.filter_raw`.

    Not part of the public API.  Stores a pre-formed OData expression and
    serialises it verbatim.
    """

    expression: str
    # Provide stub attributes so generic code that inspects FilterCondition
    # fields does not crash.
    field: str = ""
    operator: FilterOperator = FilterOperator.EQ
    value: Any = None
    value2: Any = None

    def to_odata(self) -> str:
        return self.expression


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------

__all__: list[str] = [
    "FilterOperator",
    "FilterCondition",
    "OrderBy",
    "Query",
    "QueryBuilder",
]
