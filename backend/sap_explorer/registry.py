"""Entity registry generation for AI-agent consumption."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol

from sap_explorer.metadata import EntitySet, EntityType, NavigationProperty, Property, ServiceMetadata


class SampleResultLike(Protocol):
    """Minimal sample-result contract required by the registry builder."""

    file_name: str | None
    supports_get: bool


# ---------------------------------------------------------------------------
# Helpers – property & navigation serialisation
# ---------------------------------------------------------------------------

def _property_to_dict(prop: Property) -> dict[str, Any]:
    """Serialize a Property dataclass into a rich metadata dict.

    Only includes optional facets that were actually present in the XML.
    """
    result: dict[str, Any] = {
        "name": prop.name,
        "type": prop.type_name,
        "nullable": prop.nullable,
    }
    if prop.max_length is not None:
        result["maxLength"] = prop.max_length
    if prop.precision is not None:
        result["precision"] = prop.precision
    if prop.scale is not None:
        result["scale"] = prop.scale
    if prop.unicode is not None:
        result["unicode"] = prop.unicode
    if prop.default_value is not None:
        result["defaultValue"] = prop.default_value
    return result


def _navigation_to_dict(
    nav: NavigationProperty,
    entity_set_bindings: Mapping[str, str],
) -> dict[str, Any]:
    """Serialize a NavigationProperty into a rich metadata dict.

    ``entity_set_bindings`` maps navigation property name → target entity set name
    (derived from EntitySet.navigation_property_bindings).
    """
    # Determine whether the navigation target is a Collection
    is_collection = nav.type_name.startswith("Collection(")

    # Resolve target entity set and type name
    target_entity = entity_set_bindings.get(nav.name, "")

    # Strip Collection(...) wrapper to get the bare type name
    raw_type = nav.type_name
    if is_collection:
        inner = raw_type[len("Collection("):-1]
    else:
        inner = raw_type
    # The short type name is the last segment after "."
    target_type = inner.split(".")[-1] if inner else ""

    result: dict[str, Any] = {
        "name": nav.name,
        "target_entity": target_entity,
        "target_type": target_type,
        "collection": is_collection,
    }
    if nav.partner:
        result["partner"] = nav.partner
    if nav.referential_constraints:
        result["referential_constraints"] = [
            {
                "property": rc.property_name,
                "referenced_property": rc.referenced_property,
            }
            for rc in nav.referential_constraints
        ]
    return result


# ---------------------------------------------------------------------------
# Alias generation helpers
# ---------------------------------------------------------------------------

def _camel_to_words(name: str) -> list[str]:
    """Split a CamelCase identifier into lowercase words.

    Examples:
        SalesOrder        -> ["sales", "order"]
        SalesOrderItem    -> ["sales", "order", "item"]
        PurchaseOrderItem -> ["purchase", "order", "item"]
    """
    # Insert a space before each uppercase letter that follows a lowercase letter
    # or before an uppercase letter that is followed by a lowercase letter (handles
    # sequences like "PO" in "POItem").
    spaced = re.sub(r"(?<=[a-z0-9])([A-Z])", r" \1", name)
    spaced = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", spaced)
    return [w.lower() for w in spaced.split() if w]


_KNOWN_ABBREVIATIONS: dict[str, str] = {
    # Map of leading-word patterns to their abbreviation prefix
    "sales order": "SO",
    "purchase order": "PO",
}


def _generate_abbreviation(words: list[str]) -> str | None:
    """Return an obvious abbreviation for a multi-word entity name, or None."""
    # Check known patterns on the first two words
    if len(words) >= 2:
        prefix = f"{words[0]} {words[1]}"
        abbrev = _KNOWN_ABBREVIATIONS.get(prefix)
        if abbrev:
            # For entities like SalesOrderItem, produce "SO Item"
            suffix_words = words[2:]
            if suffix_words:
                return f"{abbrev} {' '.join(w.capitalize() for w in suffix_words)}"
            return abbrev
    return None


def generate_aliases(entity_name: str) -> list[str]:
    """Generate a sorted, deduplicated list of lowercase aliases for an entity name.

    Produces:
    - singular (lowercase, spaced)
    - plural (lowercase, spaced + 's')
    - abbreviation when obvious (e.g. SO, PO, SO Item, PO Item)
    """
    words = _camel_to_words(entity_name)
    if not words:
        return []

    singular = " ".join(words)
    plural = singular + "s"

    aliases: list[str] = [singular, plural]

    abbrev = _generate_abbreviation(words)
    if abbrev:
        aliases.append(abbrev.lower())
        aliases.append(abbrev.lower() + "s")

    # Deduplicate preserving order, then sort alphabetically
    seen: set[str] = set()
    unique: list[str] = []
    for alias in aliases:
        if alias not in seen:
            seen.add(alias)
            unique.append(alias)
    unique.sort()
    return unique


# ---------------------------------------------------------------------------
# Registry entry
# ---------------------------------------------------------------------------

@dataclass(slots=True, frozen=True)
class EntityRegistryEntry:
    """Agent-friendly description of an OData entity set."""

    entity_set: str
    entity_type: str
    keys: tuple[str, ...] = ()
    properties: tuple[dict[str, Any], ...] = ()
    navigation: tuple[dict[str, Any], ...] = ()
    sample_file: str | None = None
    supports_get: bool = False
    capabilities: Mapping[str, bool] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert the registry entry into a JSON-serializable dictionary."""

        return {
            "entity_set": self.entity_set,
            "entity_type": self.entity_type,
            "keys": list(self.keys),
            "properties": list(self.properties),
            "navigation": list(self.navigation),
            "sample_file": self.sample_file,
            "supports_get": self.supports_get,
            "capabilities": dict(self.capabilities),
        }


