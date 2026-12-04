"""Querying a project's database next to the machine-wide catalogue."""

from __future__ import annotations

from pathlib import Path

import duckdb

from infradb import catalogue, project, readers


def connect(root: Path | str | None = None) -> duckdb.DuckDBPyConnection:
    """A read-only connection to a project's database with the catalogue attached as `catalogue`.

    Project tables keep their own names; every catalogued dataset is in `catalogue.datasets`.
    `root` is the project directory, found from the working directory when not given. Close
    the connection before running infradb commands, which cannot use the catalogue while it
    is attached here.
    """
    found = project.find_root(Path(root) if root is not None else None)
    database = found / project.DATABASE
    if not database.exists():
        raise project.ProjectError(f"{found} has no database yet. Build it with: infradb build")
    path = catalogue.prepare()
    con = readers.connect(str(database), read_only=True)
    try:
        con.execute(f"ATTACH {readers.literal(str(path))} AS catalogue (READ_ONLY)")
    except duckdb.Error as exc:
        con.close()
        if in_use_error := catalogue.in_use(path, exc):
            raise in_use_error from exc
        raise
    return con
