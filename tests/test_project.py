import json
import subprocess

import pytest

from infradb import __version__, catalogue, dvc, project, readers
from tests.data import sites

A, B = "ukpn-local-authorities", "ukpn-smart-meter-installation-volumes"


@pytest.fixture
def ukpn(fake_ods):
    server = fake_ods["ukpn"]
    server.set_file(A, "parquet", sites(5), 5, "s1")
    server.set_file(B, "parquet", sites(3, start=4), 3, "s1")
    catalogue.refresh(["ukpn"])
    return server


def query(root, sql):
    con = readers.connect(str(root / project.DATABASE))
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def tables(root):
    return sorted(row[0] for row in query(root, "SHOW TABLES"))


def git(root, *args):
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout


def commit(root, message):
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)


def test_init_in_empty_directory_gives_a_buildable_project(make_project):
    root = make_project()
    assert (root / ".git").is_dir() and (root / ".dvc").is_dir()
    assert f'"infradb=={__version__}"' in (root / "pyproject.toml").read_text()
    assert "/infrastructure.duckdb" in (root / ".gitignore").read_text()
    project.build(root)
    assert tables(root) == ["_infradb_columns", "_infradb_tables"]
    assert git(root, "check-ignore", "infrastructure.duckdb").strip() == "infrastructure.duckdb"


def test_init_inside_an_existing_repository_does_not_reinitialise_it(make_project, tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "notes.txt").write_text("mine")
    git(tmp_path, "add", "notes.txt")
    git(tmp_path, "commit", "-q", "-m", "existing work")
    head = git(tmp_path, "rev-parse", "HEAD")
    root = make_project("inner")
    assert not (root / ".git").exists() and (root / ".dvc").is_dir()
    assert git(tmp_path, "rev-parse", "HEAD") == head
    project.build(root)


def test_init_keeps_the_last_rule_of_an_existing_gitignore(make_project, tmp_path):
    (tmp_path / "project").mkdir()
    (tmp_path / "project" / ".gitignore").write_text("*.secret")
    root = make_project()
    assert (root / ".gitignore").read_text().splitlines()[0] == "*.secret"


def test_init_from_a_local_checkout_installs_it_editable(make_project, tmp_path):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    project.init(tmp_path / "local", str(checkout))
    text = (tmp_path / "local" / "pyproject.toml").read_text()
    assert f'infradb = {{ path = "{checkout}", editable = true }}' in text
    project.init(tmp_path / "remote", "https://example.com/infradb.git")
    text = (tmp_path / "remote" / "pyproject.toml").read_text()
    assert 'infradb = { git = "https://example.com/infradb.git" }' in text


def test_init_twice_is_refused(make_project):
    root = make_project()
    with pytest.raises(project.ProjectError, match="already an infradb project"):
        project.init(root)


def test_init_can_be_run_again_after_locking_dependencies_failed(
    make_project, tmp_path, monkeypatch
):
    stub = project.lock_dependencies

    def fail(root):
        raise project.ProjectError("uv lock failed")

    monkeypatch.setattr(project, "lock_dependencies", fail)
    root = tmp_path / "project"
    with pytest.raises(project.ProjectError, match="uv lock failed"):
        project.init(root)
    monkeypatch.setattr(project, "lock_dependencies", stub)
    project.init(root)
    assert (root / ".gitignore").read_text().count("/infrastructure.duckdb\n") == 1
    project.build(root)
    assert tables(root) == ["_infradb_columns", "_infradb_tables"]


def test_database_is_written_in_a_format_duckdb_1_5_tools_can_open(ukpn, make_project):
    root = make_project()
    project.add(root, "ukpn/ukpn-local-authorities", "areas")
    header = (root / project.DATABASE).read_bytes()[:20]
    assert header[8:12] == b"DUCK"
    assert int.from_bytes(header[12:20], "little") == 68


def test_two_datasets_build_into_two_joinable_tables(ukpn, make_project):
    root = make_project()
    assert project.add(root, f"ukpn/{A}") == "ukpn__local_authorities"
    project.add(root, f"ukpn/{B}", "meters")
    assert tables(root) == [
        "_infradb_columns",
        "_infradb_tables",
        "meters",
        "ukpn__local_authorities",
    ]
    joined = query(
        root,
        "SELECT a.site_id, a._dataset, m._dataset FROM ukpn__local_authorities a "
        "JOIN meters m USING (site_id) ORDER BY 1",
    )
    assert joined == [(4, A, B), (5, A, B)]
    listed = query(root, f"SELECT * EXCLUDE (retrieved) FROM {project.TABLE_LIST} ORDER BY 1")
    checksum = dvc.checksum(root / "data/raw/ukpn" / f"{B}.parquet")
    assert listed[0][:6] == ("meters", "UK Power Networks", "ukpn", B, checksum, 3)
    schema = json.loads((root / "data/tidy/meters.schema.json").read_text())
    assert schema["columns"][1]["published"] == "Site Name"
    ignored = git(root, "status", "--porcelain", "--ignored", "-uall", "data/tidy")
    assert "!! data/tidy/meters.parquet" in ignored
    assert "?? data/tidy/meters.schema.json" in ignored


