import json
import os
import subprocess
import sys
from datetime import UTC, datetime

import duckdb
import pytest
from typer.testing import CliRunner

from infradb import catalogue, settings
from infradb.cli import app
from infradb.connectors.base import CatalogueEntry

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


# The catalogue file format: what DuckDB 1.5 tools can open, and older files converted.

OLD_TABLES = """
CREATE TABLE entries (
    portal VARCHAR, dataset_id VARCHAR, company VARCHAR, sector VARCHAR,
    search_text VARCHAR, entry JSON, removed BOOLEAN DEFAULT false,
    PRIMARY KEY (portal, dataset_id)
);
CREATE TABLE listings (
    portal VARCHAR PRIMARY KEY, listed_at TIMESTAMPTZ, failed_at TIMESTAMPTZ, error VARCHAR
);
CREATE TABLE archive (
    portal VARCHAR, dataset_id VARCHAR, checksum VARCHAR, format VARCHAR,
    records_count BIGINT, retrieved TIMESTAMPTZ, stamp_seen VARCHAR,
    PRIMARY KEY (portal, dataset_id, checksum)
);
"""
OLD_ENTRY = CatalogueEntry(
    portal="ukpn", dataset_id="old-substations", title="Old substations", access="open",
    company="UK Power Networks", sector="electricity", fields=["name"], keywords=["grid"],
)  # fmt: skip


def storage_version(path):
    con = duckdb.connect()
    try:
        con.execute(f"ATTACH '{path}' AS f (READ_ONLY)")
        return con.execute(
            "SELECT tags['storage_version'] FROM duckdb_databases() WHERE database_name = 'f'"
        ).fetchone()[0]
    finally:
        con.close()


def write_old_catalogue(leave_wal=False):
    """A catalogue file as the previous version wrote it: DuckDB 2 format, no datasets view."""
    path = settings.catalogue_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    con.execute(OLD_TABLES)
    if leave_wal:
        con.execute("PRAGMA disable_checkpoint_on_shutdown")
        con.execute("SET wal_autocheckpoint = '1TB'")
    con.execute(
        "INSERT INTO entries VALUES (?, ?, ?, ?, ?, ?, false)",
        ["ukpn", "old-substations", OLD_ENTRY.company, OLD_ENTRY.sector, "old substations",
         OLD_ENTRY.model_dump_json()],
    )  # fmt: skip
    con.execute("INSERT INTO listings VALUES ('ukpn', '2026-11-01 00:00:00+00', NULL, NULL)")
    for checksum, day in (("aaa", 1), ("bbb", 2)):
        con.execute(
            "INSERT INTO archive VALUES ('ukpn', 'old-substations', ?, 'csv', 5, ?, NULL)",
            [checksum, datetime(2026, 11, day, tzinfo=UTC)],
        )
    con.close()
    assert storage_version(path).startswith("v2")
    return path


def test_new_catalogue_is_written_in_the_duckdb_1_5_format(fake_ods):
    run("catalogue", "refresh")
    assert storage_version(settings.catalogue_path()) == "v1.5.0+"


def test_catalogue_from_the_previous_version_is_converted_keeping_every_row():
    path = write_old_catalogue()
    result = run("search", "substations")
    assert result.exit_code == 0, result.output
    assert "ukpn/old-substations" in result.output
    assert storage_version(path) == "v1.5.0+"
    con = duckdb.connect(str(path), read_only=True)
    assert con.execute("SELECT count(*) FROM archive").fetchone()[0] == 2
    assert con.execute("SELECT count(*) FROM listings").fetchone()[0] == 1
    con.close()
    assert not path.with_name(path.name + ".partial").exists()


def test_catalogue_left_with_a_pending_wal_converts_and_reopens():
    path = write_old_catalogue(leave_wal=True)
    assert path.with_name(path.name + ".wal").exists()
    assert run("search", "substations").exit_code == 0
    assert not path.with_name(path.name + ".wal").exists()
    assert storage_version(path) == "v1.5.0+"
    assert "ukpn/old-substations" in run("search", "substations").output


def test_conversion_that_loses_rows_leaves_the_original_untouched(monkeypatch):
    path = write_old_catalogue()
    before = path.read_bytes()

    def lossy_copy(con):
        con.execute("COPY FROM DATABASE old TO new")
        con.execute("DELETE FROM new.archive")

    monkeypatch.setattr(catalogue, "_copy_database", lossy_copy)
    result = run("search", "substations")
    assert result.exit_code == 1
    assert "archive" in result.output
    assert path.read_bytes() == before
    assert not path.with_name(path.name + ".partial").exists()


def partial_copies(path):
    return sorted(path.parent.glob(f"{path.name}.*.partial*"))


