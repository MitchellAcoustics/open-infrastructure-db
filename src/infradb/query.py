"""Querying a project's database next to the machine-wide catalogue."""

from __future__ import annotations

from pathlib import Path

import duckdb

from infradb import catalogue, project, readers, settings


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
    path = settings.catalogue_path()
    if not path.exists():
        catalogue.prepare()
    attach = f"ATTACH {readers.literal(str(path))} AS catalogue (READ_ONLY)"
    con = readers.connect(str(database), read_only=True)
    try:
        # Connections to the same database in one process share it, attachments included.
        attached = con.execute(
            "SELECT count(*) FROM duckdb_databases() WHERE database_name = 'catalogue'"
        ).fetchone()
        if not (attached and attached[0]):
            con.execute(attach)
        # Preparing opens the file for writing, so skip it when the file is already current:
        # other read-only connections, including earlier ones from here, can then stay open.
        if catalogue.needs_preparing(con, "catalogue"):
            con.execute("DETACH catalogue")
            catalogue.prepare()
            con.execute(attach)
    except BaseException as exc:
        con.close()
        if isinstance(exc, duckdb.Error) and (in_use_error := catalogue.in_use(path, exc)):
            raise in_use_error from exc
        raise
    return con
