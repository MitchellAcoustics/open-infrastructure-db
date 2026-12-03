import os
import stat
import subprocess

import pytest
from typer.testing import CliRunner

from infradb import dvc, settings
from infradb.cli import app

runner = CliRunner()


def test_machine_paths_sit_under_infradb_home(isolated_machine):
    root = isolated_machine / "infradb"
    assert settings.catalogue_path().is_relative_to(root)
    assert settings.cache_dir().is_relative_to(root)


def test_packaged_registry_covers_first_release():
    portals = settings.load_portals()
    assert {"ukpn", "spen", "cadent", "stream"} <= set(portals)
    assert portals["ukpn"].sector == "electricity"
    assert portals["cadent"].sector == "gas"
    assert portals["stream"].sector == "water"


def test_user_registry_adds_a_portal_without_code():
    path = settings.user_portals_path()
    path.parent.mkdir(parents=True)
    path.write_text(
        "portals:\n  nged:\n    type: opendatasoft\n    url: https://example.org\n"
        "    company: National Grid\n    sector: electricity\n    formats: [parquet, csv]\n"
    )
    portals = settings.load_portals()
    assert portals["nged"].company == "National Grid"
    assert "ukpn" in portals


def test_unknown_connector_type_names_the_entry():
    path = settings.user_portals_path()
    path.parent.mkdir(parents=True)
    path.write_text("portals:\n  odd:\n    type: ckan\n    url: https://x\n    sector: gas\n")
    with pytest.raises(settings.SettingsError, match="'odd'.*'ckan'"):
        settings.load_portals()


def test_portal_without_key_is_anonymous():
    assert dvc.get_key("ukpn") is None


def test_keys_set_stores_key_in_dvc_user_config_only(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q", "."], check=True)
    result = runner.invoke(app, ["keys", "set", "ukpn"], input="s3cret-key\n")
    assert result.exit_code == 0, result.output
    assert "s3cret-key" not in result.output
    assert dvc.get_key("ukpn") == "s3cret-key"
    config = dvc.user_config_path()
    assert "s3cret-key" in config.read_text()
    if os.name == "posix":
        assert stat.S_IMODE(config.stat().st_mode) == 0o600
    # nothing was written to the repository the command ran in
    status = subprocess.run(
        ["git", "status", "--porcelain"], capture_output=True, text=True, check=True
    )
    assert status.stdout == ""


def test_key_is_redacted_from_dvc_errors():
    with pytest.raises(dvc.DvcError) as excinfo:
        dvc.run("no-such-command", "Apikey topsecret", secret="topsecret")
    assert "topsecret" not in str(excinfo.value)
