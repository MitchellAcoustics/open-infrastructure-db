"""Checks that a download or a tidied table lost nothing. Plain SQL, no framework."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import duckdb

from infradb.connectors.base import BNG
from infradb.errors import InfradbError
from infradb.readers import identifier

PROVENANCE = ("_company", "_portal", "_dataset", "_retrieved")


class CheckError(InfradbError):
    """Data failed a check."""


def row_count(ref: str, found: int, expected: int | None) -> None:
    """The downloaded file must hold exactly the records the portal reported."""
    if expected is not None and found != expected:
        raise CheckError(
            f"Dataset '{ref}' downloaded with {found} records but the portal reports {expected}."
        )


def tidied(
    con: duckdb.DuckDBPyConnection,
    source: str,
    table: str,
    columns: Sequence[Any],
    converted: list[tuple[str, str]],
    geometries: list[tuple[str, str]],
    ref: str,
) -> None:
    """A tidied table must hold everything its original held.

    `columns` are the tidy step's column records. `converted` pairs each published CSV
    column that changed type with its new name, and `geometries` does so for geometry columns.
    """

    def one(sql: str) -> int:
        return con.execute(sql).fetchall()[0][0]

    before, after = one(f"SELECT count(*) FROM {source}"), one(f"SELECT count(*) FROM {table}")
    if before != after:
        raise CheckError(f"Tidying '{ref}' changed the row count from {before} to {after}.")
    stored = {row[0]: row[1] for row in con.execute(f"DESCRIBE {table}").fetchall()}
    missing = [column.published for column in columns if column.name not in stored]
    if missing:
        raise CheckError(f"Tidying '{ref}' lost published columns: {', '.join(missing)}.")
    filled = con.execute(
        f"SELECT {', '.join(f'count({name})' for name in PROVENANCE)} FROM {table}"
    ).fetchall()[0]
    for name, count in zip(PROVENANCE, filled, strict=True):
        if count != after:
            raise CheckError(f"Tidying '{ref}' left provenance column {name} empty.")
    for name, kind in stored.items():
        if kind.startswith("GEOMETRY") and kind != f"GEOMETRY('{BNG}')":
            raise CheckError(f"Tidying '{ref}' left geometry column '{name}' as {kind}.")
    for published, name in converted:
        changed = one(
            f"SELECT count(*) FROM (SELECT {identifier(published)} FROM {source} "
            f"EXCEPT ALL SELECT CAST({identifier(name)} AS VARCHAR) FROM {table})"
        )
        if changed:
            raise CheckError(f"Tidying '{ref}' changed {changed} values in column '{published}'.")
    for published, name in geometries:
        # A transform from the wrong reference system yields infinite coordinates.
        located = "SELECT count(*) FROM {} WHERE abs(ST_XMin({}::GEOMETRY)) < 1e30"
        was = one(located.format(source, identifier(published)))
        now = one(located.format(table, identifier(name)))
        if was != now:
            raise CheckError(
                f"Tidying '{ref}' left {was - now} geometries in column '{published}' without "
                "usable coordinates. The recorded reference system is probably wrong."
            )
