"""
sap_tools/registry.py
=====================
In-memory Registry service for the SAP Tool Layer.

Loads Explorer artefacts once and answers all schema questions from
memory.  No module outside this file ever reads JSON directly.

Supported artefact files (all relative to a service output directory):
  entity_registry.json  — required
  entity_aliases.json   — optional (graceful degradation when absent)
  field_index.json      — optional (graceful degradation when absent)

Property formats handled transparently:
  • Sales service   → properties is list[str]
  • Purchase service → properties is list[dict] with name/type/nullable/…

All public lookup methods raise typed exceptions from exceptions.py.
They never return None silently.
"""

from __future__ import annotations

import json
import logging
import pathlib
from dataclasses import dataclass, field
from typing import Any, Literal

from sap_tools.exceptions import (
    CapabilityNotSupported,
    EntityNotFoundInRegistry,
    RegistryError,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Default base path — resolves to  <repo-root>/sap_explorer/output
# ---------------------------------------------------------------------------

_DEFAULT_BASE_PATH = (
    pathlib.Path(__file__).resolve().parent.parent / "sap_explorer" / "output"
)

# Valid capability names accepted by supports_operation()
_VALID_OPERATIONS = frozenset({"get", "post", "patch", "delete"})


# ---------------------------------------------------------------------------
# Immutable data containers
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PropertyMeta:
    """Metadata for a single OData property.

    Attributes
    ----------
    name:
        The OData property name (e.g. ``"SalesOrder"``).
    edm_type:
        The EDM primitive type string (e.g. ``"Edm.String"``).
        Defaults to ``"Edm.String"`` when the source format does not
        carry type information (plain-string property list).
    nullable:
        Whether the property accepts a null value.  Defaults to ``True``
        when the source format does not carry nullability information.
    max_length:
        Maximum character length for ``Edm.String`` properties, or
        ``None`` when not declared.
    precision:
        Numeric precision for ``Edm.Decimal`` / ``Edm.Double``, or
        ``None`` when not declared.
    scale:
        Numeric scale for ``Edm.Decimal``, or ``None`` when not
        declared.
    """

    name: str
    edm_type: str = "Edm.String"
    nullable: bool = True
    max_length: str | None = None
    precision: str | None = None
    scale: str | None = None


@dataclass(frozen=True)
class NavigationMeta:
    """Metadata for a single OData navigation property.

    Attributes
    ----------
    name:
        The navigation property name (e.g. ``"_Item"``).
    target_entity:
        The target entity type name as stored in the registry, or an
        empty string when the source artefact does not carry this
        information (plain-string navigation list).
    """

    name: str
    target_entity: str = ""


@dataclass(frozen=True)
class RegistryEntry:
    """All schema information for one OData entity type.

    Instances are immutable; every attribute is set at construction time
    and must not be mutated afterwards.

    Attributes
    ----------
    entity_name:
        The canonical registry key (e.g. ``"SalesOrder_Type"``).
    entity_set:
        The OData entity-set name used in URL construction
        (e.g. ``"SalesOrder"``).
    entity_type:
        The fully-qualified OData entity type name.
    keys:
        Immutable tuple of key field names.
    properties:
        Immutable tuple of :class:`PropertyMeta` instances.
    navigation:
        Immutable tuple of :class:`NavigationMeta` instances.
    sample_file:
        Relative path to the sample JSON file, or ``None``.
    capabilities:
        Dict of operation flags e.g.
        ``{"get": True, "post": True, "patch": True, "delete": True}``.
    """

    entity_name: str
    entity_set: str
    entity_type: str
    keys: tuple[str, ...]
    properties: tuple[PropertyMeta, ...]
    navigation: tuple[NavigationMeta, ...]
    sample_file: str | None
    capabilities: dict[str, bool]

    # ------------------------------------------------------------------
    # Convenience helpers
    # ------------------------------------------------------------------

    def get_property(self, name: str) -> PropertyMeta | None:
        """Return the :class:`PropertyMeta` for *name*, or ``None``."""
        for prop in self.properties:
            if prop.name == name:
                return prop
        return None

    def property_names(self) -> list[str]:
        """Return a sorted list of all property names."""
        return sorted(p.name for p in self.properties)

    def supports(
        self,
        operation: Literal["get", "post", "patch", "delete"],
    ) -> bool:
        """Return ``True`` when the entity supports *operation*."""
        return bool(self.capabilities.get(operation, False))


# ---------------------------------------------------------------------------
# Internal parsing helpers
# ---------------------------------------------------------------------------


def _parse_property(raw: str | dict[str, Any]) -> PropertyMeta:
    """Normalise one property entry from either registry format."""
    if isinstance(raw, str):
        return PropertyMeta(name=raw)
    return PropertyMeta(
        name=raw["name"],
        edm_type=raw.get("type", "Edm.String"),
        nullable=raw.get("nullable", True),
        max_length=str(raw["maxLength"]) if "maxLength" in raw else None,
        precision=str(raw["precision"]) if "precision" in raw else None,
        scale=str(raw["scale"]) if "scale" in raw else None,
    )


def _parse_navigation(raw: str | dict[str, Any]) -> NavigationMeta:
    """Normalise one navigation entry from either registry format."""
    if isinstance(raw, str):
        return NavigationMeta(name=raw)
    return NavigationMeta(
        name=raw.get("name", str(raw)),
        target_entity=raw.get("target_entity", raw.get("type", "")),
    )


def _parse_entry(entity_name: str, blob: dict[str, Any]) -> RegistryEntry:
    """Convert a raw JSON object into a :class:`RegistryEntry`."""
    raw_props = blob.get("properties", [])
    raw_nav = blob.get("navigation", [])
    return RegistryEntry(
        entity_name=entity_name,
        entity_set=blob.get("entity_set", ""),
        entity_type=blob.get("entity_type", ""),
        keys=tuple(blob.get("keys", [])),
        properties=tuple(_parse_property(p) for p in raw_props),
        navigation=tuple(_parse_navigation(n) for n in raw_nav),
        sample_file=blob.get("sample_file"),
        capabilities=dict(blob.get("capabilities", {})),
    )


# ---------------------------------------------------------------------------
# Alias normalisation
# ---------------------------------------------------------------------------


def _build_alias_map(
    entries: dict[str, RegistryEntry],
    alias_data: dict[str, list[str]],
) -> dict[str, str]:
    """Return a mapping of every recognised alias → canonical entity name.

    Three alias layers are built automatically:

    1. The canonical registry key itself (``SalesOrder_Type``).
    2. The entity-set name (``SalesOrder``).
    3. Lower-cased, stripped versions of both of the above.
    4. Everything in ``entity_aliases.json`` (lower-cased).

    The mapping values are always the canonical registry key
    (e.g. ``"SalesOrder_Type"``).
    """
    alias_map: dict[str, str] = {}

    for canonical, entry in entries.items():
        # canonical key as-is and lower-cased
        alias_map[canonical] = canonical
        alias_map[canonical.lower()] = canonical
        alias_map[canonical.lower().replace("_", " ")] = canonical

        # entity_set name and lower-cased
        es = entry.entity_set
        alias_map[es] = canonical
        alias_map[es.lower()] = canonical

        # entity_set without trailing 's' isn't added — SAP names are
        # already singular; plural is handled via explicit alias entries.

    for canonical, aliases in alias_data.items():
        for alias in aliases:
            alias_map[alias.lower().strip()] = canonical
            # also store without trailing _type suffix for convenience
            alias_map[alias.lower().strip().rstrip("_type").strip()] = canonical

    return alias_map


# ---------------------------------------------------------------------------
# Public Registry class
# ---------------------------------------------------------------------------


class Registry:
    """In-memory registry of SAP OData entity metadata.

    Load once, query many times.  All file I/O is confined to
    :meth:`load` and :meth:`reload`.

    Parameters
    ----------
    registry_path:
        Path to the ``entity_registry.json`` file.  The optional
        ``entity_aliases.json`` and ``field_index.json`` files are
        expected in the same directory.

    Examples
    --------
    Typical usage::

        registry = Registry.from_service("sales")
        entry = registry.get_entity("SalesOrder")
        keys = registry.get_keys("SalesOrder")

    Factory methods:

    - :meth:`from_service` — loads by service name using the default
      Explorer output path.
    - :meth:`merged` — merges two or more registries for cross-domain
      agents.
    """

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------

    def __init__(self, registry_path: pathlib.Path | str) -> None:
        self._registry_path = pathlib.Path(registry_path).resolve()
        self._service_dir = self._registry_path.parent

        # Populated by load()
        self._entries: dict[str, RegistryEntry] = {}
        self._alias_map: dict[str, str] = {}
        self._field_index: dict[str, list[str]] = {}
        self._loaded: bool = False

        self.load()

    # ------------------------------------------------------------------
    # Factory class methods
    # ------------------------------------------------------------------

    @classmethod
    def from_service(
        cls,
        service_name: str,
        base_path: pathlib.Path | str | None = None,
    ) -> "Registry":
        """Create a :class:`Registry` for a named SAP service.

        Parameters
        ----------
        service_name:
            Directory name under the Explorer output root, e.g.
            ``"sales"`` or ``"purchase"``.
        base_path:
            Override for the Explorer output root directory.  When
            ``None``, defaults to ``<repo-root>/sap_explorer/output``.

        Returns
        -------
        Registry
            A fully loaded registry instance.

        Raises
        ------
        RegistryError
            When the ``entity_registry.json`` file does not exist.
        """
        root = pathlib.Path(base_path).resolve() if base_path else _DEFAULT_BASE_PATH
        registry_file = root / service_name / "entity_registry.json"
        if not registry_file.exists():
            raise RegistryError(
                f"entity_registry.json not found for service '{service_name}' "
                f"at path: {registry_file}"
            )
        return cls(registry_file)

    @classmethod
    def merged(cls, *registries: "Registry") -> "Registry":
        """Merge two or more registries into a single in-memory registry.

        Useful for Supervisor Agents that operate across sales and
        purchase domains simultaneously.

        Parameters
        ----------
        *registries:
            Two or more :class:`Registry` instances to merge.

        Returns
        -------
        Registry
            A new registry containing all entities from every source.
            In case of entity-name collisions the last registry wins.

        Raises
        ------
        RegistryError
            When fewer than two registries are supplied.
        """
        if len(registries) < 2:
            raise RegistryError("merged() requires at least two Registry instances.")

        # Use the first registry's path as the nominal path; it is only
        # used for __repr__ and logging purposes.
        instance = object.__new__(cls)
        instance._registry_path = registries[0]._registry_path
        instance._service_dir = registries[0]._service_dir
        instance._entries = {}
        instance._alias_map = {}
        instance._field_index = {}
        instance._loaded = True

        for reg in registries:
            if not reg._loaded:
                reg.load()
            instance._entries.update(reg._entries)
            instance._alias_map.update(reg._alias_map)
            for field_name, entity_list in reg._field_index.items():
                existing = instance._field_index.get(field_name, [])
                merged_list = existing + [
                    e for e in entity_list if e not in existing
                ]
                instance._field_index[field_name] = merged_list

        logger.info(
            "Merged %d registries → %d entities total.",
            len(registries),
            len(instance._entries),
        )
        return instance

    # ------------------------------------------------------------------
    # Load / reload
    # ------------------------------------------------------------------

    def load(self) -> None:
        """Load (or reload) all artefact files from disk into memory.

        Called automatically by ``__init__``.  Safe to call again to
        pick up artefact file changes without creating a new instance.

        Raises
        ------
        RegistryError
            When ``entity_registry.json`` is missing or contains invalid
            JSON.
        """
        path = self._registry_path
        if not path.exists():
            raise RegistryError(
                f"entity_registry.json not found: {path}"
            )

        logger.info("Loading registry from %s", path)

        # 1. Parse entity_registry.json
        raw_registry = self._read_json(path, "entity_registry.json")
        if not isinstance(raw_registry, dict):
            raise RegistryError(
                f"entity_registry.json must be a JSON object, got "
                f"{type(raw_registry).__name__}: {path}"
            )

        entries: dict[str, RegistryEntry] = {}
        for entity_name, blob in raw_registry.items():
            if not isinstance(blob, dict):
                raise RegistryError(
                    f"entity_registry.json: entry '{entity_name}' must be "
                    f"a JSON object."
                )
            entries[entity_name] = _parse_entry(entity_name, blob)

        # 2. Parse entity_aliases.json (optional)
        alias_path = self._service_dir / "entity_aliases.json"
        alias_data: dict[str, list[str]] = {}
        if alias_path.exists():
            raw_aliases = self._read_json(alias_path, "entity_aliases.json")
            if isinstance(raw_aliases, dict):
                alias_data = raw_aliases
            else:
                logger.warning(
                    "entity_aliases.json is not a dict, skipping: %s", alias_path
                )
        else:
            logger.debug("entity_aliases.json not found, alias layer skipped: %s", alias_path)

        # 3. Parse field_index.json (optional)
        field_index_path = self._service_dir / "field_index.json"
        field_index: dict[str, list[str]] = {}
        if field_index_path.exists():
            raw_fi = self._read_json(field_index_path, "field_index.json")
            if isinstance(raw_fi, dict):
                field_index = {k: v for k, v in raw_fi.items() if isinstance(v, list)}
            else:
                logger.warning(
                    "field_index.json is not a dict, skipping: %s", field_index_path
                )
        else:
            logger.debug("field_index.json not found, cross-entity field search disabled: %s", field_index_path)

        # 4. Build in-memory alias map (includes auto-derived aliases)
        alias_map = _build_alias_map(entries, alias_data)

        # 5. Commit atomically
        self._entries = entries
        self._alias_map = alias_map
        self._field_index = field_index
        self._loaded = True

        logger.info(
            "Registry loaded: %d entities, %d alias keys, %d indexed fields.",
            len(entries),
            len(alias_map),
            len(field_index),
        )

    def reload(self) -> None:
        """Re-read all artefact files and refresh the in-memory state.

        Equivalent to calling :meth:`load` on an already-loaded
        instance.  Useful in long-running processes when the Explorer
        re-runs and regenerates its output.
        """
        logger.info("Reloading registry from %s", self._registry_path)
        self.load()

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _read_json(path: pathlib.Path, label: str) -> Any:
        """Read and parse a JSON file, raising :exc:`RegistryError` on failure."""
        try:
            with path.open(encoding="utf-8") as fh:
                return json.load(fh)
        except json.JSONDecodeError as exc:
            raise RegistryError(
                f"Invalid JSON in {label} at {path}: {exc}"
            ) from exc
        except OSError as exc:
            raise RegistryError(
                f"Cannot read {label} at {path}: {exc}"
            ) from exc

    def _resolve_canonical(self, entity: str) -> str:
        """Resolve *entity* to its canonical registry key.

        Accepts any of:
        - Canonical key:   ``SalesOrder_Type``
        - Entity-set name: ``SalesOrder``
        - Lower-case:      ``salesorder``
        - Natural language: ``sales order``
        - Short alias:     ``SO``
        - Alias variants from ``entity_aliases.json``

        Returns
        -------
        str
            The canonical registry key.

        Raises
        ------
        EntityNotFoundInRegistry
        """
        # Try exact match first (fast path for well-typed callers)
        if entity in self._entries:
            return entity

        # Try alias map (case-insensitive)
        normalised = entity.strip().lower()
        if normalised in self._alias_map:
            return self._alias_map[normalised]

        raise EntityNotFoundInRegistry(
            f"Entity '{entity}' not found in registry. "
            f"Available entities: {sorted(self._entries.keys())}"
        )

    # ------------------------------------------------------------------
    # Entity existence and listing
    # ------------------------------------------------------------------

    def list_entities(self) -> list[str]:
        """Return a sorted list of all canonical entity names.

        Returns
        -------
        list[str]
            Canonical registry keys, e.g. ``["SalesOrder_Type", ...]``.
        """
        return sorted(self._entries.keys())

    def entity_exists(self, entity: str) -> bool:
        """Return ``True`` when *entity* resolves to a known entity.

        Does not raise; intended for conditional checks.

        Parameters
        ----------
        entity:
            Any supported alias, entity-set name, or canonical key.
        """
        try:
            self._resolve_canonical(entity)
            return True
        except EntityNotFoundInRegistry:
            return False

    def supports_entity(self, entity: str) -> bool:
        """Alias for :meth:`entity_exists` — preferred name in tool code."""
        return self.entity_exists(entity)

    # ------------------------------------------------------------------
    # Entity retrieval
    # ------------------------------------------------------------------

    def get_entity(self, entity: str) -> RegistryEntry:
        """Return the full :class:`RegistryEntry` for *entity*.

        Parameters
        ----------
        entity:
            Any supported alias, entity-set name, or canonical key.

        Returns
        -------
        RegistryEntry

        Raises
        ------
        EntityNotFoundInRegistry
        """
        canonical = self._resolve_canonical(entity)
        return self._entries[canonical]

    # ------------------------------------------------------------------
    # Key / property / navigation accessors
    # ------------------------------------------------------------------

    def get_keys(self, entity: str) -> tuple[str, ...]:
        """Return the key field names for *entity*.

        Parameters
        ----------
        entity:
            Any supported alias, entity-set name, or canonical key.

        Returns
        -------
        tuple[str, ...]
            E.g. ``("SalesOrder",)`` or ``("PurchaseOrder", "PurchaseOrderItem")``.

        Raises
        ------
        EntityNotFoundInRegistry
        """
        return self.get_entity(entity).keys

    def get_properties(self, entity: str) -> tuple[PropertyMeta, ...]:
        """Return all property metadata for *entity*.

        Parameters
        ----------
        entity:
            Any supported alias, entity-set name, or canonical key.

        Returns
        -------
        tuple[PropertyMeta, ...]

        Raises
        ------
        EntityNotFoundInRegistry
        """
        return self.get_entity(entity).properties

    def get_navigation(self, entity: str) -> tuple[NavigationMeta, ...]:
        """Return all navigation property metadata for *entity*.

        Parameters
        ----------
        entity:
            Any supported alias, entity-set name, or canonical key.

        Returns
        -------
        tuple[NavigationMeta, ...]

        Raises
        ------
        EntityNotFoundInRegistry
        """
        return self.get_entity(entity).navigation

    # ------------------------------------------------------------------
    # Alias and resolution
    # ------------------------------------------------------------------

    def get_aliases(self, entity: str) -> list[str]:
        """Return every alias string that resolves to *entity*.

        Parameters
        ----------
        entity:
            Any supported alias, entity-set name, or canonical key.

        Returns
        -------
        list[str]
            All alias strings (including the canonical key and the
            entity-set name), sorted alphabetically.

        Raises
        ------
        EntityNotFoundInRegistry
        """
        canonical = self._resolve_canonical(entity)
        return sorted(
            alias for alias, target in self._alias_map.items() if target == canonical
        )

    def resolve_alias(self, alias: str) -> str:
        """Resolve *alias* to the canonical entity name (registry key).

        Parameters
        ----------
        alias:
            Any supported alias, entity-set name, or canonical key.

        Returns
        -------
        str
            The canonical registry key, e.g. ``"SalesOrder_Type"``.

        Raises
        ------
        EntityNotFoundInRegistry
        """
        return self._resolve_canonical(alias)

    # ------------------------------------------------------------------
    # Field lookup
    # ------------------------------------------------------------------

    def field_exists(self, field_name: str) -> bool:
        """Return ``True`` when *field_name* exists in any known entity.

        Searches both the ``field_index.json`` (when loaded) and the
        in-memory property lists of all entries.

        Parameters
        ----------
        field_name:
            Exact OData property name (case-sensitive).
        """
        if field_name in self._field_index:
            return True
        return any(
            entry.get_property(field_name) is not None
            for entry in self._entries.values()
        )

    def find_field(self, field_name: str) -> list[str]:
        """Return all entity names that contain *field_name*.

        Uses ``field_index.json`` when available for O(1) lookup; falls
        back to a linear scan of all entity properties otherwise.

        Parameters
        ----------
        field_name:
            Exact OData property name (case-sensitive).

        Returns
        -------
        list[str]
            Sorted list of canonical entity names that expose this field.
            Empty list when no entity contains the field.
        """
        if field_name in self._field_index:
            return sorted(self._field_index[field_name])

        # Fallback: linear scan
        return sorted(
            name
            for name, entry in self._entries.items()
            if entry.get_property(field_name) is not None
        )

    # ------------------------------------------------------------------
    # Capability lookup
    # ------------------------------------------------------------------

    def supports_operation(
        self,
        entity: str,
        operation: str,
    ) -> bool:
        """Return ``True`` when *entity* supports *operation*.

        Parameters
        ----------
        entity:
            Any supported alias, entity-set name, or canonical key.
        operation:
            One of ``"get"``, ``"post"``, ``"patch"``, ``"delete"``
            (case-insensitive).

        Returns
        -------
        bool

        Raises
        ------
        EntityNotFoundInRegistry
            When the entity cannot be resolved.
        CapabilityNotSupported
            When *operation* is not a recognised operation name.
        """
        op = operation.lower()
        if op not in _VALID_OPERATIONS:
            raise CapabilityNotSupported(
                f"'{operation}' is not a valid operation. "
                f"Valid operations: {sorted(_VALID_OPERATIONS)}"
            )
        entry = self.get_entity(entity)
        return entry.supports(op)  # type: ignore[arg-type]

    def find_entities_by_capability(self, capability: str) -> list[str]:
        """Return all entity names that support *capability*.

        Parameters
        ----------
        capability:
            One of ``"get"``, ``"post"``, ``"patch"``, ``"delete"``
            (case-insensitive).

        Returns
        -------
        list[str]
            Sorted list of canonical entity names.

        Raises
        ------
        CapabilityNotSupported
            When *capability* is not recognised.
        """
        op = capability.lower()
        if op not in _VALID_OPERATIONS:
            raise CapabilityNotSupported(
                f"'{capability}' is not a valid capability. "
                f"Valid capabilities: {sorted(_VALID_OPERATIONS)}"
            )
        return sorted(
            name
            for name, entry in self._entries.items()
            if entry.supports(op)  # type: ignore[arg-type]
        )

    # ------------------------------------------------------------------
    # Tag-based lookup
    # ------------------------------------------------------------------

    def find_entities_by_tag(self, tag: str) -> list[str]:
        """Return entities whose canonical name or entity-set name contains *tag*.

        Case-insensitive substring search.  Useful for Supervisor Agents
        that need to discover relevant entities from a natural-language
        description.

        Parameters
        ----------
        tag:
            Free-text substring to search for (case-insensitive).

        Returns
        -------
        list[str]
            Sorted list of canonical entity names where either the
            canonical key or the entity-set name contains *tag*.
        """
        tag_lower = tag.lower()
        return sorted(
            name
            for name, entry in self._entries.items()
            if tag_lower in name.lower() or tag_lower in entry.entity_set.lower()
        )

    # ------------------------------------------------------------------
    # Dunder methods
    # ------------------------------------------------------------------

    def __len__(self) -> int:
        return len(self._entries)

    def __contains__(self, entity: str) -> bool:
        return self.entity_exists(entity)

    def __repr__(self) -> str:
        return (
            f"Registry(path={self._registry_path!s}, "
            f"entities={len(self._entries)}, "
            f"loaded={self._loaded})"
        )


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------

__all__: list[str] = [
    "PropertyMeta",
    "NavigationMeta",
    "RegistryEntry",
    "Registry",
]
