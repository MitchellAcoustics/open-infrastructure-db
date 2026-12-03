"""ArcGIS Hub portals."""

from __future__ import annotations

from pathlib import Path

from infradb.connectors.base import CatalogueEntry, DatasetState, FetchPlan
from infradb.settings import Portal


class ArcgisHubConnector:
    def __init__(self, portal: Portal) -> None:
        self.portal = portal

    def list_entries(self) -> list[CatalogueEntry]:
        raise NotImplementedError

    def state(self, dataset_id: str) -> DatasetState:
        raise NotImplementedError

    def fetch_plan(self, dataset_id: str) -> FetchPlan:
        raise NotImplementedError

    def download(self, dataset_id: str, plan: FetchPlan, target: Path) -> None:
        raise NotImplementedError
