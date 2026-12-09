import shutil
import subprocess

import pytest
from typer.testing import CliRunner

from infradb import catalogue, dvc, project, readers, restore, settings
from infradb.cli import app
from tests.data import sites

A, B = "ukpn-local-authorities", "ukpn-smart-meter-installation-volumes"
SHARED = "la_pipe_infrastructure_south_cambridgeshire_shared"


def git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def commit(root, message="pin"):
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)


def clone(root, name="clone"):
    target = root.parent / name
    git(root.parent, "clone", "-q", str(root), str(target))
    return target


def empty_archive():
    shutil.rmtree(settings.cache_dir())


def count(root, table):
    con = readers.connect(str(root / project.DATABASE))
    try:
        return con.execute(f"SELECT count(*) FROM {table}").fetchall()[0][0]
    finally:
        con.close()


def exports(server):
    return [path for path in server.requests if "/exports/" in path]


@pytest.fixture
def ukpn(fake_ods):
    server = fake_ods["ukpn"]
    server.set_file(A, "parquet", sites(5), 5, "s1")
    server.set_file(B, "parquet", sites(3), 3, "s1")
    fake_ods["cadent"].set_file(SHARED, "parquet", sites(4), 4, "s1")
    catalogue.refresh()
    return server


@pytest.fixture
def root(ukpn, make_project):
    root = make_project()
    project.add(root, f"ukpn/{A}", "areas")
    project.add(root, f"ukpn/{B}", "meters")
    return root


def test_clone_restores_from_the_machine_archive_without_any_request(root, ukpn):
    commit(root)
    copy = clone(root)
    before = list(ukpn.requests)
    result = restore.restore(copy)
    assert sorted(result.from_archive) == ["areas", "meters"]
    assert ukpn.requests == before
    assert (count(copy, "areas"), count(copy, "meters")) == (5, 3)


def test_clone_with_an_empty_archive_restores_from_the_shared_location(root, ukpn, tmp_path):
    restore.set_remote(root, str(tmp_path / "shared"))
    assert restore.push(root).uploaded == ["areas", "meters"]
    commit(root)
    copy = clone(root)
    empty_archive()
    before = len(exports(ukpn))
    result = restore.restore(copy)
    assert sorted(result.from_remote) == ["areas", "meters"]
    assert len(exports(ukpn)) == before
    assert count(copy, "areas") == 5


def test_new_machine_restores_from_the_shared_location(root, ukpn, tmp_path):
    restore.set_remote(root, str(tmp_path / "shared"))
    restore.push(root)
    commit(root)
    copy = clone(root)
    empty_archive()
    # A machine that has never downloaded from the portal has no DVC remote for it.
    dvc.user_config_path().unlink()
    dvc._ensure_remote.cache_clear()
    ukpn.set_file(A, "parquet", sites(9), 9, "s2")
    result = restore.restore(copy)
    assert sorted(result.from_remote) == ["areas", "meters"]
    assert count(copy, "areas") == 5


def test_fetch_that_dvc_cannot_run_reports_why(root, tmp_path):
    restore.set_remote(root, str(tmp_path / "shared"))
    dvc.user_config_path().unlink()
    raw = root / project.load_map(root)["areas"].raw
    assert "infradb-ukpn" in (dvc.fetch(root, raw) or "")


def test_missing_pointer_file_is_named(root):
    dvc.pointer_path(root / project.load_map(root)["areas"].raw).unlink()
    with pytest.raises(project.ProjectError, match="areas.*no pointer file"):
        restore.restore(root)


def test_pin_made_by_another_version_is_warned_about(root):
    raw = root / project.load_map(root)["areas"].raw
    dvc.write_meta(raw, {**dvc.meta(raw), "tool_version": "0.0.1"})
    assert any("infradb 0.0.1" in warning for warning in restore.restore(root).warnings)


