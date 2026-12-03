"""The machine-wide catalogue: what each portal lists, and which versions are archived here."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime

import duckdb
from pydantic import BaseModel

from infradb import settings
from infradb.connectors import connector_for
from infradb.connectors.base import CatalogueEntry
from infradb.errors import InfradbError

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    portal VARCHAR, dataset_id VARCHAR, company VARCHAR, sector VARCHAR,
    search_text VARCHAR, entry JSON, removed BOOLEAN DEFAULT false,
    PRIMARY KEY (portal, dataset_id)
);
CREATE TABLE IF NOT EXISTS listings (
    portal VARCHAR PRIMARY KEY, listed_at TIMESTAMPTZ, failed_at TIMESTAMPTZ, error VARCHAR
);
CREATE TABLE IF NOT EXISTS archive (
    portal VARCHAR, dataset_id VARCHAR, checksum VARCHAR, format VARCHAR,
    records_count BIGINT, retrieved TIMESTAMPTZ, stamp_seen VARCHAR,
    PRIMARY KEY (portal, dataset_id, checksum)
);
"""


class Listing(BaseModel):
    """When a portal was last listed, and whether the latest attempt failed."""

    portal: str
    listed_at: datetime | None = None
    failed_at: datetime | None = None
    error: str | None = None
    count: int = 0


class Version(BaseModel):
    """One archived version of a dataset on this machine."""

    checksum: str
    format: str
    records_count: int | None
    retrieved: datetime
    stamp_seen: str | None


class Found(BaseModel):
    entry: CatalogueEntry
    removed: bool
    versions: list[Version]


@contextmanager
def _open() -> Generator[duckdb.DuckDBPyConnection]:
    path = settings.catalogue_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    try:
        con.execute(SCHEMA)
        yield con
    finally:
        con.close()


def _search_text(entry: CatalogueEntry) -> str:
    parts = [entry.dataset_id, entry.title, entry.description, *entry.keywords, *entry.fields]
    return " ".join(parts).lower()


def refresh(portal_names: list[str] | None = None) -> list[Listing]:
    """List each portal again. A portal that fails keeps the entries it had."""
    portals = settings.load_portals()
    names = portal_names or sorted(portals)
    outcomes = []
    for name in names:
        portal = settings.get_portal(name)
        now = datetime.now(UTC)
        try:
            entries = connector_for(portal).list_entries()
        except InfradbError as exc:
            with _open() as con:
                con.execute(
                    "INSERT INTO listings (portal, failed_at, error) VALUES (?, ?, ?) "
                    "ON CONFLICT (portal) DO UPDATE SET failed_at = excluded.failed_at, "
                    "error = excluded.error",
                    [name, now, str(exc)],
                )
            outcomes.append(_listings([name])[0])
            continue
        rows = [
            (e.portal, e.dataset_id, e.company, e.sector, _search_text(e), e.model_dump_json())
            for e in entries
        ]
        with _open() as con:
            con.execute("BEGIN")
            # Datasets the portal no longer lists stay, marked as removed.
            con.execute("UPDATE entries SET removed = true WHERE portal = ?", [name])
            if rows:
                con.executemany(
                    "INSERT OR REPLACE INTO entries VALUES (?, ?, ?, ?, ?, ?, false)", rows
                )
            con.execute("INSERT OR REPLACE INTO listings VALUES (?, ?, NULL, NULL)", [name, now])
            con.execute("COMMIT")
        outcomes.append(_listings([name])[0])
    return outcomes


def _listings(names: list[str] | None = None) -> list[Listing]:
    with _open() as con:
        rows = con.execute(
            "SELECT l.portal, l.listed_at, l.failed_at, l.error, "
            "(SELECT count(*) FROM entries e WHERE e.portal = l.portal AND NOT e.removed) "
            "FROM listings l ORDER BY l.portal"
        ).fetchall()
    found = [
        Listing(portal=p, listed_at=listed, failed_at=failed, error=error, count=count)
        for p, listed, failed, error, count in rows
    ]
    return [item for item in found if names is None or item.portal in names]


def listings() -> list[Listing]:
    return _listings()


def _versions(con: duckdb.DuckDBPyConnection, portal: str, dataset_id: str) -> list[Version]:
    rows = con.execute(
        "SELECT checksum, format, records_count, retrieved, stamp_seen FROM archive "
        "WHERE portal = ? AND dataset_id = ? ORDER BY retrieved",
        [portal, dataset_id],
    ).fetchall()
    return [
        Version(checksum=c, format=f, records_count=n, retrieved=r, stamp_seen=s)
        for c, f, n, r, s in rows
    ]


def search(
    words: list[str],
    company: str | None = None,
    sector: str | None = None,
    portal: str | None = None,
) -> list[Found]:
    """Datasets whose title, description, keywords or field names hold every word."""
    clauses, values = [], []
    for word in words:
        clauses.append("contains(search_text, ?)")
        values.append(word.lower())
    for column, wanted in (("company", company), ("sector", sector), ("portal", portal)):
        if wanted:
            clauses.append(f"lower({column}) = ?")
            values.append(wanted.lower())
    where = " AND ".join(clauses) or "true"
    with _open() as con:
        rows = con.execute(
            f"SELECT entry, removed FROM entries WHERE {where} ORDER BY portal, dataset_id",
            values,
        ).fetchall()
        return [_found(con, entry, removed) for entry, removed in rows]


def _found(con: duckdb.DuckDBPyConnection, entry_json: str, removed: bool) -> Found:
    entry = CatalogueEntry.model_validate_json(entry_json)
    return Found(
        entry=entry, removed=removed, versions=_versions(con, entry.portal, entry.dataset_id)
    )


def split_ref(ref: str) -> tuple[str, str]:
    portal, _, dataset_id = ref.partition("/")
    if not portal or not dataset_id:
        raise InfradbError(f"'{ref}' is not a dataset reference. Use <portal>/<dataset>.")
    return portal, dataset_id


def get(ref: str) -> Found:
    portal, dataset_id = split_ref(ref)
    with _open() as con:
        rows = con.execute(
            "SELECT entry, removed FROM entries WHERE portal = ? AND dataset_id = ?",
            [portal, dataset_id],
        ).fetchall()
        if not rows:
            raise InfradbError(
                f"Dataset '{ref}' is not in the catalogue. If it is new on the portal, run: "
                f"infradb catalogue refresh --portal {portal}"
            )
        return _found(con, *rows[0])


def record_version(
    portal: str,
    dataset_id: str,
    checksum: str,
    format: str,
    records_count: int | None,
    retrieved: datetime,
    stamp: str | None,
) -> None:
    """Note that a version is archived on this machine, and the portal stamp it matched."""
    with _open() as con:
        con.execute(
            "INSERT INTO archive VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (portal, dataset_id, checksum) DO UPDATE SET "
            "stamp_seen = excluded.stamp_seen",
            [portal, dataset_id, checksum, format, records_count, retrieved, stamp],
        )


def stamp_seen(portal: str, dataset_id: str, checksum: str) -> str | None:
    """The portal update stamp last seen for an archived version, if any."""
    with _open() as con:
        rows = con.execute(
            "SELECT stamp_seen FROM archive WHERE portal = ? AND dataset_id = ? AND checksum = ?",
            [portal, dataset_id, checksum],
        ).fetchall()
    return rows[0][0] if rows else None


def is_empty() -> bool:
    with _open() as con:
        return con.execute("SELECT count(*) FROM entries").fetchall()[0][0] == 0
