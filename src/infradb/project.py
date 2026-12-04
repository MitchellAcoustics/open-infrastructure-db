"""A project: a git repository whose pointer files pin datasets and whose pipeline builds them."""

from __future__ import annotations

import json
import re
import subprocess
import tomllib
from collections.abc import Callable
from datetime import datetime
from importlib import resources
from pathlib import Path

import duckdb
import yaml
from pydantic import BaseModel, ConfigDict

from infradb import (
    __version__,
    catalogue,
    dvc,
    fetch,
    metadata,
    progress,
    readers,
    settings,
    tidy,
)
from infradb.connectors import connector_for, describe
from infradb.connectors.base import DatasetInfo
from infradb.errors import InfradbError

MAP_FILE = "infradb.yaml"
DATABASE = "infrastructure.duckdb"
TABLE_LIST = "_infradb_tables"
COLUMN_LIST = "_infradb_columns"
# What the columns infradb adds to every table hold.
PROVENANCE_COMMENTS = {
    "_company": "The company that published the dataset this row came from.",
    "_portal": "The portal the dataset was retrieved from.",
    "_dataset": "The dataset's identifier on its portal.",
    "_retrieved": "When the pinned version of the dataset was retrieved from its portal.",
}
_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


class ProjectError(InfradbError):
    """A problem with the project the command was run in."""


class Dataset(BaseModel):
    """One entry of the project's dataset map: a table and the original it is built from."""

    raw: str
    portal: str
    dataset: str
    company: str
    format: str
    source_crs: str | None = None
    retrieved: datetime

    model_config = ConfigDict(extra="ignore")

    @property
    def ref(self) -> str:
        return f"{self.portal}/{self.dataset}"


def find_root(start: Path | None = None) -> Path:
    here = (start or Path.cwd()).resolve()
    for folder in (here, *here.parents):
        if (folder / MAP_FILE).exists():
            return folder
    raise ProjectError(f"{here} is not inside an infradb project. Create one with: infradb init")


def load_map(root: Path) -> dict[str, Dataset]:
    data = yaml.safe_load((root / MAP_FILE).read_text(encoding="utf-8")) or {}
    return {name: Dataset(**entry) for name, entry in (data.get("datasets") or {}).items()}


def save_map(root: Path, datasets: dict[str, Dataset]) -> None:
    body = {
        "datasets": {
            name: entry.model_dump(mode="json", exclude_none=True)
            for name, entry in sorted(datasets.items())
        }
    }
    (root / MAP_FILE).write_text(yaml.safe_dump(body, sort_keys=False), encoding="utf-8")


def check_table_name(name: str) -> str:
    if not _NAME.match(name) or name == TABLE_LIST:
        raise ProjectError(
            f"'{name}' cannot be a table name. Use lower-case letters, digits and underscores, "
            "starting with a letter."
        )
    return name


def default_table_name(portal: str, label: str) -> str:
    """`<portal>__<label>` in snake case, without repeating the portal's name."""
    stem = tidy.snake_case(label)
    if stem.startswith(portal + "_"):
        stem = stem[len(portal) + 1 :]
    return f"{portal}__{stem}"


def _template(name: str) -> str:
    return resources.files("infradb").joinpath("templates", name).read_text(encoding="utf-8")


def lock_dependencies(root: Path) -> None:
    """Resolve the project's dependencies into uv.lock, pinning the infradb release."""
    try:
        result = subprocess.run(["uv", "lock"], cwd=root, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise ProjectError(
            "uv is not installed. Install it (https://docs.astral.sh/uv/), then run "
            "infradb init again."
        ) from exc
    if result.returncode != 0:
        raise ProjectError(
            f"uv lock failed. Fix the cause, then run infradb init again:\n{result.stderr.strip()}"
        )


def init(root: Path, tool_source: str | None = None) -> None:
    """Create a project in `root`: git, DVC, the pipeline and a locked infradb dependency."""
    if (root / MAP_FILE).exists():
        raise ProjectError(f"{root} is already an infradb project.")
    root.mkdir(parents=True, exist_ok=True)
    root = root.resolve()
    top = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"], cwd=root, capture_output=True, text=True
    )
    if top.returncode != 0:
        subprocess.run(["git", "init", "--quiet"], cwd=root, check=True)
    inside_larger_repository = top.returncode == 0 and Path(top.stdout.strip()) != root
    dvc.init(root, subdir=inside_larger_repository)

    requirement, sources = f"infradb=={__version__}", ""
    if tool_source:
        requirement = "infradb"
        is_url = "://" in tool_source or tool_source.startswith("git@")
        # A local checkout is installed editable, so the project runs the code as it is edited.
        local = f'path = "{Path(tool_source).resolve()}", editable = true'
        where = f'git = "{tool_source}"' if is_url else local
        sources = f"\n[tool.uv.sources]\ninfradb = {{ {where} }}\n"
    files = {
        "pyproject.toml": _template("pyproject.toml.template").format(
            name=tidy.snake_case(root.name).replace("_", "-"),
            requirement=requirement,
            sources=sources,
        ),
        "dvc.yaml": _template("dvc.yaml"),
    }
    for name, text in files.items():
        if not (root / name).exists():
            (root / name).write_text(text, encoding="utf-8")
    ignore = root / ".gitignore"
    existing = ignore.read_text(encoding="utf-8") if ignore.exists() else ""
    if existing and not existing.endswith("\n"):
        existing += "\n"
    if _template("gitignore") not in existing:
        ignore.write_text(existing + _template("gitignore"), encoding="utf-8")
    lock_dependencies(root)
    # Written last: it is what marks the directory as a project, so a failed init can be rerun.
    (root / MAP_FILE).write_text("datasets: {}\n", encoding="utf-8")


