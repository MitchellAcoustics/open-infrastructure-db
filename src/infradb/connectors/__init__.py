"""Portal connectors, one per portal type."""

from __future__ import annotations

from infradb.connectors.arcgis_hub import ArcgisHubConnector
from infradb.connectors.base import Connector
from infradb.connectors.opendatasoft import OpendatasoftConnector
from infradb.settings import Portal


def connector_for(portal: Portal) -> Connector:
    if portal.type == "opendatasoft":
        return OpendatasoftConnector(portal)
    return ArcgisHubConnector(portal)
