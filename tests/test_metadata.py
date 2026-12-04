"""The portal's metadata record is saved, updated and removed together with the pin."""

import json

import pytest

from infradb import catalogue, dvc, fetch, http, project
from infradb.errors import InfradbError
from tests.data import sites
from tests.test_project import git

A = "ukpn-local-authorities"


@pytest.fixture
def ukpn(fake_ods):
    server = fake_ods["ukpn"]
    server.set_file(A, "parquet", sites(5), 5, "s1")
    catalogue.refresh(["ukpn"])
    return server


@pytest.fixture
def root(ukpn, make_project):
    root = make_project()
    project.add(root, f"ukpn/{A}", "areas")
    return root


def saved(root):
    return root / "data" / "raw" / "ukpn" / f"{A}.metadata.json"


def pointer(root):
    return root / "data" / "raw" / "ukpn" / f"{A}.parquet.dvc"


def describe(server, text):
    server.datasets[A]["metas"]["default"]["description"] = text


def refresh(root):
    (outcome,) = project.refresh(root, "areas")
    return outcome.result


def fail_next_build(monkeypatch):
    """Make the next build fail, and later ones work."""
    real, calls = project.build, []

    def build(root):
        calls.append(root)
        if len(calls) == 1:
            raise project.ProjectError("the build broke")
        real(root)

    monkeypatch.setattr(project, "build", build)


def test_add_saves_the_record_beside_the_pointer_for_git_to_track(root, ukpn):
    content = json.loads(saved(root).read_text())
    assert content["portal"] == "ukpn" and content["dataset"] == A
    assert (
        content["record"]["metas"]["default"]["title"]
        == (ukpn.datasets[A]["metas"]["default"]["title"])
    )
    assert content["record"]["fields"] == ukpn.datasets[A]["fields"]
    untracked = git(root, "status", "--porcelain", "--untracked-files=all")
    assert f"?? data/raw/ukpn/{A}.metadata.json" in untracked


def test_add_fails_whole_when_the_metadata_cannot_be_read(ukpn, make_project, monkeypatch):
    from infradb.connectors.opendatasoft import OpendatasoftConnector

    def broken(self, dataset_id):
        raise http.PortalError("the portal did not answer")

    monkeypatch.setattr(OpendatasoftConnector, "metadata_record", broken)
    root = make_project()
    with pytest.raises(InfradbError, match="did not answer"):
        project.add(root, f"ukpn/{A}", "areas")
    assert not list((root / "data").rglob("*.*"))


def test_add_whose_build_fails_leaves_no_metadata_file(ukpn, make_project, monkeypatch):
    root = make_project()
    fail_next_build(monkeypatch)
    with pytest.raises(project.ProjectError):
        project.add(root, f"ukpn/{A}", "areas")
    assert not saved(root).exists()


def test_failed_download_over_a_pin_keeps_the_earlier_record(root, ukpn):
    before = saved(root).read_text()
    describe(ukpn, "Edited")
    ukpn.set_file(A, "parquet", b"not parquet", 9, "s2")
    assert refresh(root) == "failed"
    assert saved(root).read_text() == before


def test_refresh_with_nothing_changed_leaves_the_record_alone(root):
    before = saved(root).stat().st_mtime_ns
    assert refresh(root) == "unchanged"
    assert saved(root).stat().st_mtime_ns == before


def test_refresh_takes_a_metadata_edit_and_keeps_the_pin(root, ukpn):
    pinned = pointer(root).read_text()
    describe(ukpn, "Edited description")
    assert refresh(root) == "metadata updated"
    assert json.loads(saved(root).read_text())["record"]["metas"]["default"]["description"] == (
        "Edited description"
    )
    assert pointer(root).read_text() == pinned


def test_refresh_takes_a_metadata_edit_when_identical_data_was_republished(root, ukpn):
    pinned = pointer(root).read_text()
    describe(ukpn, "Edited description")
    ukpn.set_file(A, "parquet", sites(5), 5, "s2")
    assert refresh(root) == "metadata updated"
    assert "Edited description" in saved(root).read_text()
    assert pointer(root).read_text() == pinned