def check_version(root: Path) -> None:
    """Refuse to run a different infradb from the one the project locked."""
    lock = root / "uv.lock"
    if not lock.exists():
        raise ProjectError(f"{lock} is missing. Run: uv lock")
    packages = tomllib.loads(lock.read_text(encoding="utf-8")).get("package", [])
    locked = next((p.get("version") for p in packages if p.get("name") == "infradb"), None)
    if locked != __version__:
        raise ProjectError(
            f"This project is locked to infradb {locked} but infradb {__version__} is running. "
            "Run project commands as: uv run infradb ..."
        )


def tidy_path(root: Path, table: str) -> Path:
    return root / "data" / "tidy" / f"{table}.parquet"


def schema_path(root: Path, table: str) -> Path:
    return root / "data" / "tidy" / f"{table}.schema.json"


def tidy_table(root: Path, table: str) -> None:
    """Tidy one dataset of the map. Run by its pipeline stage."""
    datasets = load_map(root)
    if table not in datasets:
        raise ProjectError(f"No dataset is mapped to table '{table}' in {MAP_FILE}.")
    entry = datasets[table]
    tidy.tidy_file(
        root / entry.raw,
        entry.format,
        entry.source_crs,
        company=entry.company,
        portal=entry.portal,
        dataset=entry.dataset,
        retrieved=entry.retrieved,
        parquet_out=tidy_path(root, table),
        schema_out=schema_path(root, table),
    )


# DuckDB 2 writes a file format that tools embedding DuckDB 1.x (editors, database browsers)
# cannot open. This is the oldest format that keeps the reference system in the geometry type.
STORAGE_VERSION = "v1.5.0"


def write_database(root: Path) -> None:
    """Load every tidied table into a new database file, then swap it into place."""
    datasets = load_map(root)
    target = root / DATABASE
    partial = root / f"{DATABASE}.partial"
    partial.unlink(missing_ok=True)
    con = readers.connect()
    try:
        con.execute(
            f"ATTACH {readers.literal(str(partial))} AS built "
            f"(STORAGE_VERSION {readers.literal(STORAGE_VERSION)})"
        )
        con.execute("USE built")
        con.execute(
            f"CREATE TABLE {TABLE_LIST} (table_name VARCHAR, company VARCHAR, portal VARCHAR, "
            "dataset VARCHAR, retrieved TIMESTAMPTZ, checksum VARCHAR, records_count BIGINT, "
            "title VARCHAR, description VARCHAR, publisher VARCHAR, licence VARCHAR, "
            "access VARCHAR, subject VARCHAR[], coverage VARCHAR, update_frequency VARCHAR, "
            "issued VARCHAR, source_url VARCHAR)"
        )
        con.execute(
            f"CREATE TABLE {COLUMN_LIST} (table_name VARCHAR, column_name VARCHAR, "
            "position INTEGER, published_name VARCHAR, label VARCHAR, description VARCHAR, "
            "portal_type VARCHAR, stored_type VARCHAR)"
        )
        for table, entry in datasets.items():
            name = readers.identifier(check_table_name(table))
            parquet = readers.literal(str(tidy_path(root, table)))
            con.execute(f"CREATE TABLE {name} AS SELECT * FROM read_parquet({parquet})")
            info = _dataset_info(root, entry)
            pinned = dvc.meta(root / entry.raw)
            con.execute(
                f"INSERT INTO {TABLE_LIST} SELECT ?, ?, ?, ?, ?, ?, count(*), "
                f"?, ?, ?, ?, ?, ?, ?, ?, ?, ? FROM {name}",
                [
                    table,
                    entry.company,
                    entry.portal,
                    entry.dataset,
                    entry.retrieved,
                    dvc.checksum(root / entry.raw),
                    info.title,
                    info.description,
                    info.publisher,
                    pinned.get("licence"),
                    pinned.get("access"),
                    info.subject or None,
                    info.coverage,
                    info.update_frequency,
                    info.issued,
                    info.source_url,
                ],
            )
            if info.title:
                con.execute(f"COMMENT ON TABLE {name} IS {readers.literal(info.title)}")
            _describe_columns(con, root, table, info)
        con.close()
        partial.replace(target)
    finally:
        con.close()
        partial.unlink(missing_ok=True)


