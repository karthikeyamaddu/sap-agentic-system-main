"""Command entry point for exploring configured SAP OData services."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Mapping

from sap_explorer import config
from sap_explorer.client import SAPClient
from sap_explorer.metadata import ODataMetadataParser
from sap_explorer.registry import EntityRegistryBuilder
from sap_explorer.report import ReportGenerator, ServiceReportContext
from sap_explorer.samples import SampleDownloader

logger = logging.getLogger(__name__)


class SAPODataExplorer:
    """Coordinates metadata, samples, registry, and report generation."""

    def __init__(
        self,
        client: SAPClient,
        services: Mapping[str, str],
        output_folder: Path,
        metadata_parser: ODataMetadataParser | None = None,
        sample_downloader: SampleDownloader | None = None,
        registry_builder: EntityRegistryBuilder | None = None,
        report_generator: ReportGenerator | None = None,
    ) -> None:
        """Create the explorer with explicit dependencies."""

        self._client = client
        self._services = services
        self._output_folder = output_folder
        self._metadata_parser = metadata_parser or ODataMetadataParser()
        self._sample_downloader = sample_downloader or SampleDownloader(client)
        self._registry_builder = registry_builder or EntityRegistryBuilder()
        self._report_generator = report_generator or ReportGenerator()

    def run(self) -> None:
        """Explore all configured services and continue when a service fails."""

        self._output_folder.mkdir(parents=True, exist_ok=True)
        service_contexts: list[ServiceReportContext] = []
        failed_services: dict[str, str] = {}

        for service_name, service_path in self._services.items():
            try:
                logger.info("Exploring SAP OData service: %s", service_name)
                service_contexts.append(self._process_service(service_name, service_path))
            except Exception as exc:
                logger.exception("Service exploration failed for %s", service_name)
                failed_services[service_name] = str(exc)

        self._report_generator.write_project_summary(
            service_contexts=service_contexts,
            failed_services=failed_services,
            output_file=self._output_folder / "project_summary.md",
        )

    def _process_service(self, service_name: str, service_path: str) -> ServiceReportContext:
        """Process one configured SAP service."""

        service_output = self._output_folder / service_name
        samples_output = service_output / "samples"
        service_output.mkdir(parents=True, exist_ok=True)
        samples_output.mkdir(parents=True, exist_ok=True)

        metadata_xml = self._client.download_metadata(service_path)
        self._write_text(service_output / "metadata.xml", metadata_xml)

        metadata = self._metadata_parser.parse_xml(metadata_xml)
        self._write_json(service_output / "metadata.json", metadata.to_dict())

        service_document = self._client.download_service_document(service_path)
        self._write_json(service_output / "service_document.json", service_document)

        sample_results = self._sample_downloader.download_samples(
            service_path=service_path,
            entity_sets=metadata.entity_sets,
            output_folder=samples_output,
        )

        registry = self._registry_builder.build(metadata, sample_results)
        self._write_json(service_output / "entity_registry.json", registry)

        capabilities = self._registry_builder.build_capabilities(registry)
        self._write_json(service_output / "capabilities.json", capabilities)

        # Enhancement 3: field index
        field_index = self._registry_builder.build_field_index(registry)
        self._write_json(service_output / "field_index.json", field_index)

        # Enhancement 4: entity aliases
        entity_aliases = self._registry_builder.build_entity_aliases(registry)
        self._write_json(service_output / "entity_aliases.json", entity_aliases)

        context = ServiceReportContext(
            service_name=service_name,
            metadata=metadata,
            registry=registry,
            field_index=field_index,
            entity_aliases=entity_aliases,
        )
        self._report_generator.write_service_reports(context, service_output)
        return context

    def _write_json(self, target_file: Path, payload: Any) -> None:
        """Write a JSON artifact with stable formatting."""

        target_file.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def _write_text(self, target_file: Path, content: str) -> None:
        """Write a UTF-8 text artifact."""

        target_file.write_text(content, encoding="utf-8")


def build_default_explorer() -> SAPODataExplorer:
    """Build an explorer from configuration constants."""

    client = SAPClient(
        host=config.HOST,
        username=config.USERNAME,
        password=config.PASSWORD,
        sap_client=config.SAP_CLIENT,
        verify_ssl=config.VERIFY_SSL,
    )
    return SAPODataExplorer(
        client=client,
        services=config.SERVICES,
        output_folder=config.OUTPUT_FOLDER,
    )


def configure_logging(level: int = logging.INFO) -> None:
    """Configure process-level logging for command-line execution."""

    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
    )


def main() -> None:
    """Run the SAP OData explorer using configured services."""

    configure_logging()
    build_default_explorer().run()


if __name__ == "__main__":
    main()
