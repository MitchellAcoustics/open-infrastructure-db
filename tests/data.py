"""Small data files for tests, built with DuckDB."""

from __future__ import annotations

import tempfile
from pathlib import Path

from infradb import readers


def parquet_bytes(select: str) -> bytes:
    """The Parquet file DuckDB writes for a SELECT statement."""
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "out.parquet"
        con = readers.connect()
        con.execute(f"COPY ({select}) TO '{target}' (FORMAT parquet)")
        con.close()
        return target.read_bytes()


def sites(count: int, start: int = 1) -> bytes:
    """A Parquet file of `count` numbered sites."""
    return parquet_bytes(
        "SELECT i AS site_id, 'Site ' || i AS \"Site Name\" "
        f"FROM range({start}, {start + count}) t(i)"
    )