def _dataset_info(root: Path, entry: Dataset) -> DatasetInfo:
    """What the portal says about a dataset. Empty for one pinned before records were saved."""
    saved = metadata.record(metadata.path(root, entry.portal, entry.dataset))
    if saved is None:
        return DatasetInfo()
    return describe(settings.get_portal(entry.portal), entry.dataset, saved)


def _describe_columns(
    con: duckdb.DuckDBPyConnection, root: Path, table: str, info: DatasetInfo
) -> None:
    """List a table's columns in the column list and set each column's comment."""
    schema = json.loads(schema_path(root, table).read_text(encoding="utf-8"))
    published = {column["name"]: column["published"] for column in schema["columns"]}
    portal = {column.published: column for column in info.columns}
    name = readers.identifier(table)
    stored = con.execute(f"DESCRIBE {name}").fetchall()
    for position, (column, stored_type, *_) in enumerate(stored, start=1):
        described = portal.get(published.get(column, ""))
        label = described.label if described else None
        description = PROVENANCE_COMMENTS.get(column) or (
            described.description if described else None
        )
        con.execute(
            f"INSERT INTO {COLUMN_LIST} VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                table,
                column,
                position,
                published.get(column),
                label,
                description,
                described.type if described else None,
                stored_type,
            ],
        )
        comment = description or (label if label != published.get(column) else None)
        if comment:
            con.execute(
                f"COMMENT ON COLUMN {name}.{readers.identifier(column)} "
                f"IS {readers.literal(comment)}"
            )


def ensure_portal_remotes(datasets: dict[str, Dataset]) -> None:
    """Pointer files name their portal's DVC remote, which a new machine does not have yet."""
    for portal in {entry.portal for entry in datasets.values()}:
        dvc.ensure_portal_remote(settings.get_portal(portal))


def build(root: Path) -> None:
    """Bring the pinned originals into the working tree, tidy what changed, rebuild the database."""
    check_version(root)
    datasets = load_map(root)
    ensure_portal_remotes(datasets)
    for table in datasets:
        check_table_name(table)
    raws = [root / entry.raw for entry in datasets.values()]
    missing = [
        entry.ref for entry in datasets.values() if not dvc.pointer_path(root / entry.raw).exists()
    ]
    if missing:
        raise ProjectError(f"No pointer file for: {', '.join(missing)}. Add them again.")
    absent = [
        entry.ref
        for entry in datasets.values()
        if not dvc.cache_object(dvc.checksum(root / entry.raw)).exists()
    ]
    if absent:
        raise ProjectError(
            "The pinned versions of these datasets are not in this machine's archive: "
            f"{', '.join(absent)}. Fetch them with: infradb restore"
        )
    dvc.checkout(root, *raws)
    if datasets:
        dvc.repro(
            root,
            *[f"tidy@{table}" for table in datasets],
            on_stage=lambda stage: progress.step(f"Tidying table {stage.partition('@')[2]}"),
        )
    # The database is not a tracked output, so DVC cannot tell when it is stale: always run.
    progress.step(f"Writing {DATABASE} ({len(datasets)} tables)")
    dvc.repro(root, "build", force=True, single=True)


_DATASET_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*(/[0-9]+)?$")


def _entry(root: Path, fetched: fetch.Fetched) -> Dataset:
    return Dataset(raw=fetched.raw.relative_to(root).as_posix(), **fetched.meta)