def test_conversion_keeps_other_infradb_processes_out_until_its_copy_is_in_place(monkeypatch):
    path = write_old_catalogue()
    seen = {}

    def copy_while_another_process_starts(con):
        con.execute("COPY FROM DATABASE old TO new")
        seen["partials"] = partial_copies(path)
        seen["other"] = subprocess.run(
            [sys.executable, "-c", "from infradb import catalogue; catalogue.prepare()"],
            capture_output=True, text=True,
        )  # fmt: skip

    monkeypatch.setattr(catalogue, "_copy_database", copy_while_another_process_starts)
    result = run("search", "substations")
    assert result.exit_code == 0, result.output
    assert seen["other"].returncode != 0
    assert "CatalogueInUse" in seen["other"].stderr
    assert [p.suffix for p in seen["partials"]].count(".partial") == 1
    assert partial_copies(path) == []
    assert storage_version(path) == "v1.5.0+"
    con = duckdb.connect(str(path), read_only=True)
    assert con.execute("SELECT count(*) FROM archive").fetchone()[0] == 2
    con.close()


def test_conversion_removes_partial_copies_left_by_an_interrupted_one():
    path = write_old_catalogue()
    stale = path.with_name(f"{path.name}.12345-deadbeef.partial")
    stale.write_bytes(b"not a database")
    assert run("search", "substations").exit_code == 0
    assert partial_copies(path) == []
    assert storage_version(path) == "v1.5.0+"


def test_conversion_with_an_unapplied_log_leaves_the_original_untouched(monkeypatch):
    path = write_old_catalogue()
    before = path.read_bytes()
    wal = path.with_name(path.name + ".wal")

    def copy_then_log_appears(con):
        con.execute("COPY FROM DATABASE old TO new")
        wal.write_bytes(b"")

    monkeypatch.setattr(catalogue, "_copy_database", copy_then_log_appears)
    result = run("search", "substations")
    assert result.exit_code == 1
    assert "unapplied log" in result.output
    assert path.read_bytes() == before
    assert partial_copies(path) == []


def test_catalogue_held_open_by_another_program_gives_a_clear_error(fake_ods):
    run("catalogue", "refresh")
    path = settings.catalogue_path()
    holder = subprocess.Popen(
        [sys.executable, "-c",
         "import duckdb, sys, time\n"
         f"c = duckdb.connect(); c.execute(\"ATTACH '{path}' AS cat (READ_ONLY)\")\n"
         "print('ready', flush=True); time.sleep(60)"],
        stdout=subprocess.PIPE, text=True,
    )  # fmt: skip
    try:
        assert holder.stdout.readline().strip() == "ready"
        result = run("catalogue", "refresh")
    finally:
        holder.kill()
        holder.wait()
    assert result.exit_code == 1
    assert str(path) in result.output
    assert "open in another program" in result.output
    assert "Traceback" not in result.output


def test_catalogue_attached_elsewhere_in_this_process_gives_the_same_error(fake_ods):
    run("catalogue", "refresh")
    path = settings.catalogue_path()
    holder = duckdb.connect()
    holder.execute(f"ATTACH '{path}' AS cat (READ_ONLY)")
    try:
        result = run("search", "anything")
    finally:
        holder.close()
    assert result.exit_code == 1
    assert "open in another program" in result.output


# The datasets view: every catalogued dataset with its full metadata.

DATASET_COLUMNS = {
    "portal": "VARCHAR", "dataset_id": "VARCHAR", "ref": "VARCHAR", "title": "VARCHAR",
    "description": "VARCHAR", "company": "VARCHAR", "sector": "VARCHAR", "licence": "VARCHAR",
    "access": "VARCHAR", "readable": "BOOLEAN", "formats": "VARCHAR[]", "fields": "VARCHAR[]",
    "keywords": "VARCHAR[]", "records_count": "BIGINT", "updated": "VARCHAR",
    "has_geometry": "BOOLEAN", "removed": "BOOLEAN", "archived": "BOOLEAN",
    "archived_versions": "BIGINT", "last_retrieved": "TIMESTAMP WITH TIME ZONE",
    "portal_listed_at": "TIMESTAMP WITH TIME ZONE",
}  # fmt: skip


def view_rows(where="true", params=()):
    con = duckdb.connect(str(settings.catalogue_path()), read_only=True)
    try:
        cursor = con.execute(f"SELECT * FROM datasets WHERE {where}", list(params))
        names = [column[0] for column in cursor.description]
        return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]
    finally:
        con.close()


