import json
from datetime import UTC, datetime

from typer.testing import CliRunner

from infradb import catalogue
from infradb.cli import app

runner = CliRunner()


def run(*args):
    return runner.invoke(app, list(args))


def found_line(word):
    [line] = [x for x in run("search", word).output.splitlines() if x.startswith("ukpn/")]
    return line


def refs(result):
    return {item["entry"]["dataset_id"] for item in json.loads(result.output)}


def test_unadded_dataset_is_found_by_title_word_and_shown_as_not_archived(fake_ods):
    assert run("catalogue", "refresh").exit_code == 0
    result = run("search", "smart", "meter")
    assert result.exit_code == 0
    [line] = [x for x in result.output.splitlines() if x.startswith("ukpn/")]
    assert "ukpn-smart-meter-installation-volumes" in line
    assert " no" in line
    shown = run("show", "ukpn/ukpn-smart-meter-installation-volumes")
    assert "Not in the archive on this machine." in shown.output
    assert "UK Power Networks" in shown.output


def test_word_only_in_a_field_name_finds_the_dataset(fake_ods):
    fake_ods["ukpn"].datasets["ukpn-local-authorities"]["fields"].append(
        {"name": "zzfeedercode", "label": "x", "type": "text"}
    )
    run("catalogue", "refresh", "--portal", "ukpn")
    assert refs(run("search", "ZZFeederCode", "--json")) == {"ukpn-local-authorities"}


def test_company_and_sector_narrow_results_and_unmatched_stream_item_is_unknown(fake_ods, fake_hub):
    fake_hub.add_file("anglian", "Levels", "CSV", source="Anglian Water")
    fake_hub.add_file("mystery", "Levels", "CSV")
    run("catalogue", "refresh")
    assert refs(run("search", "--sector", "water", "--json")) == {"anglian", "mystery"}
    assert refs(run("search", "--company", "unknown", "--json")) == {"mystery"}
    assert refs(run("search", "levels", "--company", "anglian water", "--json")) == {"anglian"}
    gas = refs(run("search", "--sector", "gas", "--json"))
    assert gas and all(name.startswith("la_pipe") for name in gas)


def test_failed_portal_keeps_earlier_entries_and_reports_failure_and_age(fake_ods):
    run("catalogue", "refresh")
    fake_ods["ukpn"].status = 500
    result = run("catalogue", "refresh")
    assert result.exit_code == 1
    assert "ukpn: 3 datasets, listed just now. Latest refresh failed just now" in result.output
    assert "cadent: 2 datasets" in result.output
    found = run("search", "local", "authorities")
    assert "ukpn/ukpn-local-authorities" in found.output
    assert "Latest refresh failed" in found.output


def test_dataset_missing_from_later_listing_is_marked_removed(fake_ods):
    run("catalogue", "refresh")
    del fake_ods["ukpn"].datasets["ukpn-local-authorities"]
    run("catalogue", "refresh")
    line = found_line("ukpn-local-authorities")
    assert "removed from portal" in line
    assert "(removed from portal)" in run("show", "ukpn/ukpn-local-authorities").output


def test_show_on_archived_dataset_gives_retrieval_dates(fake_ods):
    run("catalogue", "refresh")
    catalogue.record_version(
        "ukpn", "ukpn-local-authorities", "abc123", "parquet", 133,
        datetime(2026, 11, 2, 9, 30, tzinfo=UTC), "2026-11-01T00:00:00+00:00",
    )  # fmt: skip
    shown = run("show", "ukpn/ukpn-local-authorities").output
    assert "In the archive on this machine:" in shown
    assert "retrieved 2026-11-02 09:30 UTC, parquet, 133 records, checksum abc123" in shown
    line = found_line("ukpn-local-authorities")
    assert " yes" in line


def test_search_before_any_refresh_names_the_refresh_command():
    result = run("search", "anything")
    assert result.exit_code == 1
    assert "catalogue is empty" in result.output
    assert "infradb catalogue refresh" in result.output


def test_show_of_unknown_dataset_suggests_a_refresh(fake_ods):
    run("catalogue", "refresh")
    result = run("show", "ukpn/nope")
    assert result.exit_code == 1
    assert "infradb catalogue refresh --portal ukpn" in result.output