def add(root: Path, ref: str, table: str | None = None) -> str:
    """Download a catalogued dataset, pin it and build it into the database."""
    check_version(root)
    portal, dataset_id = catalogue.split_ref(ref)
    if not _DATASET_ID.match(dataset_id) or ".." in dataset_id:
        raise ProjectError(f"'{ref}' is not a valid dataset reference.")
    entry = catalogue.get(ref).entry
    datasets = load_map(root)
    for name, existing in datasets.items():
        if existing.ref == ref:
            raise ProjectError(
                f"Dataset '{ref}' is already in this project as table '{name}'. "
                f"To get its latest data, run: infradb refresh {name}"
            )
    label = entry.title if "/" in dataset_id or len(dataset_id) == 32 else dataset_id
    table = check_table_name(table or default_table_name(portal, label))
    if table in datasets:
        raise ProjectError(f"Table '{table}' already exists in this project. Choose --as.")
    fetched = fetch.fetch(
        root, portal, dataset_id, company=entry.company, licence=entry.licence, access=entry.access
    )
    save_map(root, {**datasets, table: _entry(root, fetched)})
    try:
        build(root)
    except BaseException:
        save_map(root, datasets)
        dvc.remove(root, fetched.raw)
        metadata.restore(metadata.path(root, portal, dataset_id), None)
        raise
    return table


class Outcome(BaseModel):
    """What a refresh or a default-set add did for one table or dataset."""

    table: str
    # Such as "unchanged", "same data", "metadata updated", "updated", "added" or "failed".
    result: str
    detail: str = ""


def _current_classification(entry: Dataset, meta: dict) -> tuple[str | None, str]:
    """Licence and access for a new version: the catalogue's, or the pin's if it is not listed.

    A version keeps the terms it was published under, so a pinned version is never relabelled.
    A portal can restrict or open the dataset afterwards, and that applies only to versions
    fetched from then on.
    """
    try:
        listed = catalogue.get(entry.ref).entry
    except InfradbError:
        return meta.get("licence"), meta.get("access", settings.NOT_CLASSIFIED)
    return listed.licence, listed.access


def _refresh_one(root: Path, table: str, entry: Dataset) -> Outcome:
    raw = root / entry.raw
    pointer = dvc.pointer_path(raw)
    pinned_text = pointer.read_text(encoding="utf-8")
    pinned = dvc.checksum(raw)
    meta = dvc.meta(raw)
    record = metadata.path(root, entry.portal, entry.dataset)
    record_before = metadata.text(record)
    progress.step(f"Asking the portal whether {entry.ref} changed")
    connector = connector_for(settings.get_portal(entry.portal))
    stamp = connector.state(entry.dataset).stamp
    seen = catalogue.stamp_seen(entry.portal, entry.dataset, pinned) or meta.get("portal_stamp")
    if stamp is not None and stamp == seen:
        # A portal can correct a description without touching the data.
        if metadata.capture(record, connector, entry.dataset):
            return _metadata_updated(root, table, record, record_before)
        return Outcome(table=table, result="unchanged", detail="the portal has not updated it")
    licence, access = _current_classification(entry, meta)
    fetched = fetch.fetch(
        root, entry.portal, entry.dataset, company=entry.company, licence=licence, access=access
    )
    if not fetched.changed:
        if fetched.metadata_changed:
            return _metadata_updated(root, table, record, record_before)
        return Outcome(table=table, result="same data", detail="the portal re-published it")
    datasets = load_map(root)
    save_map(root, {**datasets, table: _entry(root, fetched)})
    # A portal that stops offering the pinned format makes the new original a different file.
    moved = fetched.raw != raw
    try:
        build(root)
    except BaseException:
        if moved:
            dvc.remove(root, fetched.raw)
        else:
            pointer.write_text(pinned_text, encoding="utf-8")
        save_map(root, datasets)
        metadata.restore(record, record_before)
        build(root)
        raise
    if moved:
        dvc.remove(root, raw)
    return Outcome(table=table, result="updated", detail=f"{fetched.meta['records_count']} records")


def _metadata_updated(root: Path, table: str, record: Path, before: str | None) -> Outcome:
    """Rebuild so the database shows a record that changed while the data did not."""
    try:
        build(root)
    except BaseException:
        metadata.restore(record, before)
        build(root)
        raise
    return Outcome(
        table=table,
        result="metadata updated",
        detail="the data is the same; its description changed",
    )


def refresh(
    root: Path, table: str | None = None, report: Callable[[Outcome], None] | None = None
) -> list[Outcome]:
    """Check one table, or all, for newer data on its portal and take it when it validates.

    `report` is given each table's outcome as soon as it is known.
    """
    check_version(root)
    datasets = load_map(root)
    if table is not None and table not in datasets:
        raise ProjectError(f"No table '{table}' in this project.")
    names = [table] if table else list(datasets)
    outcomes = []
    for index, name in enumerate(names, start=1):
        with progress.item(index, len(names)):
            try:
                outcome = _refresh_one(root, name, datasets[name])
            except InfradbError as exc:
                outcome = Outcome(table=name, result="failed", detail=str(exc))
        outcomes.append(outcome)
        if report:
            report(outcome)
    return outcomes


