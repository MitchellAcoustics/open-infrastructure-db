"""The portal's metadata record for a pinned dataset, saved beside its pointer file.

The file holds what the portal published, so git shows what a portal changed and a project
restores without asking the portal. It is mapped to common fields when the database is built.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from infradb.connectors.base import Connector
from infradb.errors import InfradbError


def path(root: Path, portal: str, dataset_id: str) -> Path:
    """Named by dataset, not by data format, so it survives a change of download format."""
    return root / "data" / "raw" / portal / f"{dataset_id.replace('/', '-')}.metadata.json"


def read_text(file: Path) -> str | None:
    try:
        return file.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def load(file: Path) -> dict[str, Any] | None:
    """The saved portal record, or None for a dataset pinned before records were saved."""
    saved = read_text(file)
    if saved is None:
        return None
    try:
        return json.loads(saved)["record"]
    except (ValueError, KeyError, TypeError) as exc:
        raise InfradbError(
            f"{file} cannot be read. Restore it from git, or refresh the dataset to save it again."
        ) from exc


def capture(file: Path, connector: Connector, dataset_id: str) -> bool:
    """Save the portal's current record. False when it is already what the file holds."""
    body = {
        "portal": connector.portal.name,
        "dataset": dataset_id,
        "record": connector.metadata_record(dataset_id),
    }
    rendered = json.dumps(body, indent=2, ensure_ascii=False) + "\n"
    if rendered == read_text(file):
        return False
    file.parent.mkdir(parents=True, exist_ok=True)
    _write(file, rendered)
    return True


def _write(file: Path, rendered: str) -> None:
    """Replace the file in one step, so an interrupted write never leaves half a record."""
    partial = file.with_name(file.name + ".partial")
    try:
        partial.write_text(rendered, encoding="utf-8")
        partial.replace(file)
    finally:
        partial.unlink(missing_ok=True)


def restore(file: Path, previous: str | None) -> None:
    """Put the file back as it was before a command that then failed."""
    if previous is None:
        file.unlink(missing_ok=True)
    else:
        file.write_text(previous, encoding="utf-8")
