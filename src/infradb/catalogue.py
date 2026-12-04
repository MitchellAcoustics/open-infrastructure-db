"""The machine-wide catalogue: what each portal lists, and which versions are archived here."""

from __future__ import annotations

import glob
import os
import re
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import duckdb
from pydantic import BaseModel

from infradb import progress, readers, settings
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
CREATE OR REPLACE VIEW datasets AS
SELECT
    e.portal,
    e.dataset_id,
    e.portal || '/' || e.dataset_id AS ref,
    e.entry->>'title' AS title,
    e.entry->>'description' AS description,
    e.company,
    e.sector,
    e.entry->>'licence' AS licence,
    e.entry->>'access' AS access,
    CAST(e.entry->>'readable' AS BOOLEAN) AS readable,
    CAST(e.entry->'formats' AS VARCHAR[]) AS formats,
    CAST(e.entry->'fields' AS VARCHAR[]) AS fields,
    CAST(e.entry->'keywords' AS VARCHAR[]) AS keywords,
    CAST(e.entry->>'records_count' AS BIGINT) AS records_count,
    e.entry->>'updated' AS updated,
    CAST(e.entry->>'has_geometry' AS BOOLEAN) AS has_geometry,
    e.removed,
    coalesce(a.versions, 0) > 0 AS archived,
    coalesce(a.versions, 0) AS archived_versions,
    a.last_retrieved,
    l.listed_at AS portal_listed_at
FROM entries e
LEFT JOIN (
    SELECT portal, dataset_id, count(*) AS versions, max(retrieved) AS last_retrieved
    FROM archive GROUP BY portal, dataset_id
) a ON a.portal = e.portal AND a.dataset_id = e.dataset_id
LEFT JOIN listings l ON l.portal = e.portal
ORDER BY e.portal, e.dataset_id;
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


class CatalogueInUse(InfradbError):
    """Another program holds the catalogue file open."""


def in_use(path: Path, exc: duckdb.Error) -> CatalogueInUse | None:
    """The error to show when `exc` means another connection holds the file, else None."""
    message = str(exc)
    other_process = isinstance(exc, duckdb.IOException) and "Could not set lock" in message
    same_process = isinstance(exc, duckdb.ResourceInUseException)
    if not (other_process or same_process):
        return None
    holder = re.search(r"Conflicting lock is held in (.+?) \(PID (\d+)\)", message)
    by = f" ({holder.group(1)}, PID {holder.group(2)})" if holder else ""
    return CatalogueInUse(
        f"The catalogue at {path} is open in another program{by}. Detach it there "
        "(DETACH catalogue;) or close that connection, then run this again."
    )


