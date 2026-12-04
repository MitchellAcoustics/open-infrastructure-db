import json
from pathlib import Path

import yaml
from typer.testing import CliRunner

from infradb import catalogue, project, settings
from infradb.cli import app
from tests.data import sites

RECORDED = json.loads((Path(__file__).parent / "fixtures/catalogue_ids.json").read_text())
A, B = "ukpn-local-authorities", "ukpn-smart-meter-installation-volumes"


def test_every_default_exists_in_the_recorded_catalogue_of_its_portal():
    defaults = settings.load_defaults()
    assert set(defaults) == {"UK Power Networks", "SP Energy Networks", "Cadent", "Anglian Water"}
    for company, refs in defaults.items():
        assert refs and len(refs) == len(set(refs)), company
        for ref in refs:
            portal, dataset_id = catalogue.split_ref(ref)
            assert dataset_id in RECORDED["datasets"][portal], ref


def test_no_cadent_default_is_a_per_local_authority_dataset():
    for ref in settings.load_defaults()["Cadent"]:
        dataset_id = ref.split("/", 1)[1]
        assert not dataset_id.startswith(("la_", "mrp_")), ref


def test_defaults_with_one_failing_dataset_adds_the_rest_and_names_the_failure(
    fake_ods, make_project, monkeypatch
):
    fake_ods["ukpn"].set_file(A, "parquet", sites(5), 5, "s1")
    fake_ods["ukpn"].set_file(B, "parquet", sites(3), 3, "s1")
    catalogue.refresh(["ukpn"])
    own = {"defaults": {"UK Power Networks": [f"ukpn/{A}", "ukpn/withdrawn", f"ukpn/{B}"]}}
    settings.user_portals_path().with_name("defaults.yaml").write_text(yaml.safe_dump(own))
    root = make_project()
    monkeypatch.chdir(root)
    result = CliRunner().invoke(app, ["add", "--defaults", "uk power networks"])
    assert result.exit_code == 1
    assert f"ukpn/{A}: added (table ukpn__local_authorities)" in result.output
    assert "ukpn/withdrawn: failed" in result.output
    assert sorted(project.load_map(root)) == [
        "ukpn__local_authorities",
        "ukpn__smart_meter_installation_volumes",
    ]
    again = CliRunner().invoke(app, ["add", "--defaults", "UK Power Networks"])
    assert f"ukpn/{A}: already added" in again.output


def test_defaults_for_an_unknown_company_lists_the_known_ones(make_project, monkeypatch):
    monkeypatch.chdir(make_project())
    result = CliRunner().invoke(app, ["add", "--defaults", "Thames Water"])
    assert result.exit_code == 1
    assert "Anglian Water, Cadent, SP Energy Networks, UK Power Networks" in result.output
