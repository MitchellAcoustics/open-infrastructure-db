"""Rebuild a project from its pointer files on any machine, and share originals with a team."""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel

from infradb import __version__, dvc, fetch, project, settings
from infradb.errors import InfradbError
from infradb.project import ProjectError

# Access classifications that anyone may be given a copy of.
OPEN_ACCESS = ("Open", "public", settings.NOT_CLASSIFIED)
_CREDENTIALS = re.compile(r"://[^/@]*@|[?&](token|key|password|secret|sig|signature)=", re.I)


def is_restricted(access: str | None) -> bool:
    return access not in OPEN_ACCESS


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
    result = Restored()
    wanted: dict[str, tuple[project.Dataset, dict]] = {}
    for table, entry in datasets.items():
        raw = root / entry.raw
        if not dvc.pointer_path(raw).exists():
            raise ProjectError(f"Table '{table}' has no pointer file at {entry.raw}.dvc.")
        pointer = dvc.read_pointer(raw)
        meta = pointer.get("meta") or {}
        version = meta.get("tool_version")
        if version and version != __version__:
            result.warnings.append(
                f"Table '{table}' was pinned by infradb {version}; this is infradb {__version__}."
            )
        if dvc.cache_object(pointer["outs"][0]["md5"]).exists():
            result.from_archive.append(table)
        else:
            wanted[table] = (entry, pointer)

    if wanted and dvc.default_remote(root):
        dvc.fetch(root, *[root / entry.raw for entry, _ in wanted.values()])
        for table in list(wanted):
            if dvc.cache_object(wanted[table][1]["outs"][0]["md5"]).exists():
                result.from_remote.append(table)
                del wanted[table]

    failures = []
    for table, (entry, pointer) in wanted.items():
        meta = pointer.get("meta") or {}
        access = meta.get("access")
        ref = f"{entry.portal}/{entry.dataset}"
        try:
            fetch.fetch(
                root,
                entry.portal,
                entry.dataset,
                company=entry.company,
                licence=meta.get("licence"),
                access=access or settings.NOT_CLASSIFIED,
                expect_checksum=pointer["outs"][0]["md5"],
                expect_format=entry.format,
            )
            result.from_portal.append(table)
        except InfradbError as exc:
            if is_restricted(access):
                failures.append(
                    f"- {ref} (table {table}) is restricted ('{access}') and is not shared by "
                    f"default. It needs your own key with access to it: "
                    f"infradb keys set {entry.portal}"
                )
            else:
                failures.append(f"- {ref} (table {table}): {exc}")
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
    uploaded, skipped, raws = [], [], []
    for table, entry in project.load_map(root).items():
        raw = root / entry.raw
        access = (dvc.read_pointer(raw).get("meta") or {}).get("access")
        if is_restricted(access) and not include_restricted:
            skipped.append(f"{table} ({entry.portal}/{entry.dataset}, access '{access}')")
        else:
            uploaded.append(table)
            raws.append(raw)
    dvc.push(root, *raws)
    return Pushed(uploaded=uploaded, skipped=skipped)