def _version(tag: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", tag))


def _storage_version(con: duckdb.DuckDBPyConnection, database: str) -> str:
    [(tag,)] = con.execute(
        "SELECT tags['storage_version'] FROM duckdb_databases() WHERE database_name = ?",
        [database],
    ).fetchall()
    return tag


def _newer_than_pinned(con: duckdb.DuckDBPyConnection, database: str) -> bool:
    return _version(_storage_version(con, database)) > _version(readers.STORAGE_VERSION)


def needs_preparing(con: duckdb.DuckDBPyConnection, database: str) -> bool:
    """Whether the catalogue attached as `database` must go through `prepare()` first."""
    has_view = con.execute(
        "SELECT count(*) FROM duckdb_views() WHERE database_name = ? AND view_name = 'datasets'",
        [database],
    ).fetchone()
    return _newer_than_pinned(con, database) or not (has_view and has_view[0])


def _copy_database(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("COPY FROM DATABASE old TO new")


def _table_counts(con: duckdb.DuckDBPyConnection, database: str) -> dict[str, int]:
    names = [
        name
        for (name,) in con.execute(
            "SELECT table_name FROM duckdb_tables() WHERE database_name = ? ORDER BY table_name",
            [database],
        ).fetchall()
    ]
    counts = {}
    for name in names:
        [(counts[name],)] = con.execute(
            f"SELECT count(*) FROM {database}.{readers.identifier(name)}"
        ).fetchall()
    return counts


def _swap(con: duckdb.DuckDBPyConnection, partial: Path, path: Path) -> None:
    try:
        partial.replace(path)
    except PermissionError:
        # Windows cannot replace a file that is still open, so release the original first.
        con.close()
        partial.replace(path)


def _convert(path: Path) -> None:
    """Rewrite a catalogue in the format DuckDB 1.5 tools can open, keeping every row.

    The archive table records what this machine holds, which no refresh can rebuild, so the
    original is only replaced by a complete, checked copy. The original stays attached, and so
    locked against every other infradb process, until its copy has replaced it.
    """
    partial = path.with_name(f"{path.name}.{os.getpid()}-{uuid.uuid4().hex[:8]}.partial")
    wal = path.with_name(path.name + ".wal")
    con = duckdb.connect()
    try:
        con.execute(f"ATTACH {readers.literal(str(path))} AS old")
        if not _newer_than_pinned(con, "old"):
            return  # another infradb process converted it first
        # Holding the lock, no other conversion is running, so any partial copy is a leftover.
        for leftover in path.parent.glob(f"{glob.escape(path.name)}.*.partial*"):
            leftover.unlink(missing_ok=True)
        # Fold any pending write-ahead log into the original, or it would be left beside a
        # file it no longer matches.
        con.execute("CHECKPOINT old")
        con.execute(
            f"ATTACH {readers.literal(str(partial))} AS new "
            f"(STORAGE_VERSION {readers.literal(readers.STORAGE_VERSION)})"
        )
        _copy_database(con)
        before, after = _table_counts(con, "old"), _table_counts(con, "new")
        con.execute("DETACH new")
        if before != after:
            lost = sorted(name for name in before if before[name] != after.get(name))
            raise InfradbError(
                f"Converting the catalogue at {path} to the DuckDB 1.5 format lost rows from "
                f"{', '.join(lost)}. The catalogue was left as it was."
            )
        if wal.exists():
            raise InfradbError(
                f"The catalogue at {path} has an unapplied log ({wal.name}). "
                "The catalogue was left as it was."
            )
        try:
            _swap(con, partial, path)
        except OSError as exc:
            raise InfradbError(
                f"Could not replace the catalogue at {path} with its DuckDB 1.5 copy ({exc}). "
                "The catalogue was left as it was."
            ) from exc
    finally:
        con.close()
        for leftover in (partial, partial.with_name(partial.name + ".wal")):
            leftover.unlink(missing_ok=True)


def _connect(path: Path) -> duckdb.DuckDBPyConnection:
    """Open the catalogue once, creating it in the pinned format or converting a newer one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    pinned = f" (STORAGE_VERSION {readers.literal(readers.STORAGE_VERSION)})"
    con = duckdb.connect()
    try:
        con.execute(
            f"ATTACH {readers.literal(str(path))} AS catalogue{'' if path.exists() else pinned}"
        )
        if _newer_than_pinned(con, "catalogue"):
            con.close()
            _convert(path)
            con = duckdb.connect()
            con.execute(f"ATTACH {readers.literal(str(path))} AS catalogue")
        con.execute("USE catalogue")
        return con
    except BaseException:
        con.close()
        raise


@contextmanager
def _open() -> Generator[duckdb.DuckDBPyConnection]:
    path = settings.catalogue_path()
    try:
        con = _connect(path)
    except duckdb.Error as exc:
        if in_use_error := in_use(path, exc):
            raise in_use_error from exc
        raise
    try:
        con.execute(SCHEMA)
        yield con
    finally:
        con.close()


def prepare() -> Path:
    """Bring the catalogue file up to date for other DuckDB clients, and return its path."""
    with _open():
        pass
    return settings.catalogue_path()


def _search_text(entry: CatalogueEntry) -> str:
    parts = [entry.dataset_id, entry.title, entry.description, *entry.keywords, *entry.fields]
    return " ".join(parts).lower()


def refresh(portal_names: list[str] | None = None) -> list[Listing]:
    """List each portal again. A portal that fails keeps the entries it had."""
    names = portal_names or sorted(settings.load_portals())
    outcomes = []
    for name in names:
        portal = settings.get_portal(name)
        now = datetime.now(UTC)
        progress.step(f"Listing {name}")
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
            outcomes.extend(listings(name))
            continue
        rows = [
            (e.portal, e.dataset_id, e.company, e.sector, _search_text(e), e.model_dump_json())
            for e in entries
        ]
        with _open() as con:
            con.execute("BEGIN")
            con.execute("UPDATE entries SET removed = true WHERE portal = ?", [name])
            if rows:
                con.executemany(
                    "INSERT OR REPLACE INTO entries VALUES (?, ?, ?, ?, ?, ?, false)", rows
                )
            con.execute("INSERT OR REPLACE INTO listings VALUES (?, ?, NULL, NULL)", [name, now])
            con.execute("COMMIT")
        outcomes.extend(listings(name))
    return outcomes


def listings(portal: str | None = None) -> list[Listing]:
    """When each portal, or one portal, was last listed and how many datasets it holds."""
    with _open() as con:
        rows = con.execute(
            "SELECT l.portal, l.listed_at, l.failed_at, l.error, "
            "(SELECT count(*) FROM entries e WHERE e.portal = l.portal AND NOT e.removed) "
            "FROM listings l WHERE ? IS NULL OR l.portal = ? ORDER BY l.portal",
            [portal, portal],
        ).fetchall()
    return [
        Listing(portal=p, listed_at=listed, failed_at=failed, error=error, count=count)
        for p, listed, failed, error, count in rows
    ]


def _versions(
    con: duckdb.DuckDBPyConnection, portal: str | None = None, dataset_id: str | None = None
) -> dict[tuple[str, str], list[Version]]:
    """Archived versions by dataset, oldest first: of one dataset, or of all."""
    rows = con.execute(
        "SELECT portal, dataset_id, checksum, format, records_count, retrieved, stamp_seen "
        "FROM archive WHERE ? IS NULL OR (portal = ? AND dataset_id = ?) ORDER BY retrieved",
        [portal, portal, dataset_id],
    ).fetchall()
    versions: dict[tuple[str, str], list[Version]] = {}
    for p, d, checksum, fmt, count, retrieved, stamp in rows:
        versions.setdefault((p, d), []).append(
            Version(
                checksum=checksum,
                format=fmt,
                records_count=count,
                retrieved=retrieved,
                stamp_seen=stamp,
            )
        )
    return versions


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
        versions = _versions(con)
    found = []
    for entry_json, removed in rows:
        entry = CatalogueEntry.model_validate_json(entry_json)
        archived = versions.get((entry.portal, entry.dataset_id), [])
        found.append(Found(entry=entry, removed=removed, versions=archived))
    return found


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
        versions = _versions(con, portal, dataset_id).get((portal, dataset_id), [])
    entry_json, removed = rows[0]
    return Found(
        entry=CatalogueEntry.model_validate_json(entry_json), removed=removed, versions=versions
    )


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
