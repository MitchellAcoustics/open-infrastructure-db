"""Portal connectors, one per portal type."""

from __future__ import annotations

from types import ModuleType
from typing import Any

from infradb.connectors import arcgis_hub, opendatasoft
from infradb.connectors.arcgis_hub import ArcgisHubConnector
from infradb.connectors.base import Connector, DatasetInfo
from infradb.connectors.opendatasoft import OpendatasoftConnector
from infradb.settings import Portal


def _module(portal: Portal) -> ModuleType:
    """The connector module for a portal's type: the one place that maps type to code."""
    return opendatasoft if portal.type == "opendatasoft" else arcgis_hub


def connector_for(portal: Portal) -> Connector:
    if _module(portal) is opendatasoft:
        return OpendatasoftConnector(portal)
    return ArcgisHubConnector(portal)


def describe(portal: Portal, dataset_id: str, record: dict[str, Any]) -> DatasetInfo:
    """Map a saved metadata record to the common fields. Needs no network and no key."""
    return _module(portal).describe(portal, dataset_id, record)
