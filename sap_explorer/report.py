"""Documentation and summary generation for explored SAP OData services."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from sap_explorer.metadata import Operation, ServiceMetadata


@dataclass(slots=True, frozen=True)
class ServiceReportContext:
    """Inputs required to generate service documentation."""

    service_name: str
    metadata: ServiceMetadata
    registry: Mapping[str, Mapping[str, Any]]
    field_index: Mapping[str, list[str]] | None = None
    entity_aliases: Mapping[str, list[str]] | None = None


class ReportGenerator:
    """Generates Markdown and text reports for explored services."""

    def write_service_reports(self, context: ServiceReportContext, output_folder: Path) -> None:
        """Write report.md and summary.txt for a single SAP service."""

        output_folder.mkdir(parents=True, exist_ok=True)
        (output_folder / "report.md").write_text(
            self.render_service_report(context),
            encoding="utf-8",
        )
        (output_folder / "summary.txt").write_text(
            self.render_summary(context),
            encoding="utf-8",
        )

    def write_project_summary(
        self,
        service_contexts: list[ServiceReportContext],
        failed_services: Mapping[str, str],
        output_file: Path,
    ) -> None:
        """Write a project-level Markdown summary across all configured services."""

        output_file.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            "# SAP OData Explorer Project Summary",
            "",
            f"Processed services: {len(service_contexts)}",
            f"Failed services: {len(failed_services)}",
            "",
            "## Services",
            "",
        ]

        for context in service_contexts:
            searchable_fields = len(context.field_index) if context.field_index else 0
            alias_count = sum(len(v) for v in context.entity_aliases.values()) if context.entity_aliases else 0
            lines.extend(
                [
                    f"### {context.service_name}",
                    "",
                    f"- Entity sets: {len(context.metadata.entity_sets)}",
                    f"- Entity types: {len(context.metadata.entity_types)}",
                    f"- Fields: {self._field_count(context.metadata)}",
                    f"- Searchable field index entries: {searchable_fields}",
                    f"- Entity aliases: {alias_count}",
                    f"- Actions: {len(context.metadata.actions)}",
                    f"- Functions: {len(context.metadata.functions)}",
                    "",
                ]
            )

        if failed_services:
            lines.extend(["## Failed Services", ""])
            for service_name, error in failed_services.items():
                lines.append(f"- {service_name}: {error}")
            lines.append("")

        output_file.write_text("\n".join(lines), encoding="utf-8")

    def render_service_report(self, context: ServiceReportContext) -> str:
        """Render detailed Markdown documentation for one service."""

        metadata = context.metadata
        searchable_fields = len(context.field_index) if context.field_index else 0
        alias_count = sum(len(v) for v in context.entity_aliases.values()) if context.entity_aliases else 0

        lines = [
            f"# {context.service_name} OData Service Report",
            "",
            "## Overview",
            "",
            f"- Entity sets: {len(metadata.entity_sets)}",
            f"- Entity types: {len(metadata.entity_types)}",
            f"- Fields: {self._field_count(metadata)}",
            f"- Searchable field index entries: {searchable_fields}",
            f"- Entity aliases: {alias_count}",
            f"- Complex types: {len(metadata.complex_types)}",
            f"- Enum types: {len(metadata.enum_types)}",
            f"- Actions: {len(metadata.actions)}",
            f"- Functions: {len(metadata.functions)}",
            "",
            "## Entity Registry",
            "",
            "| Entity | Entity Set | Keys | Fields | Navigation Targets | GET |",
            "| --- | --- | --- | ---: | --- | --- |",
        ]

        for entity_name, entry in sorted(context.registry.items()):
            keys = ", ".join(entry.get("keys", [])) or "-"
            nav_entries = entry.get("navigation", [])
            # navigation entries are now dicts; render as "name → target_entity"
            nav_parts: list[str] = []
            for nav in nav_entries:
                if isinstance(nav, dict):
                    label = nav.get("name", "")
                    target = nav.get("target_entity", "")
                    if target:
                        label = f"{label} → {target}"
                    nav_parts.append(label)
                else:
                    nav_parts.append(str(nav))
            navigation_str = ", ".join(nav_parts) or "-"
            properties = entry.get("properties", [])
            supports_get = "yes" if entry.get("supports_get") else "no"
            lines.append(
                f"| {entity_name} | {entry.get('entity_set', '')} | {keys} | "
                f"{len(properties)} | {navigation_str} | {supports_get} |"
            )

        # Property metadata summary
        lines.extend(["", "## Property Metadata Summary", ""])
        lines.extend(self._render_property_summary(context.registry))

        lines.extend(["", "## Actions", ""])
        lines.extend(self._render_operations(metadata.actions))
        lines.extend(["", "## Functions", ""])
        lines.extend(self._render_operations(metadata.functions))
        lines.extend(["", "## Capabilities", ""])
        lines.extend(self._render_capabilities(context.registry))
        return "\n".join(lines) + "\n"

    def render_summary(self, context: ServiceReportContext) -> str:
        """Render a concise plain-text service summary."""

        metadata = context.metadata
        searchable_fields = len(context.field_index) if context.field_index else 0
        alias_count = sum(len(v) for v in context.entity_aliases.values()) if context.entity_aliases else 0
        return "\n".join(
            [
                f"Service: {context.service_name}",
                f"Entity sets: {len(metadata.entity_sets)}",
                f"Entity types: {len(metadata.entity_types)}",
                f"Fields: {self._field_count(metadata)}",
                f"Searchable field index entries: {searchable_fields}",
                f"Entity aliases: {alias_count}",
                f"Actions: {len(metadata.actions)}",
                f"Functions: {len(metadata.functions)}",
            ]
        ) + "\n"

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _render_property_summary(self, registry: Mapping[str, Mapping[str, Any]]) -> list[str]:
        """Render a table of property type distributions per entity."""

        if not registry:
            return ["No entities discovered."]

        lines = [
            "| Entity | Total Fields | Nullable | Non-Nullable | String | Numeric | Date/Time |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for entity_name, entry in sorted(registry.items()):
            properties = entry.get("properties", [])
            total = len(properties)
            nullable_count = 0
            string_count = 0
            numeric_count = 0
            datetime_count = 0
            for prop in properties:
                if isinstance(prop, dict):
                    if prop.get("nullable", True):
                        nullable_count += 1
                    t = prop.get("type", "")
                    if "String" in t or "Guid" in t or "Binary" in t:
                        string_count += 1
                    elif any(x in t for x in ("Int", "Decimal", "Double", "Single", "Float", "Byte", "SByte")):
                        numeric_count += 1
                    elif any(x in t for x in ("Date", "Time", "Duration", "Offset")):
                        datetime_count += 1
            non_nullable = total - nullable_count
            lines.append(
                f"| {entity_name} | {total} | {nullable_count} | {non_nullable} | "
                f"{string_count} | {numeric_count} | {datetime_count} |"
            )
        return lines

    def _render_operations(self, operations: tuple[Operation, ...]) -> list[str]:
        """Render operation details as Markdown bullets."""

        if not operations:
            return ["No operations discovered."]

        lines: list[str] = []
        for operation in operations:
            parameters = ", ".join(
                f"{parameter.name}: {parameter.type_name}"
                for parameter in operation.parameters
            ) or "none"
            return_type = operation.return_type or "none"
            lines.append(
                f"- `{operation.qualified_name}` "
                f"(bound: {str(operation.is_bound).lower()}, parameters: {parameters}, returns: {return_type})"
            )
        return lines

    def _render_capabilities(self, registry: Mapping[str, Mapping[str, Any]]) -> list[str]:
        """Render entity capability flags."""

        if not registry:
            return ["No capabilities discovered."]

        lines = ["| Entity | GET | POST | PATCH | DELETE |", "| --- | --- | --- | --- | --- |"]
        for entity_name, entry in sorted(registry.items()):
            capabilities = entry.get("capabilities", {})
            lines.append(
                f"| {entity_name} | "
                f"{self._yes_no(capabilities.get('get'))} | "
                f"{self._yes_no(capabilities.get('post'))} | "
                f"{self._yes_no(capabilities.get('patch'))} | "
                f"{self._yes_no(capabilities.get('delete'))} |"
            )
        return lines

    def _field_count(self, metadata: ServiceMetadata) -> int:
        """Count all structural fields on entity types."""

        return sum(len(entity_type.properties) for entity_type in metadata.entity_types)

    def _yes_no(self, value: object) -> str:
        """Render a truthy capability as text."""

        return "yes" if value else "no"
