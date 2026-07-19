"""OData V4 metadata parsing into structured Python objects."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Mapping
import xml.etree.ElementTree as ET


EDMX_NAMESPACE = "http://docs.oasis-open.org/odata/ns/edmx"
EDM_NAMESPACE = "http://docs.oasis-open.org/odata/ns/edm"
NAMESPACES: Mapping[str, str] = MappingProxyType({"edmx": EDMX_NAMESPACE, "edm": EDM_NAMESPACE})


@dataclass(slots=True, frozen=True)
class Property:
    """Represents an OData structural property."""

    name: str
    type_name: str
    nullable: bool = True
    max_length: str | None = None
    precision: str | None = None
    scale: str | None = None
    unicode: bool | None = None
    default_value: str | None = None


@dataclass(slots=True, frozen=True)
class ReferentialConstraint:
    """Represents a referential constraint on a navigation property."""

    property_name: str
    referenced_property: str


@dataclass(slots=True, frozen=True)
class NavigationProperty:
    """Represents an OData navigation property."""

    name: str
    type_name: str
    nullable: bool = True
    partner: str | None = None
    referential_constraints: tuple[ReferentialConstraint, ...] = ()


@dataclass(slots=True, frozen=True)
class EntityType:
    """Represents an OData entity type."""

    name: str
    namespace: str
    keys: tuple[str, ...] = ()
    properties: tuple[Property, ...] = ()
    navigation_properties: tuple[NavigationProperty, ...] = ()

    @property
    def qualified_name(self) -> str:
        """Return the fully qualified entity type name."""

        return f"{self.namespace}.{self.name}"


@dataclass(slots=True, frozen=True)
class EntitySet:
    """Represents an OData entity set."""

    name: str
    entity_type: str
    navigation_property_bindings: tuple[dict[str, str], ...] = ()


@dataclass(slots=True, frozen=True)
class ComplexType:
    """Represents an OData complex type."""

    name: str
    namespace: str
    properties: tuple[Property, ...] = ()
    navigation_properties: tuple[NavigationProperty, ...] = ()

    @property
    def qualified_name(self) -> str:
        """Return the fully qualified complex type name."""

        return f"{self.namespace}.{self.name}"


@dataclass(slots=True, frozen=True)
class EnumMember:
    """Represents an OData enum member."""

    name: str
    value: str | None = None


@dataclass(slots=True, frozen=True)
class EnumType:
    """Represents an OData enum type."""

    name: str
    namespace: str
    members: tuple[EnumMember, ...] = ()
    is_flags: bool = False

    @property
    def qualified_name(self) -> str:
        """Return the fully qualified enum type name."""

        return f"{self.namespace}.{self.name}"


@dataclass(slots=True, frozen=True)
class OperationParameter:
    """Represents an action or function parameter."""

    name: str
    type_name: str
    nullable: bool = True


@dataclass(slots=True, frozen=True)
class Operation:
    """Represents an OData action or function."""

    name: str
    namespace: str
    is_bound: bool = False
    entity_set_path: str | None = None
    parameters: tuple[OperationParameter, ...] = ()
    return_type: str | None = None
    return_nullable: bool = True

    @property
    def qualified_name(self) -> str:
        """Return the fully qualified operation name."""

        return f"{self.namespace}.{self.name}"


@dataclass(slots=True, frozen=True)
class ServiceMetadata:
    """Structured representation of an OData service metadata document."""

    entity_types: tuple[EntityType, ...] = ()
    entity_sets: tuple[EntitySet, ...] = ()
    complex_types: tuple[ComplexType, ...] = ()
    enum_types: tuple[EnumType, ...] = ()
    actions: tuple[Operation, ...] = ()
    functions: tuple[Operation, ...] = ()

    def to_dict(self) -> dict[str, object]:
        """Convert metadata dataclasses into JSON-serializable dictionaries."""

        return asdict(self)

    def entity_types_by_qualified_name(self) -> dict[str, EntityType]:
        """Index entity types by fully qualified name."""

        return {entity_type.qualified_name: entity_type for entity_type in self.entity_types}


class ODataMetadataParser:
    """Parser for SAP OData V4 EDMX metadata documents."""

    def parse_file(self, metadata_file: Path) -> ServiceMetadata:
        """Parse metadata from a file path."""

        return self.parse_xml(metadata_file.read_text(encoding="utf-8"))

    def parse_xml(self, metadata_xml: str) -> ServiceMetadata:
        """Parse metadata from raw XML content."""

        root = ET.fromstring(metadata_xml)
        schemas = root.findall(".//edm:Schema", dict(NAMESPACES))

        entity_types: list[EntityType] = []
        entity_sets: list[EntitySet] = []
        complex_types: list[ComplexType] = []
        enum_types: list[EnumType] = []
        actions: list[Operation] = []
        functions: list[Operation] = []

        for schema in schemas:
            namespace = schema.attrib.get("Namespace", "")
            entity_types.extend(self._parse_entity_types(schema, namespace))
            entity_sets.extend(self._parse_entity_sets(schema))
            complex_types.extend(self._parse_complex_types(schema, namespace))
            enum_types.extend(self._parse_enum_types(schema, namespace))
            actions.extend(self._parse_operations(schema, namespace, "Action"))
            functions.extend(self._parse_operations(schema, namespace, "Function"))

        return ServiceMetadata(
            entity_types=tuple(entity_types),
            entity_sets=tuple(entity_sets),
            complex_types=tuple(complex_types),
            enum_types=tuple(enum_types),
            actions=tuple(actions),
            functions=tuple(functions),
        )

    def _parse_entity_types(self, schema: ET.Element, namespace: str) -> list[EntityType]:
        """Parse entity type definitions from a schema."""

        entity_types: list[EntityType] = []
        for entity in schema.findall("edm:EntityType", dict(NAMESPACES)):
            keys = tuple(
                key.attrib["Name"]
                for key in entity.findall("edm:Key/edm:PropertyRef", dict(NAMESPACES))
                if "Name" in key.attrib
            )
            entity_types.append(
                EntityType(
                    name=entity.attrib.get("Name", ""),
                    namespace=namespace,
                    keys=keys,
                    properties=tuple(self._parse_properties(entity)),
                    navigation_properties=tuple(self._parse_navigation_properties(entity)),
                )
            )
        return entity_types

    def _parse_entity_sets(self, schema: ET.Element) -> list[EntitySet]:
        """Parse entity sets from entity containers in a schema."""

        entity_sets: list[EntitySet] = []
        for container in schema.findall("edm:EntityContainer", dict(NAMESPACES)):
            for entity_set in container.findall("edm:EntitySet", dict(NAMESPACES)):
                bindings = tuple(
                    {
                        "path": binding.attrib.get("Path", ""),
                        "target": binding.attrib.get("Target", ""),
                    }
                    for binding in entity_set.findall("edm:NavigationPropertyBinding", dict(NAMESPACES))
                )
                entity_sets.append(
                    EntitySet(
                        name=entity_set.attrib.get("Name", ""),
                        entity_type=entity_set.attrib.get("EntityType", ""),
                        navigation_property_bindings=bindings,
                    )
                )
        return entity_sets

    def _parse_complex_types(self, schema: ET.Element, namespace: str) -> list[ComplexType]:
        """Parse complex type definitions from a schema."""

        return [
            ComplexType(
                name=complex_type.attrib.get("Name", ""),
                namespace=namespace,
                properties=tuple(self._parse_properties(complex_type)),
                navigation_properties=tuple(self._parse_navigation_properties(complex_type)),
            )
            for complex_type in schema.findall("edm:ComplexType", dict(NAMESPACES))
        ]

    def _parse_enum_types(self, schema: ET.Element, namespace: str) -> list[EnumType]:
        """Parse enum type definitions from a schema."""

        enum_types: list[EnumType] = []
        for enum_type in schema.findall("edm:EnumType", dict(NAMESPACES)):
            members = tuple(
                EnumMember(
                    name=member.attrib.get("Name", ""),
                    value=member.attrib.get("Value"),
                )
                for member in enum_type.findall("edm:Member", dict(NAMESPACES))
            )
            enum_types.append(
                EnumType(
                    name=enum_type.attrib.get("Name", ""),
                    namespace=namespace,
                    members=members,
                    is_flags=self._parse_bool(enum_type.attrib.get("IsFlags"), default=False),
                )
            )
        return enum_types

    def _parse_operations(self, schema: ET.Element, namespace: str, tag_name: str) -> list[Operation]:
        """Parse action or function definitions from a schema."""

        operations: list[Operation] = []
        for operation in schema.findall(f"edm:{tag_name}", dict(NAMESPACES)):
            return_type = operation.find("edm:ReturnType", dict(NAMESPACES))
            operations.append(
                Operation(
                    name=operation.attrib.get("Name", ""),
                    namespace=namespace,
                    is_bound=self._parse_bool(operation.attrib.get("IsBound"), default=False),
                    entity_set_path=operation.attrib.get("EntitySetPath"),
                    parameters=tuple(self._parse_operation_parameters(operation)),
                    return_type=return_type.attrib.get("Type") if return_type is not None else None,
                    return_nullable=(
                        self._parse_bool(return_type.attrib.get("Nullable"), default=True)
                        if return_type is not None
                        else True
                    ),
                )
            )
        return operations

    def _parse_properties(self, parent: ET.Element) -> list[Property]:
        """Parse structural properties from an entity or complex type."""

        properties: list[Property] = []
        for property_element in parent.findall("edm:Property", dict(NAMESPACES)):
            attrib = property_element.attrib
            # Only include optional facets when they actually exist in metadata
            unicode_raw = attrib.get("Unicode")
            unicode_val: bool | None = None if unicode_raw is None else self._parse_bool(unicode_raw, default=True)
            properties.append(
                Property(
                    name=attrib.get("Name", ""),
                    type_name=attrib.get("Type", ""),
                    nullable=self._parse_bool(attrib.get("Nullable"), default=True),
                    max_length=attrib.get("MaxLength"),
                    precision=attrib.get("Precision"),
                    scale=attrib.get("Scale"),
                    unicode=unicode_val,
                    default_value=attrib.get("DefaultValue"),
                )
            )
        return properties

    def _parse_navigation_properties(self, parent: ET.Element) -> list[NavigationProperty]:
        """Parse navigation properties from an entity or complex type."""

        nav_properties: list[NavigationProperty] = []
        for navigation in parent.findall("edm:NavigationProperty", dict(NAMESPACES)):
            constraints = tuple(
                ReferentialConstraint(
                    property_name=rc.attrib.get("Property", ""),
                    referenced_property=rc.attrib.get("ReferencedProperty", ""),
                )
                for rc in navigation.findall("edm:ReferentialConstraint", dict(NAMESPACES))
            )
            nav_properties.append(
                NavigationProperty(
                    name=navigation.attrib.get("Name", ""),
                    type_name=navigation.attrib.get("Type", ""),
                    nullable=self._parse_bool(navigation.attrib.get("Nullable"), default=True),
                    partner=navigation.attrib.get("Partner"),
                    referential_constraints=constraints,
                )
            )
        return nav_properties

    def _parse_operation_parameters(self, operation: ET.Element) -> list[OperationParameter]:
        """Parse action or function parameters."""

        return [
            OperationParameter(
                name=parameter.attrib.get("Name", ""),
                type_name=parameter.attrib.get("Type", ""),
                nullable=self._parse_bool(parameter.attrib.get("Nullable"), default=True),
            )
            for parameter in operation.findall("edm:Parameter", dict(NAMESPACES))
        ]

    @staticmethod
    def _parse_bool(value: str | None, *, default: bool) -> bool:
        """Parse OData XML boolean text."""

        if value is None:
            return default
        return value.lower() == "true"
