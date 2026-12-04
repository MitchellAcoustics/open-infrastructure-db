"""Reading archived originals with DuckDB, one reader per download format."""

from __future__ import annotations

from pathlib import Path

import duckdb

# Opendatasoft CSV exports hold whole geometries in one cell.
MAX_LINE_SIZE = 1_000_000_000

# DuckDB 2 writes a file format that tools embedding DuckDB 1.x (editors, database browsers)
# cannot open. Every database file the tool writes uses this older format instead. It is the
# oldest that keeps the reference system in the geometry type.
STORAGE_VERSION = "v1.5.0"


def connect(database: str = ":memory:", read_only: bool = False) -> duckdb.DuckDBPyConnection:
    """A DuckDB connection with the spatial extension loaded."""
    con = duckdb.connect(database, read_only=read_only)
    try:
        con.execute("LOAD spatial")
    except duckdb.Error:
        con.execute("INSTALL spatial; LOAD spatial")
    con.execute("SET geometry_always_xy = true")
    return con


def literal(value: str) -> str:
    """A SQL string literal."""
    return "'" + value.replace("'", "''") + "'"


def identifier(name: str) -> str:
    """A quoted SQL identifier, safe for any published column name."""
    return '"' + name.replace('"', '""') + '"'


def _delimiter(path: Path) -> str:
    with path.open("rb") as handle:
        header = handle.readline()
    return ";" if header.count(b";") > header.count(b",") else ","


def source(path: Path, fmt: str) -> str:
    """A FROM-clause expression that reads the original as published."""
    where = literal(str(path))
    if fmt == "parquet":
        return f"read_parquet({where})"
    if fmt == "csv":
        return (
            f"read_csv({where}, all_varchar = true, header = true, "
            f"delim = {literal(_delimiter(path))}, quote = '\"', escape = '\"', "
            f"max_line_size = {MAX_LINE_SIZE})"
        )
    if fmt == "shp":
        return f"st_read({literal('/vsizip/' + str(path))})"
    if fmt in ("geojson", "geojsonl"):
        return f"st_read({where})"
    raise ValueError(f"No reader for format '{fmt}'")


def count_rows(path: Path, fmt: str) -> int:
    con = connect()
    try:
        return con.execute(f"SELECT count(*) FROM {source(path, fmt)}").fetchall()[0][0]
    finally:
        con.close()