def remove(root: Path, table: str) -> None:
    """Drop a table: its map entry, pointer file, original, metadata, tidied and schema files."""
    check_version(root)
    datasets = load_map(root)
    if table not in datasets:
        raise ProjectError(f"No table '{table}' in this project.")
    entry = datasets.pop(table)
    save_map(root, datasets)
    dvc.remove(root, root / entry.raw)
    metadata.restore(metadata.path(root, entry.portal, entry.dataset), None)
    tidy_path(root, table).unlink(missing_ok=True)
    schema_path(root, table).unlink(missing_ok=True)
    # DVC leaves the ignore rule of a stage output behind when its stage goes.
    ignore = tidy_path(root, table).parent / ".gitignore"
    if ignore.exists():
        kept = [line for line in ignore.read_text().splitlines() if line != f"/{table}.parquet"]
        if kept:
            ignore.write_text("\n".join(kept) + "\n")
        else:
            ignore.unlink()
    build(root)


class TableStatus(BaseModel):
    table: str
    ref: str
    retrieved: datetime
    checksum: str
    pointer: str  # "committed", "uncommitted changes" or "missing"
    archived: bool


def status(root: Path) -> list[TableStatus]:
    """For each table: its pin, whether the pin is committed and whether its data is here."""
    datasets = load_map(root)
    pointers = {table: dvc.pointer_path(root / entry.raw) for table, entry in datasets.items()}
    present = [str(pointer) for pointer in pointers.values() if pointer.exists()]
    dirty: set[Path] = set()
    if present:
        changed = subprocess.run(
            ["git", "status", "--porcelain", "--", *present],
            cwd=root, capture_output=True, text=True, check=True,
        ).stdout.splitlines()  # fmt: skip
        top = Path(
            subprocess.run(
                ["git", "rev-parse", "--show-toplevel"],
                cwd=root, capture_output=True, text=True, check=True,
            ).stdout.strip()
        )  # fmt: skip
        dirty = {(top / line[3:]).resolve() for line in changed}
    rows = []
    for table, entry in datasets.items():
        pointer = pointers[table]
        if pointer.exists():
            state = "uncommitted changes" if pointer.resolve() in dirty else "committed"
            checksum = dvc.checksum(root / entry.raw)
        else:
            state, checksum = "missing", ""
        rows.append(
            TableStatus(
                table=table,
                ref=entry.ref,
                retrieved=entry.retrieved,
                checksum=checksum,
                pointer=state,
                archived=bool(checksum) and dvc.cache_object(checksum).exists(),
            )
        )
    return rows


def tidied_columns(portal: str, dataset: str) -> list[tuple[str, list[dict]]]:
    """When run inside a project that has tidied the dataset: its table and column records."""
    try:
        root = find_root()
    except ProjectError:
        return []
    found = []
    for table, entry in load_map(root).items():
        schema = schema_path(root, table)
        if entry.ref == f"{portal}/{dataset}" and schema.exists():
            found.append((table, json.loads(schema.read_text(encoding="utf-8"))["columns"]))
    return found


def add_defaults(
    root: Path, company: str, report: Callable[[Outcome], None] | None = None
) -> list[Outcome]:
    """Add every default dataset of a company. One failure does not stop the rest.

    `report` is given each dataset's outcome as soon as it is known.
    """
    defaults = {name.lower(): refs for name, refs in settings.load_defaults().items()}
    if company.lower() not in defaults:
        known = ", ".join(sorted(settings.load_defaults()))
        raise ProjectError(
            f"No default datasets for '{company}'. Companies with defaults: {known}."
        )
    present = {entry.ref for entry in load_map(root).values()}
    refs = defaults[company.lower()]
    outcomes = []
    for index, ref in enumerate(refs, start=1):
        if ref in present:
            outcome = Outcome(table=ref, result="already added")
        else:
            with progress.item(index, len(refs)):
                try:
                    outcome = Outcome(table=ref, result="added", detail=f"table {add(root, ref)}")
                except InfradbError as exc:
                    outcome = Outcome(table=ref, result="failed", detail=str(exc))
        outcomes.append(outcome)
        if report:
            report(outcome)
    return outcomes
