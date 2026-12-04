"""Portal connectors, one per portal type."""

from __future__ import annotations

from typing import Any

from infradb.connectors import arcgis_hub, opendatasoft
from infradb.connectors.arcgis_hub import ArcgisHubConnector
from infradb.connectors.base import Connector, DatasetInfo
from infradb.connectors.opendatasoft import OpendatasoftConnector
from infradb.settings import Portal


def connector_for(portal: Portal) -> Connector:
    if portal.type == "opendatasoft":
        return OpendatasoftConnector(portal)
    return ArcgisHubConnector(portal)


def describe(portal: Portal, dataset_id: str, record: dict[str, Any]) -> DatasetInfo:
    """Map a saved metadata record to the common fields. Needs no network and no key."""
    module = opendatasoft if portal.type == "opendatasoft" else arcgis_hub
    return module.describe(portal, dataset_id, record)
