"""ArcGIS Hub portals, such as the Stream water-sector hub."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from infradb import http, progress
from infradb.connectors.base import (
    BNG,
    CatalogueEntry,
    DatasetState,
    FetchPlan,
    FormatError,
    choose_format,
)
from infradb.settings import UNKNOWN_COMPANY, Portal

SEARCH = "/api/search/v1/collections/dataset/items"
# Where ArcGIS Online serves the file behind a file-type item (a CSV, for example).
CONTENT_URL = "https://www.arcgis.com/sharing/rest/content/items"
PAGE = 100
DEFAULT_QUERY_PAGE = 2000
LISTING_WORKERS = 8


def _stamp(milliseconds: Any) -> str | None:
    if not isinstance(milliseconds, int | float):
        return None
    return datetime.fromtimestamp(milliseconds / 1000, UTC).isoformat()


class ArcgisHubConnector:
    def __init__(self, portal: Portal) -> None:
        self.portal = portal
        self._client = http.client_for(portal)
        # Feature services and files live on hosts named in item metadata, not on the hub.
        self._services = http.keyless_client(timeout=300)

    def list_entries(self) -> list[CatalogueEntry]:
        items: list[dict[str, Any]] = []
        start = 1
        while True:
            page = http.get_json(
                self._client,
                self.portal,
                SEARCH,
                # The hub rejects a listing without sortBy.
                {"limit": PAGE, "startindex": start, "sortBy": "-properties.modified"},
            )
            features = page.get("features", [])
            items.extend(features)
            start += len(features)
            if not features or start > page.get("numberMatched", 0):
                break
        progress.step(f"Listing {self.portal.name}: reading the layers of {len(items)} items")
        with ThreadPoolExecutor(LISTING_WORKERS) as pool:
            return [entry for group in pool.map(self._entries_for, items) for entry in group]

    def _entries_for(self, item: dict[str, Any]) -> list[CatalogueEntry]:
        props = item["properties"]
        common: dict[str, Any] = {
            "portal": self.portal.name,
            "description": props.get("snippet") or "",
            "keywords": list(props.get("tags") or []),
            "licence": props.get("license"),
            "access": props.get("access") or "unknown",
            "company": self._company(props),
            "sector": self.portal.sector,
        }
        kind = props.get("type")
        if kind == "Feature Service" and props.get("url"):
            layers = self._layers(props["url"])
            return [
                CatalogueEntry(
                    dataset_id=f"{item['id']}/{layer['id']}",
                    title=props["title"]
                    if len(layers) == 1
                    else f"{props['title']} - {layer['name']}",
                    fields=[field["name"] for field in layer.get("fields") or []],
                    formats=["geojson"],
                    updated=_stamp((layer.get("editingInfo") or {}).get("dataLastEditDate")),
                    has_geometry=bool(layer.get("geometryType")),
                    **common,
                )
                for layer in layers
            ]
        formats = ["csv"] if kind == "CSV" else [f"unsupported: {kind}"]
        return [
            CatalogueEntry(
                dataset_id=item["id"],
                title=props["title"],
                formats=formats,
                updated=_stamp(props.get("modified")),
                **common,
            )
        ]

    def _company(self, props: dict[str, Any]) -> str:
        text = f"{props.get('source') or ''} {props.get('accessInformation') or ''}".lower()
        for rule in self.portal.companies:
            if any(pattern.lower() in text for pattern in rule.match):
                return rule.name
        return UNKNOWN_COMPANY

    def _layers(self, service_url: str) -> list[dict[str, Any]]:
        try:
            info = self._service_json(f"{service_url}/layers", {"f": "json"})
        except http.PortalError as exc:
            # A service that is private or gone has no layers to list. Any other failure must
            # fail the listing, or its datasets would be recorded as removed from the portal.
            if exc.status is not None and 400 <= exc.status < 500 and exc.status != 429:
                return []
            raise
        return list(info.get("layers") or []) + list(info.get("tables") or [])

    def _service_json(self, url: str, params: dict[str, Any]) -> Any:
        """Read JSON from a feature service, which reports most failures under HTTP 200."""
        payload = http.get_json(self._services, self.portal, url, params)
        if isinstance(payload, dict) and "error" in payload:
            error = payload["error"]
            code = error.get("code") if isinstance(error, dict) else None
            raise http.PortalError(
                f"Portal '{self.portal.name}' could not read {url}: {error}",
                code if isinstance(code, int) else None,
            )
        return payload

    def _item(self, item_id: str) -> dict[str, Any]:
        return http.get_json(self._client, self.portal, f"{SEARCH}/{item_id}")["properties"]

    def _layer(self, dataset_id: str) -> tuple[str, dict[str, Any]]:
        item_id, _, layer_id = dataset_id.partition("/")
        url = f"{self._item(item_id)['url']}/{layer_id}"
        return url, self._service_json(url, {"f": "json"})

    def state(self, dataset_id: str) -> DatasetState:
        if "/" not in dataset_id:
            props = self._item(dataset_id)
            return DatasetState(records_count=None, stamp=_stamp(props.get("modified")))
        url, layer = self._layer(dataset_id)
        count = self._service_json(
            f"{url}/query", {"where": "1=1", "returnCountOnly": "true", "f": "json"}
        )["count"]
        stamp = _stamp((layer.get("editingInfo") or {}).get("dataLastEditDate"))
        return DatasetState(records_count=count, stamp=stamp)

    def needs_key(self, dataset_id: str) -> bool:
        return False  # feature services and files are read without the hub's key

    def fetch_plan(self, dataset_id: str) -> FetchPlan:
        ref = f"{self.portal.name}/{dataset_id}"
        if "/" in dataset_id:
            choose_format(self.portal.formats, ["geojson"], ref)
            return FetchPlan(format="geojsonl", method="download", source_crs=BNG)
        kind = self._item(dataset_id).get("type")
        offered = ["csv"] if kind == "CSV" else []
        try:
            return FetchPlan(
                format=choose_format(self.portal.formats, offered, ref), method="download"
            )
        except FormatError as exc:
            raise FormatError(
                f"Dataset '{ref}' is a {kind}, which is an unsupported format."
            ) from exc

    def download(self, dataset_id: str, plan: FetchPlan, target: Path) -> None:
        if plan.format == "csv":
            response = http.get(self._services, self.portal, f"{CONTENT_URL}/{dataset_id}/data")
            target.write_bytes(response.content)
            return
        url, layer = self._layer(dataset_id)
        page_size = layer.get("maxRecordCount") or DEFAULT_QUERY_PAGE
        offset = 0
        with target.open("w", encoding="utf-8") as out:
            while True:
                page = self._service_json(
                    f"{url}/query",
                    {
                        "where": "1=1",
                        "outFields": "*",
                        "outSR": 27700,
                        "f": "geojson",
                        "orderByFields": layer.get("objectIdField") or "OBJECTID",
                        "resultOffset": offset,
                        "resultRecordCount": page_size,
                    },
                )
                features = page.get("features", [])
                for feature in features:
                    out.write(json.dumps(feature, ensure_ascii=False, separators=(",", ":")))
                    out.write("\n")
                offset += len(features)
                progress.step(f"Downloaded {offset:,} features of {self.portal.name}/{dataset_id}")
                more = (page.get("properties") or {}).get("exceededTransferLimit")
                if not features or not more:
                    return
