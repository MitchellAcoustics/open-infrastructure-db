"""Rebuild a project from its pointer files on any machine, and share originals with a team."""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel

from infradb import __version__, catalogue, dvc, fetch, progress, project, settings
from infradb.errors import InfradbError
from infradb.project import ProjectError

OPEN_ACCESS = settings.OPEN_ACCESS
is_restricted = settings.is_restricted
_CREDENTIALS = re.compile(r"://[^/@]*@|[?&](token|key|password|secret|sig|signature)=", re.I)


def _archived(root: Path, entry: project.Dataset) -> bool:
    return dvc.cache_object(dvc.checksum(root / entry.raw)).exists()


class Restored(BaseModel):
    from_archive: list[str] = []
    from_remote: list[str] = []
    from_portal: list[str] = []
    warnings: list[str] = []


def restore(root: Path) -> Restored:
    """Get every pinned original, by checksum, then build. All or nothing.

    Each original comes from this machine's archive, else the team's shared location, else a
    fresh download that must match the pinned checksum.
    """
    project.check_version(root)
    dvc.use_machine_cache(root)
    datasets = project.load_map(root)
    project.ensure_portal_remotes(datasets)
    result = Restored()
    wanted: dict[str, project.Dataset] = {}
    for table, entry in datasets.items():
        raw = root / entry.raw
        if not dvc.pointer_path(raw).exists():
            raise ProjectError(f"Table '{table}' has no pointer file at {entry.raw}.dvc.")
        version = dvc.meta(raw).get("tool_version")
        if version and version != __version__:
            result.warnings.append(
                f"Table '{table}' was pinned by infradb {version}; this is infradb {__version__}."
            )
        if _archived(root, entry):
            result.from_archive.append(table)
        else:
            wanted[table] = entry

    if wanted and dvc.default_remote(root):
        progress.step(f"Looking in the shared location for {len(wanted)} originals")
        problem = dvc.fetch(root, *[root / entry.raw for entry in wanted.values()])
        for table in [name for name, entry in wanted.items() if _archived(root, entry)]:
            result.from_remote.append(table)
            del wanted[table]
        if wanted and problem:
            result.warnings.append(f"The shared location did not provide everything:\n{problem}")

    failures = []
    for index, (table, entry) in enumerate(wanted.items(), start=1):
        meta = dvc.meta(root / entry.raw)
        access = meta.get("access")
        try:
            with progress.item(index, len(wanted)):
                fetch.fetch(
                    root,
                    entry.portal,
                    entry.dataset,
                    company=entry.company,
                    licence=meta.get("licence"),
                    access=access or settings.NOT_CLASSIFIED,
                    expect_checksum=dvc.checksum(root / entry.raw),
                    expect_format=entry.format,
                )
            result.from_portal.append(table)
        except InfradbError as exc:
            if is_restricted(access):
                failures.append(
                    f"- {entry.ref} (table {table}) is restricted ('{access}') and is not shared "
                    f"by default. It needs your own key with access to it: "
                    f"infradb keys set {entry.portal}. The download failed with: {exc}"
                )
            else:
                failures.append(f"- {entry.ref} (table {table}): {exc}")
    if failures:
        raise ProjectError(
            "The pinned versions of these datasets could not be found in this machine's "
            "archive, the shared location or on their portal. Nothing was built.\n"
            + "\n".join(failures)
        )
    project.build(root)
    return result


def set_remote(root: Path, location: str) -> None:
    """Record the team's shared location for originals in the project's committed config."""
    if _CREDENTIALS.search(location):
        raise ProjectError(
            "That location contains a username, password or token, and the project's DVC "
            "config is committed to git. Give the location without credentials, then store "
            "them in DVC's git-ignored local config, for example: "
            f"dvc remote modify --local {dvc.SHARED_REMOTE} password <password>"
        )
    dvc.set_default_remote(root, location)


class Pushed(BaseModel):
    uploaded: list[str]
    skipped: list[str]


def push(root: Path, include_restricted: bool = False) -> Pushed:
    """Upload the pinned originals to the shared location. Restricted ones only on request."""
    if not dvc.default_remote(root):
        raise ProjectError(
            "This project has no shared location. Set one with: infradb remote set <url-or-path>"
        )
    datasets = project.load_map(root)
    project.ensure_portal_remotes(datasets)
    uploaded, skipped, raws = [], [], []
    for table, entry in datasets.items():
        raw = root / entry.raw
        access = dvc.meta(raw).get("access")
        if not is_restricted(access):
            # The pin's label dates from the last refresh; the catalogue may know better.
            try:
                listed = catalogue.get(entry.ref).entry.access
            except InfradbError:
                listed = access
            if is_restricted(listed):
                access = listed
        if is_restricted(access) and not include_restricted:
            skipped.append(f"{table} ({entry.ref}, access '{access}')")
        else:
            uploaded.append(table)
            raws.append(raw)
    progress.step(f"Uploading {len(raws)} originals to the shared location")
    dvc.push(root, *raws)
    return Pushed(uploaded=uploaded, skipped=skipped)