# ---------------------------------------------------------------------------
# Registry builder
# ---------------------------------------------------------------------------

class EntityRegistryBuilder:
    """Builds a registry JSON document from metadata and sample results."""

    def build(
        self,
        metadata: ServiceMetadata,
        sample_results: Mapping[str, SampleResultLike],
    ) -> dict[str, dict[str, Any]]:
        """Build an entity registry keyed by entity type short name."""

        entity_types = metadata.entity_types_by_qualified_name()
        registry: dict[str, dict[str, Any]] = {}

        for entity_set in metadata.entity_sets:
            entity_type = entity_types.get(entity_set.entity_type)
            sample_result = sample_results.get(entity_set.name)
            entry = self._build_entry(entity_set, entity_type, sample_result)
            registry[self._registry_key(entity_set, entity_type)] = entry.to_dict()

        return registry

    def build_capabilities(
        self,
        registry: Mapping[str, Mapping[str, Any]],
    ) -> dict[str, dict[str, bool]]:
        """Extract capability flags for each registry entry."""

        return {
            key: dict(value.get("capabilities", {}))
            for key, value in registry.items()
        }

    def build_field_index(
        self,
        registry: Mapping[str, Mapping[str, Any]],
    ) -> dict[str, list[str]]:
        """Build a field→[entity, ...] index from the registry.

        Returns a dict sorted alphabetically by field name.  Each value is a
        sorted, deduplicated list of entity names that contain that field.
        """
        index: dict[str, set[str]] = {}
        for entity_name, entry in registry.items():
            for prop in entry.get("properties", []):
                # properties are now dicts; support legacy plain-string entries too
                field_name: str = prop["name"] if isinstance(prop, dict) else prop
                index.setdefault(field_name, set()).add(entity_name)

        return {
            field_name: sorted(entities)
            for field_name, entities in sorted(index.items())
        }

    def build_entity_aliases(
        self,
        registry: Mapping[str, Mapping[str, Any]],
        existing: Mapping[str, list[str]] | None = None,
    ) -> dict[str, list[str]]:
        """Generate entity aliases for every entity in the registry.

        Merges with ``existing`` aliases when provided (never overwrites).
        Returns a dict sorted alphabetically by entity name.
        """
        result: dict[str, list[str]] = {}

        # Carry over any pre-existing aliases untouched
        if existing:
            for entity_name, aliases in existing.items():
                result[entity_name] = list(aliases)

        for entity_name in registry:
            new_aliases = generate_aliases(entity_name)
            if entity_name in result:
                # Merge without overwriting; just add missing aliases
                combined = set(result[entity_name]) | set(new_aliases)
                result[entity_name] = sorted(combined)
            else:
                result[entity_name] = new_aliases

        return dict(sorted(result.items()))

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _build_entry(
        self,
        entity_set: EntitySet,
        entity_type: EntityType | None,
        sample_result: SampleResultLike | None,
    ) -> EntityRegistryEntry:
        """Build one registry entry."""

        supports_get = sample_result.supports_get if sample_result else False
        sample_file = f"samples/{sample_result.file_name}" if sample_result and sample_result.file_name else None
        keys = entity_type.keys if entity_type else ()

        # Build a name→target_entity_set map from the entity set's navigation bindings
        binding_map: dict[str, str] = {}
        for binding in entity_set.navigation_property_bindings:
            path = binding.get("path", "")
            target = binding.get("target", "")
            if path and target:
                # target may be qualified as "Namespace/EntitySetName" – take the last segment
                binding_map[path] = target.split("/")[-1]

        if entity_type:
            properties: tuple[dict[str, Any], ...] = tuple(
                _property_to_dict(p) for p in entity_type.properties
            )
            navigation: tuple[dict[str, Any], ...] = tuple(
                _navigation_to_dict(n, binding_map) for n in entity_type.navigation_properties
            )
        else:
            properties = ()
            # Fallback: synthesise minimal navigation dicts from the entity set bindings
            navigation = tuple(
                {
                    "name": binding.get("path", ""),
                    "target_entity": binding.get("target", "").split("/")[-1],
                    "target_type": "",
                    "collection": False,
                }
                for binding in entity_set.navigation_property_bindings
                if binding.get("path", "")
            )

        return EntityRegistryEntry(
            entity_set=entity_set.name,
            entity_type=entity_set.entity_type,
            keys=keys,
            properties=properties,
            navigation=navigation,
            sample_file=sample_file,
            supports_get=supports_get,
            capabilities={
                "get": supports_get,
                "post": True,
                "patch": bool(keys),
                "delete": bool(keys),
            },
        )

    def _registry_key(self, entity_set: EntitySet, entity_type: EntityType | None) -> str:
        """Choose a stable, readable registry key.

        Strips the SAP-generated ``_Type`` suffix so that downstream consumers
        (field index, aliases, report) use clean business names like
        ``PurchaseOrder`` instead of ``PurchaseOrder_Type``.
        """
        raw = entity_type.name if entity_type else entity_set.name
        if raw.endswith("_Type"):
            return raw[: -len("_Type")]
        return raw
