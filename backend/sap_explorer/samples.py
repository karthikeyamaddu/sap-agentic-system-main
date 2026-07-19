"""Sample data downloader for SAP OData entity sets."""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
from pathlib import Path
from typing import Any

from sap_explorer.client import SAPClient, SAPClientError
from sap_explorer.metadata import EntitySet

logger = logging.getLogger(__name__)


@dataclass(slots=True, frozen=True)
class SampleResult:
    """Result of an entity-set sample download attempt."""

    entity_set: str
    file_name: str | None
    supports_get: bool
    error: str | None = None


class SampleDownloader:
    """Downloads small JSON samples for discovered OData entity sets."""

    def __init__(self, client: SAPClient, top: int = 2) -> None:
        """Create a downloader with an SAP client and row limit."""

        self._client = client
        self._top = top

    def download_samples(
        self,
        service_path: str,
        entity_sets: tuple[EntitySet, ...],
        output_folder: Path,
    ) -> dict[str, SampleResult]:
        """Download sample JSON for every entity set and continue on failures."""

        output_folder.mkdir(parents=True, exist_ok=True)
        results: dict[str, SampleResult] = {}

        for entity_set in entity_sets:
            file_name = f"{entity_set.name}.json"
            try:
                response = self._client.get(
                    service_path=service_path,
                    relative_path=entity_set.name,
                    params={"$top": self._top},
                )
                payload = response.json()
                self._write_json(output_folder / file_name, payload)
                results[entity_set.name] = SampleResult(
                    entity_set=entity_set.name,
                    file_name=file_name,
                    supports_get=True,
                )
            except (SAPClientError, ValueError) as exc:
                logger.warning("Sample download failed for entity set %s: %s", entity_set.name, exc)
                results[entity_set.name] = SampleResult(
                    entity_set=entity_set.name,
                    file_name=None,
                    supports_get=False,
                    error=str(exc),
                )

        return results

    def _write_json(self, target_file: Path, payload: Any) -> None:
        """Write a JSON payload with stable formatting."""

        target_file.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
