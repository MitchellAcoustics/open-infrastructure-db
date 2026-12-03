"""Turn one archived original into a tidied Parquet file and a record of what changed."""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path

import duckdb
from pydantic import BaseModel

from infradb import checks, readers
from infradb.connectors.base import BNG
from infradb.readers import identifier

CSV_TYPES = ("BIGINT", "DOUBLE", "DATE")
# Formats read through GDAL, which adds its own row-number column.
GDAL_FORMATS = ("shp", "geojson", "geojsonl")
GDAL_ROW_ID = "OGC_FID"
_GEOMETRY = re.compile(r"^GEOMETRY(?:\('(?P<crs>[^']+)'\))?$")


class Column(BaseModel):
    published: str
    name: str
    published_type: str
    stored_type: str
    # Why a CSV column stayed text, when it did.
    note: str | None = None


def snake_case(published: str) -> str:
    """Lower-case ASCII snake case, with no leading or trailing underscores."""
    ascii_only = unicodedata.normalize("NFKD", published).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", ascii_only.lower()).strip("_") or "column"


def new_names(published: list[str]) -> list[str]:
    """Tidy names in published order. A repeat gets a numeric suffix."""
    taken: set[str] = set()
    names = []
    for original in published:
        base = snake_case(original)
        name, n = base, 1
        while name in taken:
            n += 1
            name = f"{base}_{n}"
        taken.add(name)
        names.append(name)
    return names


def _geometry_expression(column: str, declared: str | None, recorded: str | None, fmt: str) -> str:
    # GDAL labels every GeoJSON as longitude and latitude, whatever it holds, so for those
    # formats only the reference system recorded at download is trusted.
    source_crs = recorded if fmt in ("geojson", "geojsonl") else declared or recorded
    if source_crs is None:
        raise checks.CheckError(
            f"Column '{column}' holds geometry but its reference system is not recorded."
        )
    plain = f"{identifier(column)}::GEOMETRY"
    if source_crs != BNG:
        plain = f"ST_Transform({plain}, {readers.literal(source_crs)}, {readers.literal(BNG)})"
    return f"({plain})::GEOMETRY({readers.literal(BNG)})"


def _csv_conversion(
    con: duckdb.DuckDBPyConnection, source: str, column: str
) -> tuple[str | None, str | None]:
    """The type a text column can become without changing any value, or why it cannot."""
    col = identifier(column)
    counts = ", ".join(
        f"count(TRY_CAST({col} AS {kind})), "
        f"count(*) FILTER (WHERE CAST(TRY_CAST({col} AS {kind}) AS VARCHAR) = {col})"
        for kind in CSV_TYPES
    )
    filled, *rest = con.execute(f"SELECT count({col}), {counts} FROM {source}").fetchall()[0]
    if filled == 0:
        return None, "no values"
    results = [(kind, rest[2 * n], rest[2 * n + 1]) for n, kind in enumerate(CSV_TYPES)]
    for kind, _, unchanged in results:
        if unchanged == filled:
            return kind, None
    for kind, converts, unchanged in results:
        if converts == filled:
            changed = filled - unchanged
            return None, f"converting to {kind} would change {changed} of {filled} values"
    kind, converts, _ = max(results, key=lambda result: result[1])
    if converts == 0:
        return None, "text"
    return None, f"{filled - converts} of {filled} values are not a valid {kind}"


def tidy_file(
    raw: Path,
    fmt: str,
    source_crs: str | None,
    *,
    company: str,
    portal: str,
    dataset: str,
    retrieved: datetime,
    parquet_out: Path,
    schema_out: Path,
) -> list[Column]:
    """Write the tidied table and its schema file. On a failed check nothing is written."""
    con = readers.connect()
    try:
        source = readers.source(raw, fmt)
        if fmt != "parquet":
            # Parsing text and GDAL formats is slow, and the steps below scan the data often.
            con.execute(f"CREATE TEMP TABLE original AS SELECT * FROM {source}")
            source = "original"
        described = con.execute(f"DESCRIBE SELECT * FROM {source}").fetchall()
        published = [
            (row[0], row[1])
            for row in described
            if not (fmt in GDAL_FORMATS and row[0] == GDAL_ROW_ID)
        ]
        names = new_names([name for name, _ in published])
        expressions, converted, geometries = [], [], []
        notes: dict[str, str | None] = {}
        for (original, kind), name in zip(published, names, strict=True):
            geometry = _GEOMETRY.match(kind)
            if geometry:
                expression = _geometry_expression(original, geometry["crs"], source_crs, fmt)
                geometries.append((original, name))
            elif fmt == "csv":
                target, notes[name] = _csv_conversion(con, source, original)
                expression = identifier(original)
                if target:
                    expression = f"CAST({expression} AS {target})"
                    converted.append((original, name))
            else:
                expression = identifier(original)
            expressions.append(f"{expression} AS {identifier(name)}")
        con.execute(
            f"CREATE TEMP TABLE tidied AS SELECT {', '.join(expressions)}, "
            "?::VARCHAR AS _company, ?::VARCHAR AS _portal, ?::VARCHAR AS _dataset, "
            f"?::TIMESTAMPTZ AS _retrieved FROM {source}",
            [company, portal, dataset, retrieved],
        )
        stored = {row[0]: row[1] for row in con.execute("DESCRIBE SELECT * FROM tidied").fetchall()}
        columns = [
            Column(
                published=original,
                name=name,
                published_type=kind,
                stored_type=stored[name],
                note=notes.get(name),
            )
            for (original, kind), name in zip(published, names, strict=True)
        ]
        checks.tidied(con, source, "tidied", columns, converted, geometries, f"{portal}/{dataset}")
        for target in (parquet_out, schema_out):
            target.parent.mkdir(parents=True, exist_ok=True)
        partial = parquet_out.with_name(parquet_out.name + ".partial")
        try:
            con.execute(f"COPY tidied TO {readers.literal(str(partial))} (FORMAT parquet)")
            partial.replace(parquet_out)
        finally:
            partial.unlink(missing_ok=True)
    finally:
        con.close()
    schema = {"columns": [column.model_dump(exclude_none=True) for column in columns]}
    schema_out.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")
    return columns