def test_refresh_with_new_data_saves_the_new_record(root, ukpn):
    describe(ukpn, "Edited description")
    ukpn.set_file(A, "parquet", sites(6), 6, "s2")
    assert refresh(root) == "updated"
    assert "Edited description" in saved(root).read_text()


def test_refresh_gives_an_older_pin_its_record(root):
    saved(root).unlink()
    assert refresh(root) == "metadata updated"
    assert saved(root).exists()


@pytest.mark.parametrize("stamp", ["s1", "s2"])
def test_metadata_only_refresh_whose_build_fails_restores_the_record(
    root, ukpn, monkeypatch, stamp
):
    before = saved(root).read_text()
    describe(ukpn, "Edited description")
    ukpn.set_file(A, "parquet", sites(5), 5, stamp)
    fail_next_build(monkeypatch)
    assert refresh(root) == "failed"
    assert saved(root).read_text() == before


def test_new_data_refresh_whose_build_fails_restores_the_record(root, ukpn, monkeypatch):
    before = saved(root).read_text()
    pinned = pointer(root).read_text()
    describe(ukpn, "Edited description")
    ukpn.set_file(A, "parquet", sites(6), 6, "s2")
    fail_next_build(monkeypatch)
    assert refresh(root) == "failed"
    assert saved(root).read_text() == before
    assert pointer(root).read_text() == pinned


def test_refresh_fails_for_the_table_when_the_metadata_cannot_be_read(root, monkeypatch):
    from infradb.connectors.opendatasoft import OpendatasoftConnector

    before = saved(root).read_text()

    def broken(self, dataset_id):
        raise http.PortalError("the portal did not answer")

    monkeypatch.setattr(OpendatasoftConnector, "metadata_record", broken)
    assert refresh(root) == "failed"
    assert saved(root).read_text() == before


def test_fetching_an_expected_pin_never_replaces_the_committed_record(root, ukpn):
    before = saved(root).read_text()
    describe(ukpn, "Edited description")
    raw = root / "data" / "raw" / "ukpn" / f"{A}.parquet"
    meta = dvc.meta(raw)
    fetch.fetch(
        root, "ukpn", A, company="UK Power Networks", licence=meta.get("licence"),
        access=meta["access"], expect_checksum=dvc.checksum(raw), expect_format="parquet",
    )  # fmt: skip
    assert saved(root).read_text() == before


def test_remove_deletes_the_record(root):
    project.remove(root, "areas")
    assert not saved(root).exists()


def fail_after_capture(monkeypatch):
    """Make a download fail at its last step, after the record was saved."""

    def broken(*args, **kwargs):
        raise InfradbError("the catalogue could not be written")

    monkeypatch.setattr(catalogue, "record_version", broken)


def test_add_that_fails_after_saving_the_record_leaves_no_record(ukpn, make_project, monkeypatch):
    root = make_project()
    fail_after_capture(monkeypatch)
    with pytest.raises(InfradbError, match="catalogue could not be written"):
        project.add(root, f"ukpn/{A}", "areas")
    assert not saved(root).exists()


def test_refresh_that_fails_after_saving_the_record_keeps_the_earlier_one(root, ukpn, monkeypatch):
    before = saved(root).read_bytes()
    ukpn.set_file(A, "parquet", sites(7), 7, "s2")
    describe(ukpn, "A corrected description")
    fail_after_capture(monkeypatch)
    assert refresh(root) == "failed"
    assert saved(root).read_bytes() == before


def test_metadata_only_refresh_reaches_the_database_and_keeps_the_pinned_terms(root, ukpn):
    licence = dvc.meta(root / "data/raw/ukpn" / f"{A}.parquet")["licence"]
    describe(ukpn, "A corrected description")
    ukpn.datasets[A]["metas"]["default"]["license"] = "Some other licence"
    assert refresh(root) == "metadata updated"
    con = project.readers.connect(str(root / project.DATABASE))
    try:
        row = con.execute("SELECT description, licence FROM _infradb_tables").fetchone()
    finally:
        con.close()
    assert row == ("A corrected description", licence)
