"""Download one dataset into a project, validate it and pin it, or change nothing."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from pathlib import Path

import duckdb
from pydantic import BaseModel

from infradb import __version__, catalogue, checks, dvc, metadata, progress, readers, settings
from infradb.connectors import connector_for
from infradb.connectors.base import Connector, DatasetState, FetchPlan
from infradb.errors import InfradbError


class FetchError(InfradbError):
    """A dataset could not be downloaded and validated."""


class Fetched(BaseModel):
    raw: Path
    checksum: str
    meta: dict
    # False when the portal served the bytes that were already pinned.
    changed: bool
    # Whether the saved metadata record was created or rewritten.
    metadata_changed: bool = False


def raw_path(root: Path, portal: str, dataset_id: str, extension: str) -> Path:
    return root / "data" / "raw" / portal / f"{dataset_id.replace('/', '-')}.{extension}"


def fetch(
    root: Path,
    portal_name: str,
    dataset_id: str,
    *,
    company: str,
    licence: str | None,
    access: str,
    expect_checksum: str | None = None,
    expect_format: str | None = None,
) -> Fetched:
    """Bring a dataset's current data into the project as a validated, pinned original.

    On any failure the project is left exactly as it was. With `expect_checksum`, data that
    differs from that pin counts as a failure, as does a change of download format.
    """
    portal = settings.get_portal(portal_name)
    connector = connector_for(portal)
    ref = f"{portal_name}/{dataset_id}"
    plan = connector.fetch_plan(dataset_id)
    if expect_format and plan.format != expect_format:
        raise FetchError(
            f"Dataset '{ref}' was pinned as {expect_format} but would now download as "
            f"{plan.format}, so the pinned version cannot be downloaded again."
        )
    raw = raw_path(root, portal_name, dataset_id, plan.extension)
    pointer = dvc.pointer_path(raw)
    before = pointer.read_text(encoding="utf-8") if pointer.exists() else None
    pinned = dvc.checksum(raw) if before else None
    record = metadata.path(root, portal_name, dataset_id)
    record_before = metadata.text(record)
    metadata_changed = False
    started = time.time_ns()
    try:
        state = _download_valid(root, connector, dataset_id, plan, raw)
        found = dvc.checksum(raw)
        if expect_checksum and found != expect_checksum:
            raise FetchError(
                f"Dataset '{ref}' on the portal no longer matches the pinned version "
                f"(checksum {expect_checksum})."
            )
        if not expect_checksum:
            # A restore rebuilds what a commit recorded, so it keeps that commit's record.
            progress.step(f"Reading the portal's description of {ref}")
            metadata_changed = metadata.capture(record, connector, dataset_id)
        retrieved = datetime.now(UTC)
        if before and found == pinned:
            # The same version keeps the terms it was first retrieved under.
            pointer.write_text(before, encoding="utf-8")
            meta = dvc.meta(raw)
        else:
            if not settings.is_restricted(access) and connector.needs_key(dataset_id):
                # Data that only a key can read was not published openly, whatever its licence.
                access = settings.KEY_REQUIRED
            meta = {
                "portal": portal_name,
                "dataset": dataset_id,
                "company": company,
                "format": plan.format,
                "method": plan.method,
                "source_crs": plan.source_crs,
                "retrieved": retrieved.isoformat(timespec="seconds"),
                "records_count": state.records_count,
                "portal_stamp": state.stamp,
                "licence": licence,
                "access": access,
                "tool_version": __version__,
            }
            dvc.write_meta(raw, meta)
        catalogue.record_version(
            portal_name, dataset_id, found, plan.format, state.records_count, retrieved, state.stamp
        )
    except BaseException:
        # Includes Ctrl-C: an interrupted download must not leave an unvalidated pin behind.
        _roll_back(root, raw, before, pinned, started)
        metadata.restore(record, record_before)
        raise
    return Fetched(
        raw=raw,
        checksum=found,
        meta=meta,
        changed=found != pinned,
        metadata_changed=metadata_changed,
    )


def _download_valid(
    root: Path, connector: Connector, dataset_id: str, plan: FetchPlan, raw: Path
) -> DatasetState:
    """Download and check the row count against the portal's, retrying once on a mismatch."""
    portal = connector.portal
    ref = f"{portal.name}/{dataset_id}"
    for attempt in (1, 2):
        state = connector.state(dataset_id)
        size = f" ({state.records_count:,} records)" if state.records_count is not None else ""
        again = " again" if attempt == 2 else ""
        progress.step(f"Downloading{again}{size} {ref}")
        if plan.method == "import":
            dvc.import_url(root, portal, plan.source, raw)
        else:
            _download_and_add(root, connector, dataset_id, plan, raw)
        progress.step(f"Checking every record arrived for {ref}")
        try:
            rows = readers.count_rows(raw, plan.format)
        except duckdb.Error as exc:
            if plan.method != "import":
                raise FetchError(
                    f"The file downloaded for '{ref}' could not be read as {plan.format}: {exc}"
                ) from exc
            rows = 0
        if rows == 0 and plan.method == "import" and state.records_count != 0:
            raise FetchError(
                f"Portal '{portal.name}' returned no data for '{ref}', which it lists with "
                f"{state.records_count} records. The API key is probably missing or lacks "
                f"access to this dataset. Set one with: infradb keys set {portal.name}"
            )
        if rows == 0 and state.records_count is None:
            # No count to compare against, so an empty file is the only sign of a bad download.
            raise FetchError(f"Portal '{portal.name}' returned no rows for '{ref}'.")
        try:
            checks.row_count(ref, rows, state.records_count)
        except checks.CheckError:
            if attempt == 2:
                raise
            continue
        return state
    raise AssertionError("unreachable")


def _download_and_add(
    root: Path, connector: Connector, dataset_id: str, plan: FetchPlan, raw: Path
) -> None:
    partial = root / ".dvc" / "tmp" / f"infradb-{raw.name}"
    partial.parent.mkdir(parents=True, exist_ok=True)
    try:
        connector.download(dataset_id, plan, partial)
        raw.parent.mkdir(parents=True, exist_ok=True)
        partial.replace(raw)
    finally:
        partial.unlink(missing_ok=True)
    dvc.add(root, raw)


def _roll_back(root: Path, raw: Path, before: str | None, pinned: str | None, started: int) -> None:
    """Undo a failed download: earlier pointer and file back, new file and cache object gone."""
    pointer = dvc.pointer_path(raw)
    failed = dvc.checksum(raw) if pointer.exists() else None
    if before:
        pointer.write_text(before, encoding="utf-8")
        try:
            dvc.checkout(root, raw)
        except dvc.DvcError:
            raw.unlink(missing_ok=True)
    elif pointer.exists():
        dvc.remove(root, raw)
    else:
        raw.unlink(missing_ok=True)
    if failed and failed != pinned:
        # The archive is shared by every project on the machine. Only an object this download
        # put there may go: one that was there before is some other pin's original.
        stored = dvc.cache_object(failed)
        if stored.exists() and stored.stat().st_mtime_ns >= started:
            stored.unlink()
