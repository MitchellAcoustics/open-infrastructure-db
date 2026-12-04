"""Command-line interface."""

from __future__ import annotations

import json
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from typer.core import TyperGroup

from infradb import __version__, catalogue, dvc, progress, project, readers, settings
from infradb import restore as restoring
from infradb.errors import InfradbError


class _Group(TyperGroup):
    """Turns the tool's own failures into a one-line message and exit status 1."""

    def invoke(self, ctx: Any) -> Any:
        try:
            return super().invoke(ctx)
        except InfradbError as exc:
            typer.echo(f"Error: {exc}", err=True)
            raise typer.Exit(1) from exc


app = typer.Typer(
    cls=_Group,
    help="Find, download and version open data from UK infrastructure companies.",
    no_args_is_help=True,
    pretty_exceptions_enable=False,
)
catalogue_app = typer.Typer(
    help="Refresh the machine-wide catalogue of portal datasets, or open it in other tools."
)
keys_app = typer.Typer(help="Store portal API keys on this machine.")
remote_app = typer.Typer(help="Configure the team's shared location for originals.")
app.add_typer(catalogue_app, name="catalogue")
app.add_typer(keys_app, name="keys")
app.add_typer(remote_app, name="remote")


@contextmanager
def _progress() -> Generator[None]:
    """Show what a long command is doing, on stderr so that stdout stays its result.

    A terminal gets one line that is rewritten in place, with a spinner and the time since
    the command started. Anything else, such as a log file, gets one line per step.
    """
    console = Console(stderr=True)
    if not console.is_terminal:
        latest = ""

        def log(message: str) -> None:
            nonlocal latest
            if message != latest:
                latest = message
                typer.echo(message, err=True)

        with progress.reporting(log):
            yield
        return
    display = Progress(
        SpinnerColumn(),
        TextColumn("{task.description}"),
        TimeElapsedColumn(),
        console=console,
        transient=True,
    )
    task = display.add_task("Starting")
    with display, progress.reporting(lambda message: display.update(task, description=message)):
        yield


def _version(value: bool) -> None:
    if value:
        typer.echo(__version__)
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False, "--version", callback=_version, is_eager=True, help="Show the version and exit."
    ),
) -> None:
    pass


@keys_app.command("set")
def keys_set(portal: str = typer.Argument(..., help="Portal name, for example ukpn.")) -> None:
    """Store an API key for a portal in DVC's user-level config on this machine."""
    target = settings.get_portal(portal)
    key = typer.prompt(f"API key for {target.name} ({target.host})", hide_input=True)
    dvc.set_key(target, key.strip())
    typer.echo(f"Key for {target.name} stored in {dvc.user_config_path()}")


