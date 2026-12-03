"""Command-line interface."""

from __future__ import annotations

import typer

from infradb import __version__

app = typer.Typer(
    help="Find, download and version open data from UK infrastructure companies.",
    no_args_is_help=True,
    pretty_exceptions_enable=False,
)
catalogue_app = typer.Typer(help="Refresh the machine-wide catalogue of portal datasets.")
keys_app = typer.Typer(help="Store portal API keys on this machine.")
remote_app = typer.Typer(help="Configure the team's shared location for originals.")
app.add_typer(catalogue_app, name="catalogue")
app.add_typer(keys_app, name="keys")
app.add_typer(remote_app, name="remote")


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