def test_reclassified_dataset_is_no_longer_pushed_after_refresh(root, ukpn, tmp_path):
    restore.set_remote(root, str(tmp_path / "shared"))
    with catalogue._open() as con:
        con.execute(
            'UPDATE entries SET entry = json_merge_patch(entry, \'{"access": "Shared"}\') '
            "WHERE dataset_id = ?",
            [A],
        )
    ukpn.set_file(A, "parquet", sites(6), 6, "s2")
    assert project.refresh(root, "areas")[0].result == "updated"
    result = restore.push(root)
    assert result.uploaded == ["meters"]
    assert result.skipped == [f"areas (ukpn/{A}, access 'Shared')"]


def reclassify(dataset, access):
    with catalogue._open() as con:
        con.execute(
            "UPDATE entries SET entry = json_merge_patch(entry, ?) WHERE dataset_id = ?",
            [f'{{"access": "{access}"}}', dataset],
        )


def test_version_retrieved_as_open_stays_open_when_the_dataset_is_later_restricted(
    root, ukpn, tmp_path
):
    restore.set_remote(root, str(tmp_path / "shared"))
    raw = root / project.load_map(root)["areas"].raw
    retrieved_as = dvc.meta(raw)["access"]
    reclassify(A, "Shared")
    assert project.refresh(root, "areas")[0].result == "unchanged"
    assert dvc.meta(raw)["access"] == retrieved_as
    assert restore.push(root).skipped == []


def test_new_version_of_a_dataset_the_portal_opened_is_open_and_the_old_one_stays_restricted(
    root, ukpn, tmp_path
):
    restore.set_remote(root, str(tmp_path / "shared"))
    raw = root / project.load_map(root)["areas"].raw
    reclassify(A, "Shared")
    ukpn.set_file(A, "parquet", sites(6), 6, "s2")
    project.refresh(root, "areas")
    restricted_pin = dvc.pointer_path(raw).read_text()
    assert dvc.meta(raw)["access"] == "Shared"
    reclassify(A, "Open")
    assert project.refresh(root, "areas")[0].result == "unchanged"
    assert dvc.pointer_path(raw).read_text() == restricted_pin
    ukpn.set_file(A, "parquet", sites(7), 7, "s3")
    assert project.refresh(root, "areas")[0].result == "updated"
    assert dvc.meta(raw)["access"] == "Open"
    assert restore.push(root).skipped == []


def test_clone_restores_from_a_portal_still_serving_the_same_bytes(root, ukpn):
    commit(root)
    copy = clone(root)
    empty_archive()
    result = restore.restore(copy)
    assert sorted(result.from_portal) == ["areas", "meters"]
    assert count(copy, "meters") == 3
    assert (
        subprocess.run(
            ["git", "status", "--porcelain"], cwd=copy, capture_output=True, text=True
        ).stdout
        == ""
    )


