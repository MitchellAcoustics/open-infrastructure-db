"""What every portal connector provides."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from infradb.errors import InfradbError
from infradb.settings import Portal

EXTENSIONS = {
    "parquet": "parquet",
    "shp": "shp.zip",
    "geojson": "geojson",
    "geojsonl": "geojsonl",
    "csv": "csv",
}
WGS84 = "OGC:CRS84"
BNG = "EPSG:27700"


class FormatError(InfradbError):
    """A dataset is not published in any format the tool reads."""


class CatalogueEntry(BaseModel):
    portal: str
    dataset_id: str
    title: str
    description: str = ""
    fields: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    licence: str | None = None
    access: str
    formats: list[str] = Field(default_factory=list)
    records_count: int | None = None
    updated: str | None = None
    company: str
    sector: str
    has_geometry: bool = False
    # Whether the key used for the listing could read the data, when the portal says.
    readable: bool | None = None

    @property
    def ref(self) -> str:
        return f"{self.portal}/{self.dataset_id}"


class ColumnInfo(BaseModel):
    """What a portal says about one column, under the column's published name."""

    published: str
    label: str | None = None
    description: str | None = None
    type: str | None = None


class DatasetInfo(BaseModel):
    """A portal's own metadata fields for one dataset, mapped to common names.

    Every value is as the portal published it. A field the portal does not publish is None.
    """

    title: str | None = None
    description: str | None = None
    publisher: str | None = None
    subject: list[str] = Field(default_factory=list)
    coverage: str | None = None
    update_frequency: str | None = None
    issued: str | None = None
    source_url: str | None = None
    columns: list[ColumnInfo] = Field(default_factory=list)


def text(value: object) -> str | None:
    """A published value as text: a list joined with '; ', anything empty as None."""
    if isinstance(value, list):
        value = "; ".join(str(item) for item in value if item not in (None, ""))
    if value in (None, ""):
        return None
    return str(value)


def unique_text(values: Iterable[object]) -> list[str]:
    """Published values as text, in order, without empty values or repeats."""
    return list(dict.fromkeys(str(value) for value in values if value not in (None, "")))


class DatasetState(BaseModel):
    """What the portal says about a dataset right now."""

    records_count: int | None
    stamp: str | None


class FetchPlan(BaseModel):
    """How one dataset's data is fetched."""

    format: str
    method: Literal["import", "download"]
    # For "import": the path under the portal's DVC remote. For "download": unused.
    source: str = ""
    source_crs: str | None = None

    @property
    def extension(self) -> str:
        return EXTENSIONS[self.format]


class Connector(Protocol):
    portal: Portal

    def list_entries(self) -> list[CatalogueEntry]: ...

    def state(self, dataset_id: str) -> DatasetState: ...

    def fetch_plan(self, dataset_id: str) -> FetchPlan: ...

    def download(self, dataset_id: str, plan: FetchPlan, target: Path) -> None: ...

    def metadata_record(self, dataset_id: str) -> dict[str, Any]:
        """The portal's metadata for a dataset, without fields that change when nothing is edited.

        Counters and processing times would make every refresh look like a metadata edit.
        """
        ...

    def needs_key(self, dataset_id: str) -> bool:
        """Whether the dataset's data is unreadable without an API key."""
        ...


def choose_format(preferred: list[str], offered: list[str], dataset: str) -> str:
    """The first format in the portal's preference order that the dataset offers."""
    for name in preferred:
        if name in offered:
            return name
    raise FormatError(
        f"Dataset '{dataset}' offers none of the supported formats ({', '.join(preferred)}). "
        f"It offers: {', '.join(sorted(offered)) or 'nothing'}."
    )