def test_changing_one_original_retidies_only_that_dataset(ukpn, make_project):
    root = make_project()
    project.add(root, f"ukpn/{A}", "a")
    project.add(root, f"ukpn/{B}", "b")
    untouched = (root / "data/tidy/b.parquet").stat().st_mtime_ns
    ukpn.set_file(A, "parquet", sites(9), 9, "s2")
    project.refresh(root, "a")
    assert query(root, "SELECT count(*) FROM a") == [(9,)]
    assert (root / "data/tidy/b.parquet").stat().st_mtime_ns == untouched


def test_removing_a_dataset_from_the_map_rebuilds_without_its_table(ukpn, make_project):
    root = make_project()
    project.add(root, f"ukpn/{A}", "a")
    project.add(root, f"ukpn/{B}", "b")
    datasets = project.load_map(root)
    del datasets["b"]
    project.save_map(root, datasets)
    project.build(root)
    assert tables(root) == ["_infradb_columns", "_infradb_tables", "a"]


def test_missing_database_is_recreated_when_nothing_changed(ukpn, make_project):
    root = make_project()
    project.add(root, f"ukpn/{A}", "a")
    (root / project.DATABASE).unlink()
    project.build(root)
    assert query(root, "SELECT count(*) FROM a") == [(5,)]


def test_second_build_with_nothing_changed_leaves_the_lock_file_alone(ukpn, make_project):
    root = make_project()
    project.add(root, f"ukpn/{A}", "a")
    before = (root / "dvc.lock").read_bytes()
    project.build(root)
    assert (root / "dvc.lock").read_bytes() == before


def test_build_after_checking_out_an_earlier_commit_gives_that_commits_data(ukpn, make_project):
    root = make_project()
    project.add(root, f"ukpn/{A}", "a")
    commit(root, "five sites")
    ukpn.set_file(A, "parquet", sites(9), 9, "s2")
    project.refresh(root, "a")
    commit(root, "nine sites")
    assert query(root, "SELECT count(*) FROM a") == [(9,)]
    git(root, "checkout", "-q", "HEAD~1")
    project.build(root)
    assert query(root, "SELECT count(*) FROM a") == [(5,)]
    assert git(root, "status", "--porcelain") == ""


def test_projects_adding_the_same_bytes_each_keep_their_own_retrieval_date(ukpn, make_project):
    one, two = make_project("one"), make_project("two")
    project.add(one, f"ukpn/{A}", "a")
    project.add(two, f"ukpn/{A}", "a")
    dates = [query(root, "SELECT DISTINCT _retrieved FROM a")[0][0] for root in (one, two)]
    assert dates[0] < dates[1]
    for root, date in zip((one, two), dates, strict=True):
        assert project.load_map(root)["a"].retrieved == date


def test_projects_pinning_different_versions_each_hold_their_own(ukpn, make_project):
    one, two = make_project("one"), make_project("two")
    project.add(one, f"ukpn/{A}", "a")
    ukpn.set_file(A, "parquet", sites(9), 9, "s2")
    project.add(two, f"ukpn/{A}", "a")
    project.build(one)
    project.build(two)
    assert query(one, "SELECT count(*) FROM a") == [(5,)]
    assert query(two, "SELECT count(*) FROM a") == [(9,)]


def test_running_a_different_version_from_the_locked_one_fails_naming_both(make_project):
    root = make_project()
    (root / "uv.lock").write_text('[[package]]\nname = "infradb"\nversion = "9.9.9"\n')
    with pytest.raises(project.ProjectError) as failure:
        project.build(root)
    assert "9.9.9" in str(failure.value) and __version__ in str(failure.value)


def test_failed_tidy_check_leaves_the_previous_database_in_place(fake_ods, make_project):
    server = fake_ods["ukpn"]
    server.formats = ["geojson"]

    def collection(x, y):
        point = {"type": "Point", "coordinates": [x, y]}
        feature = {"type": "Feature", "properties": {"n": 1}, "geometry": point}
        return json.dumps({"type": "FeatureCollection", "features": [feature]}).encode()

    server.set_file(A, "geojson", collection(-0.1276, 51.5072), 1, "s1")
    catalogue.refresh(["ukpn"])
    root = make_project()
    project.add(root, f"ukpn/{A}", "a")
    pointer = dvc.pointer_path(root / "data/raw/ukpn" / f"{A}.geojson").read_text()
    # Coordinates in metres where longitude and latitude are expected cannot be tidied.
    server.set_file(A, "geojson", collection(530043.0, 180358.0), 1, "s2")
    [outcome] = project.refresh(root, "a")
    assert outcome.result == "failed"
    assert "reference system is probably wrong" in outcome.detail
    assert query(root, "SELECT round(ST_X(geom)) FROM a") == [(530043.0,)]
    assert dvc.pointer_path(root / "data/raw/ukpn" / f"{A}.geojson").read_text() == pointer
    project.build(root)


def test_default_table_name_drops_a_repeated_portal_prefix():
    assert project.default_table_name("ukpn", "ukpn-local-authorities") == "ukpn__local_authorities"
    assert project.default_table_name("cadent", "gas-pipes") == "cadent__gas_pipes"