def test_one_unavailable_version_fails_naming_it_and_leaves_the_database(root, ukpn):
    commit(root)
    database = (root / project.DATABASE).read_bytes()
    empty_archive()
    ukpn.set_file(A, "parquet", sites(9), 9, "s2")
    with pytest.raises(project.ProjectError) as failure:
        restore.restore(root)
    message = str(failure.value)
    assert f"ukpn/{A} (table areas)" in message and "no longer matches" in message
    assert f"ukpn/{B}" not in message and "Nothing was built" in message
    assert (root / project.DATABASE).read_bytes() == database
    assert (
        subprocess.run(
            ["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True
        ).stdout
        == ""
    )


def test_two_unavailable_versions_are_named_in_one_failure(root, ukpn):
    empty_archive()
    ukpn.set_file(A, "parquet", sites(9), 9, "s2")
    ukpn.set_file(B, "parquet", sites(9), 9, "s2")
    with pytest.raises(project.ProjectError) as failure:
        restore.restore(root)
    assert f"ukpn/{A}" in str(failure.value) and f"ukpn/{B}" in str(failure.value)


def test_restoring_an_earlier_commit_gives_that_commits_versions(root, ukpn):
    commit(root, "five")
    ukpn.set_file(A, "parquet", sites(9), 9, "s2")
    project.refresh(root, "areas")
    commit(root, "nine")
    git(root, "checkout", "-q", "HEAD~1")
    restore.restore(root)
    assert count(root, "areas") == 5


@pytest.fixture
def with_shared(root, fake_ods):
    fake_ods["cadent"].keyed[SHARED] = "granted"
    dvc.set_key(settings.get_portal("cadent"), "granted")
    project.add(root, f"cadent/{SHARED}", "pipes")
    return root


def remote_objects(folder):
    return [p for p in folder.rglob("*") if p.is_file()]


def test_push_skips_restricted_originals_unless_asked(with_shared, tmp_path):
    shared = tmp_path / "shared"
    restore.set_remote(with_shared, str(shared))
    result = restore.push(with_shared)
    assert result.uploaded == ["areas", "meters"]
    assert result.skipped == [f"pipes (cadent/{SHARED}, access 'Shared')"]
    assert len(remote_objects(shared)) == 2
    everything = restore.push(with_shared, include_restricted=True)
    assert everything.uploaded == ["areas", "meters", "pipes"] and everything.skipped == []
    assert len(remote_objects(shared)) == 3


def test_missing_restricted_original_needs_the_analysts_own_access(with_shared, tmp_path):
    restore.set_remote(with_shared, str(tmp_path / "shared"))
    restore.push(with_shared)
    commit(with_shared)
    empty_archive()
    dvc.set_key(settings.get_portal("cadent"), "a colleague's key without access")
    with pytest.raises(project.ProjectError) as failure:
        restore.restore(with_shared)
    message = str(failure.value)
    assert f"cadent/{SHARED} (table pipes) is restricted ('Shared')" in message
    assert "your own key with access" in message and "infradb keys set cadent" in message
    assert "The download failed with: " in message and "Request access on the portal" in message
    assert "areas" not in message


def test_push_without_a_shared_location_names_remote_set(root):
    with pytest.raises(project.ProjectError, match="infradb remote set"):
        restore.push(root)


@pytest.mark.parametrize(
    "location",
    ["s3://user:hunter2@bucket/data", "https://example.com/store?token=abc", "ssh://me@host/x"],
)
def test_shared_location_with_credentials_is_refused(root, location):
    config = (root / ".dvc/config").read_text()
    with pytest.raises(project.ProjectError, match="git-ignored local config"):
        restore.set_remote(root, location)
    assert (root / ".dvc/config").read_text() == config


def test_commands_report_sources_and_skips(with_shared, tmp_path, monkeypatch):
    monkeypatch.chdir(with_shared)
    runner = CliRunner()
    assert runner.invoke(app, ["remote", "set", str(tmp_path / "shared")]).exit_code == 0
    pushed = runner.invoke(app, ["push"])
    assert "Uploaded: areas, meters" in pushed.output
    assert "Skipped restricted dataset pipes" in pushed.output
    restored = runner.invoke(app, ["restore"])
    assert restored.exit_code == 0
    assert "From this machine's archive: areas, meters, pipes" in restored.output


def test_pin_made_before_records_were_saved_restores_from_the_portal_without_one(root, ukpn):
    for record in (root / "data/raw/ukpn").glob("*.metadata.json"):
        record.unlink()
    commit(root)
    copy = clone(root)
    empty_archive()
    result = restore.restore(copy)
    assert sorted(result.from_portal) == ["areas", "meters"]
    assert list((copy / "data/raw/ukpn").glob("*.metadata.json")) == []
    con = readers.connect(str(copy / project.DATABASE))
    try:
        described = con.execute(
            "SELECT title, description FROM _infradb_tables ORDER BY table_name"
        ).fetchall()
    finally:
        con.close()
    assert described == [(None, None), (None, None)]
    status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=copy, capture_output=True, text=True
    )
    assert status.stdout == ""