def test_datasets_view_has_one_row_per_entry_with_every_field(fake_ods):
    run("catalogue", "refresh")
    con = duckdb.connect(str(settings.catalogue_path()), read_only=True)
    types = dict(con.execute("SELECT column_name, column_type FROM (DESCRIBE datasets)").fetchall())
    entries = con.execute("SELECT count(*) FROM entries").fetchone()[0]
    con.close()
    assert types == DATASET_COLUMNS
    assert len(view_rows()) == entries == 5


def test_datasets_view_matches_the_catalogue_entry(fake_ods):
    run("catalogue", "refresh")
    expected = catalogue.get("ukpn/ukpn-local-authorities").entry
    [row] = view_rows("ref = ?", ["ukpn/ukpn-local-authorities"])
    for field, value in expected.model_dump().items():
        assert row[field] == value, field
    assert row["fields"] and row["keywords"] is not None


def test_datasets_view_counts_archived_versions(fake_ods):
    run("catalogue", "refresh")
    for checksum, day in (("aaa", 1), ("bbb", 3)):
        catalogue.record_version(
            "ukpn", "ukpn-local-authorities", checksum, "parquet", 1,
            datetime(2026, 11, day, tzinfo=UTC), None,
        )  # fmt: skip
    [fetched] = view_rows("ref = ?", ["ukpn/ukpn-local-authorities"])
    assert fetched["archived"] is True
    assert fetched["archived_versions"] == 2
    assert fetched["last_retrieved"] == datetime(2026, 11, 3, tzinfo=UTC)
    [unfetched] = view_rows("ref = ?", ["ukpn/ukpn-smart-meter-installation-volumes"])
    assert unfetched["archived"] is False
    assert unfetched["archived_versions"] == 0
    assert unfetched["last_retrieved"] is None


def test_datasets_view_keeps_removed_datasets_and_portal_listing_time(fake_ods):
    run("catalogue", "refresh")
    del fake_ods["ukpn"].datasets["ukpn-local-authorities"]
    run("catalogue", "refresh")
    [row] = view_rows("ref = ?", ["ukpn/ukpn-local-authorities"])
    assert row["removed"] is True
    [listing] = catalogue.listings("ukpn")
    assert row["portal_listed_at"] == listing.listed_at


@pytest.mark.skipif(
    not os.environ.get("INFRADB_DUCKDB15_PYTHON"),
    reason="Set INFRADB_DUCKDB15_PYTHON to a Python with DuckDB 1.5 installed to run this check.",
)
def test_duckdb_1_5_can_read_the_datasets_view(fake_ods):
    run("catalogue", "refresh")
    path = settings.catalogue_path()
    result = subprocess.run(
        [os.environ["INFRADB_DUCKDB15_PYTHON"], "-c",
         "import duckdb, sys\n"
         "con = duckdb.connect(sys.argv[1], read_only=True)\n"
         "print(duckdb.__version__, con.execute('SELECT count(*) FROM datasets').fetchone()[0])",
         str(path)],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    version, count = result.stdout.split()
    assert version.startswith("1.5")
    assert int(count) == 5


# infradb catalogue attach: what another DuckDB client needs to open the catalogue.


def attach_statement(output):
    [statement] = [line for line in output.splitlines() if line.startswith("ATTACH ")]
    return statement


def test_attach_prints_the_path_and_a_read_only_attach_statement(fake_ods):
    run("catalogue", "refresh")
    result = run("catalogue", "attach")
    assert result.exit_code == 0, result.output
    path = str(settings.catalogue_path())
    statement = attach_statement(result.output)
    assert path in result.output
    assert path in statement and "READ_ONLY" in statement
    assert "DETACH catalogue" in result.output
    con = duckdb.connect()
    con.execute(statement)
    assert con.execute("SELECT count(*) FROM catalogue.datasets").fetchone()[0] == 5
    con.close()


def test_attach_converts_a_catalogue_from_the_previous_version():
    path = write_old_catalogue()
    statement = attach_statement(run("catalogue", "attach").output)
    assert storage_version(path) == "v1.5.0+"
    con = duckdb.connect()
    con.execute(statement)
    assert con.execute("SELECT ref FROM catalogue.datasets").fetchall() == [
        ("ukpn/old-substations",)
    ]
    con.close()


def test_attach_quotes_a_path_holding_a_quote(tmp_path, monkeypatch):
    monkeypatch.setenv("INFRADB_HOME", str(tmp_path / "it's here"))
    statement = attach_statement(run("catalogue", "attach").output)
    con = duckdb.connect()
    con.execute(statement)
    assert con.execute("SELECT count(*) FROM catalogue.datasets").fetchone()[0] == 0
    con.close()


def test_attach_on_an_empty_catalogue_suggests_a_refresh():
    result = run("catalogue", "attach")
    assert result.exit_code == 0
    assert "infradb catalogue refresh" in result.output
