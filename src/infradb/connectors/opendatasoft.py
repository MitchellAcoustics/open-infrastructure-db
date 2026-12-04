"""Opendatasoft portals (Explore API v2.1)."""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any

from infradb import http
from infradb.connectors.base import (
    WGS84,
    CatalogueEntry,
    ColumnInfo,
    DatasetInfo,
    DatasetState,
    FetchPlan,
    choose_format,
    text,
)
from infradb.settings import NOT_CLASSIFIED, UNKNOWN_COMPANY, Portal

API = "/api/explore/v2.1"
PAGE = 100
GEO_FORMATS = {"shp", "geojson"}
# Fields of the default metadata block that change when the data is reprocessed, not when
# someone edits the metadata. The pointer file already records the data's count and stamp.
VOLATILE_METAS = ("records_count", "data_processed", "metadata_processed", "modified")


def _plain(text: str | None) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*(>|$)", " ", text or ""))).strip()


class OpendatasoftConnector:
    def __init__(self, portal: Portal) -> None:
        self.portal = portal
        self._client = http.client_for(portal)

    def list_entries(self) -> list[CatalogueEntry]:
        entries: list[CatalogueEntry] = []
        offset = 0
        while True:
            page = http.get_json(
                self._client,
                self.portal,
                f"{API}/catalog/datasets",
                {"limit": PAGE, "offset": offset},
            )
            results = page.get("results", [])
            entries.extend(self._entry(record) for record in results)
            offset += len(results)
            if not results or offset >= page.get("total_count", 0):
                return entries

    def state(self, dataset_id: str) -> DatasetState:
        record = http.get_json(self._client, self.portal, f"{API}/catalog/datasets/{dataset_id}")
        if record.get("data_visible") is False:
            raise http.PortalError(
                f"Dataset '{self.portal.name}/{dataset_id}' is listed but its data is not "
                f"readable with this machine's key for portal '{self.portal.name}'. Request "
                f"access on the portal, or set a key that has it: "
                f"infradb keys set {self.portal.name}"
            )
        meta = record["metas"]["default"]
        return DatasetState(
            records_count=meta.get("records_count"), stamp=meta.get("data_processed")
        )

    def needs_key(self, dataset_id: str) -> bool:
        if "Authorization" not in self._client.headers:
            return False  # state() has already shown the data is readable without a key
        with http.keyless_client() as anonymous:
            url = f"{self.portal.url}{API}/catalog/datasets/{dataset_id}"
            try:
                return http.get_json(anonymous, self.portal, url).get("data_visible") is False
            except http.PortalError as exc:
                if exc.status in (401, 403, 404):
                    return True  # not even listed for an anonymous visitor
                raise

    def fetch_plan(self, dataset_id: str) -> FetchPlan:
        exports = http.get_json(
            self._client, self.portal, f"{API}/catalog/datasets/{dataset_id}/exports"
        )
        offered = [link["rel"] for link in exports.get("links", []) if link["rel"] != "self"]
        chosen = choose_format(self.portal.formats, offered, f"{self.portal.name}/{dataset_id}")
        # No query string: DVC drops it, so exports arrive in the portal's default
        # reference system (longitude and latitude) and are transformed when tidied.
        return FetchPlan(
            format=chosen,
            method="import",
            source=f"{API.lstrip('/')}/catalog/datasets/{dataset_id}/exports/{chosen}",
            source_crs=WGS84,
        )

    def download(self, dataset_id: str, plan: FetchPlan, target: Path) -> None:
        raise NotImplementedError("Opendatasoft exports are imported by DVC")

    def metadata_record(self, dataset_id: str) -> dict[str, Any]:
        record = http.get_json(self._client, self.portal, f"{API}/catalog/datasets/{dataset_id}")
        record.pop("data_visible", None)  # describes the key that asked, not the dataset
        default = (record.get("metas") or {}).get("default") or {}
        for name in VOLATILE_METAS:
            default.pop(name, None)
        return record

    def _entry(self, record: dict[str, Any]) -> CatalogueEntry:
        meta = record["metas"]["default"]
        has_geometry = "geo" in (record.get("features") or [])
        formats = [f for f in self.portal.formats if has_geometry or f not in GEO_FORMATS]
        # Some portals state the licence only in the Dublin Core rights field.
        rights = (record["metas"].get("dublin-core") or {}).get("rights")
        licence = meta.get("license") or rights
        return CatalogueEntry(
            portal=self.portal.name,
            dataset_id=record["dataset_id"],
            title=meta.get("title") or record["dataset_id"],
            description=_plain(meta.get("description")),
            fields=[field["name"] for field in record.get("fields") or []],
            keywords=list(meta.get("keyword") or []) + list(meta.get("theme") or []),
            licence=licence,
            access=self._access(licence, meta),
            formats=formats,
            records_count=meta.get("records_count"),
            updated=meta.get("data_processed") or meta.get("modified"),
            company=self.portal.company or UNKNOWN_COMPANY,
            sector=self.portal.sector,
            has_geometry=has_geometry,
            readable=record.get("data_visible"),
        )

    def _access(self, licence: str | None, meta: dict[str, Any]) -> str:
        licence = (licence or "").lower()
        themes = " ".join(meta.get("theme") or []).lower()
        for rule in self.portal.access_rules:
            if rule.licence_contains and rule.licence_contains.lower() not in licence:
                continue
            if rule.theme_contains and rule.theme_contains.lower() not in themes:
                continue
            return rule.value
        return NOT_CLASSIFIED


def describe(portal: Portal, dataset_id: str, record: dict[str, Any]) -> DatasetInfo:
    """Map a saved Opendatasoft record to the common metadata fields."""
    metas = record.get("metas") or {}
    default = metas.get("default") or {}
    dublin = metas.get("dublin-core") or {}
    custom = metas.get("custom") or {}
    subject: list[str] = []
    for source in (default.get("keyword"), default.get("theme"), dublin.get("subject")):
        values = source if isinstance(source, list) else [source]
        subject += [str(v) for v in values if v not in (None, "") and str(v) not in subject]
    coverage = (
        text(dublin.get("spatial"))
        or text(dublin.get("coverage"))
        or text(custom.get("geographic-coverage"))
        or text(default.get("territory"))
    )
    return DatasetInfo(
        title=text(default.get("title")),
        description=text(default.get("description")),
        publisher=text(default.get("publisher")),
        subject=subject,
        coverage=coverage,
        update_frequency=text(default.get("update_frequency"))
        or text(dublin.get("accrualPeriodicity")),
        issued=text(dublin.get("issued")),
        source_url=f"{portal.url}/explore/dataset/{dataset_id}/",
        columns=[
            ColumnInfo(
                published=field["name"],
                label=text(field.get("label")),
                description=text(field.get("description")),
                type=text(field.get("type")),
            )
            for field in record.get("fields") or []
        ],
    )