def _age(moment: datetime | None) -> str:
    if moment is None:
        return "never"
    seconds = (datetime.now(UTC) - moment).total_seconds()
    for size, unit in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size:
            number = int(seconds // size)
            return f"{number} {unit}{'s' if number != 1 else ''} ago"
    return "just now"


def _listing_line(listing: catalogue.Listing) -> str:
    line = f"{listing.portal}: {listing.count} datasets, listed {_age(listing.listed_at)}"
    if listing.error:
        line += f". Latest refresh failed {_age(listing.failed_at)}: {listing.error}"
    return line


def _table(headers: list[str], rows: list[list[str]]) -> str:
    widths = [max(len(str(cell)) for cell in column) for column in zip(headers, *rows, strict=True)]
    lines = [
        "  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True)).rstrip()
        for row in [headers, *rows]
    ]
    return "\n".join(lines)


@catalogue_app.command("refresh")
def catalogue_refresh(
    portal: list[str] = typer.Option(None, "--portal", help="Only this portal. Repeatable."),
) -> None:
    """List every dataset on the covered portals into this machine's catalogue."""
    with _progress():
        outcomes = catalogue.refresh(portal or None)
    for outcome in outcomes:
        typer.echo(_listing_line(outcome))
    if any(outcome.error for outcome in outcomes):
        raise typer.Exit(1)


@catalogue_app.command("attach")
def catalogue_attach() -> None:
    """Print the SQL that opens the catalogue, and its datasets view, in any DuckDB client."""
    path = catalogue.prepare()
    typer.echo(f"Catalogue: {path}")
    typer.echo("Run this in DuckDB, DBeaver or any other DuckDB client:")
    typer.echo(f"ATTACH {readers.literal(str(path))} AS catalogue (READ_ONLY);")
    typer.echo("SELECT * FROM catalogue.datasets;")
    typer.echo(
        "While a client holds the catalogue open, infradb commands that use it fail. "
        "Run DETACH catalogue; or close that connection first."
    )
    if catalogue.is_empty():
        typer.echo("The catalogue is empty. Fill it with: infradb catalogue refresh")


@app.command()
def search(
    words: list[str] = typer.Argument(None, help="Words that must all appear."),
    company: str = typer.Option(None, "--company", help="Only this company."),
    sector: str = typer.Option(None, "--sector", help="Only this sector."),
    portal: str = typer.Option(None, "--portal", help="Only this portal."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON."),
) -> None:
    """Search the catalogue by title, description, keywords and field names."""
    if catalogue.is_empty():
        raise InfradbError("The catalogue is empty. Fill it with: infradb catalogue refresh")
    found = catalogue.search(words or [], company=company, sector=sector, portal=portal)
    if as_json:
        typer.echo(json.dumps([item.model_dump(mode="json") for item in found], indent=2))
        return
    rows = [
        [
            item.entry.ref,
            item.entry.title[:60],
            item.entry.company,
            item.entry.access,
            "" if item.entry.records_count is None else str(item.entry.records_count),
            "yes" if item.versions else "no",
            "removed from portal" if item.removed else "",
        ]
        for item in found
    ]
    if rows:
        typer.echo(
            _table(["DATASET", "TITLE", "COMPANY", "ACCESS", "RECORDS", "ARCHIVED", "NOTE"], rows)
        )
    typer.echo(f"{len(rows)} dataset{'s' if len(rows) != 1 else ''} found.")
    for listing in catalogue.listings():
        if portal is None or listing.portal == portal:
            typer.echo(_listing_line(listing))


@app.command()
def show(
    ref: str = typer.Argument(..., help="<portal>/<dataset>"),
    as_json: bool = typer.Option(False, "--json", help="Print JSON."),
) -> None:
    """Show everything the catalogue holds about one dataset."""
    found = catalogue.get(ref)
    if as_json:
        typer.echo(found.model_dump_json(indent=2))
        return
    entry = found.entry
    lines = [
        ("Dataset", entry.ref + ("  (removed from portal)" if found.removed else "")),
        ("Title", entry.title),
        ("Company", entry.company),
        ("Sector", entry.sector),
        ("Licence", entry.licence or "not stated"),
        ("Access", entry.access),
        (
            "Readable",
            {True: "yes", False: "no, not with this machine's key", None: "not stated"}[
                entry.readable
            ],
        ),
        ("Records", "not stated" if entry.records_count is None else str(entry.records_count)),
        ("Last updated", entry.updated or "not stated"),
        ("Formats", ", ".join(entry.formats)),
        ("Spatial", "yes" if entry.has_geometry else "no"),
        ("Keywords", ", ".join(entry.keywords)),
        ("Fields", ", ".join(entry.fields)),
        ("Description", entry.description),
    ]
    for label, value in lines:
        typer.echo(f"{label + ':':<14}{value}")
    if found.versions:
        typer.echo("In the archive on this machine:")
        for version in found.versions:
            typer.echo(
                f"  retrieved {version.retrieved:%Y-%m-%d %H:%M} UTC, {version.format}, "
                f"{version.records_count} records, checksum {version.checksum}"
            )
    else:
        typer.echo("Not in the archive on this machine.")
    for name, columns in project.tidied_columns(entry.portal, entry.dataset_id):
        typer.echo(f"Columns of table {name} in this project (published name -> stored name):")
        for column in columns:
            typer.echo(f"  {column['published']} -> {column['name']} ({column['stored_type']})")


@app.command()
def init(
    directory: Path = typer.Argument(..., help="Directory to create the project in."),
    tool_source: str = typer.Option(
        None,
        "--tool-source",
        help="Git URL, or path to a local checkout (installed editable), to use instead of PyPI.",
    ),
) -> None:
    """Create a project: a git repository that pins datasets and builds one database."""
    project.init(directory, tool_source)
    typer.echo(f"Created project in {directory}")
    typer.echo("Next: cd into it, then run: uv run infradb add <portal>/<dataset>")
    _to_commit(directory.resolve())


def _to_commit(root: Path) -> None:
    """End a command by listing the files it left for the analyst to commit."""
    import subprocess

    changed = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all", "."],
        cwd=root, capture_output=True, text=True, check=True,
    ).stdout.splitlines()  # fmt: skip
    if changed:
        typer.echo("Files to commit:")
        for line in changed:
            typer.echo(f"  {line[3:]}")


@app.command()
def build() -> None:
    """Rebuild the project database from the pinned originals."""
    root = project.find_root()
    with _progress():
        project.build(root)
    typer.echo(f"Built {root / project.DATABASE}")
    _to_commit(root)


@app.command()
def tidy(table: str = typer.Argument(..., help="Table name in infradb.yaml.")) -> None:
    """Tidy one dataset's original into its Parquet file. Run by the pipeline."""
    project.tidy_table(project.find_root(), table)


@app.command("write-database", hidden=True)
def write_database() -> None:
    """Load the tidied tables into the database. Run by the pipeline's build stage."""
    project.write_database(project.find_root())


def _report(outcome: project.Outcome) -> None:
    detail = f" ({outcome.detail})" if outcome.detail else ""
    typer.echo(f"{outcome.table}: {outcome.result}{detail}")


@app.command()
def add(
    ref: str = typer.Argument(None, help="<portal>/<dataset>, as shown by search."),
    table: str = typer.Option(None, "--as", help="Table name to use instead of the default."),
    defaults: str = typer.Option(
        None, "--defaults", help="Add every default dataset of this company instead."
    ),
) -> None:
    """Download a dataset, pin its version and build it into the project database."""
    root = project.find_root()
    if (ref is None) == (defaults is None):
        raise InfradbError("Give either a dataset as <portal>/<dataset> or --defaults <company>.")
    if defaults is not None:
        with _progress():
            outcomes = project.add_defaults(root, defaults, _report)
        _to_commit(root)
        if any(outcome.result == "failed" for outcome in outcomes):
            raise typer.Exit(1)
        return
    with _progress():
        name = project.add(root, ref, table)
    typer.echo(f"Added {ref} as table {name}")
    _to_commit(root)


@app.command()
def refresh(
    table: str = typer.Argument(None, help="Table to refresh. All tables when omitted."),
) -> None:
    """Take newer data from the portals, when there is any and it validates."""
    root = project.find_root()
    with _progress():
        outcomes = project.refresh(root, table, _report)
    _to_commit(root)
    if any(outcome.result == "failed" for outcome in outcomes):
        raise typer.Exit(1)


@app.command()
def remove(table: str = typer.Argument(..., help="Table to remove from the project.")) -> None:
    """Remove a dataset from the project and rebuild the database without it."""
    root = project.find_root()
    with _progress():
        project.remove(root, table)
    typer.echo(f"Removed table {table}")
    _to_commit(root)


@app.command()
def status() -> None:
    """Show each table's pinned version, and whether it is committed and archived here."""
    root = project.find_root()
    rows = [
        [
            item.table,
            item.ref,
            f"{item.retrieved:%Y-%m-%d}",
            item.checksum[:12],
            item.pointer,
            "yes" if item.archived else "no: run infradb restore",
        ]
        for item in project.status(root)
    ]
    if not rows:
        typer.echo("No datasets yet. Add one with: infradb add <portal>/<dataset>")
        return
    typer.echo(_table(["TABLE", "DATASET", "RETRIEVED", "CHECKSUM", "POINTER", "ARCHIVED"], rows))


@app.command()
def restore() -> None:
    """Fetch the exact pinned version of every dataset and rebuild the database."""
    root = project.find_root()
    with _progress():
        result = restoring.restore(root)
    for warning in result.warnings:
        typer.echo(f"Warning: {warning}", err=True)
    for label, names in (
        ("this machine's archive", result.from_archive),
        ("the shared location", result.from_remote),
        ("the portals", result.from_portal),
    ):
        if names:
            typer.echo(f"From {label}: {', '.join(names)}")
    typer.echo(f"Built {root / project.DATABASE}")


@remote_app.command("set")
def remote_set(
    location: str = typer.Argument(..., help="URL or path of the team's shared storage."),
) -> None:
    """Set where this project's originals are shared, in the committed DVC config."""
    root = project.find_root()
    restoring.set_remote(root, location)
    typer.echo(f"Shared location set to {location}")
    _to_commit(root)


@app.command()
def push(
    include_restricted: bool = typer.Option(
        False,
        "--include-restricted",
        help="Also upload datasets that are not openly licensed. Check who can read the "
        "shared location first.",
    ),
) -> None:
    """Upload the pinned originals to the team's shared location."""
    with _progress():
        result = restoring.push(project.find_root(), include_restricted)
    typer.echo(f"Uploaded: {', '.join(result.uploaded) or 'nothing'}")
    for item in result.skipped:
        typer.echo(f"Skipped restricted dataset {item}. Upload it with --include-restricted.")
