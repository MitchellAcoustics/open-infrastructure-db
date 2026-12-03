"""Command-line interface."""

from __future__ import annotations

import typer

from infradb import __version__, dvc, settings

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


@keys_app.command("set")
def keys_set(portal: str = typer.Argument(..., help="Portal name, for example ukpn.")) -> None:
    """Store an API key for a portal in DVC's user-level config on this machine."""
    target = settings.get_portal(portal)
    key = typer.prompt(f"API key for {target.name} ({target.host})", hide_input=True)
    dvc.set_key(target, key.strip())
    typer.echo(f"Key for {target.name} stored in {dvc.user_config_path()}")
