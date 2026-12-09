import duckdb
import pytest
from typer.testing import CliRunner

import infradb
from infradb import dvc, project, readers, settings
from infradb.cli import app
from tests.data import sites
from tests.test_catalogue import write_old_catalogue

runner = CliRunner()
A, B = "ukpn-local-authorities", "ukpn-smart-meter-installation-volumes"
SHARED = "la_pipe_infrastructure_south_cambridgeshire_shared"


def run(*args):
    return runner.invoke(app, list(args))


def ok(*args):
    result = run(*args)
    assert result.exit_code == 0, result.output
    return result.output


@pytest.fixture
def root(fake_ods, make_project, monkeypatch):
    """An empty project as the working directory, with fake portals already catalogued."""
    fake_ods["ukpn"].set_file(A, "parquet", sites(5), 5, "s1")
    fake_ods["ukpn"].set_file(B, "parquet", sites(3), 3, "s1")
    fake_ods["cadent"].set_file(SHARED, "parquet", sites(4), 4, "s1")
    fake_ods["cadent"].keyed[SHARED] = "granted"
    ok("catalogue", "refresh")
    root = make_project()
    monkeypatch.chdir(root)
    return root


def count(root, table):
    con = readers.connect(str(root / project.DATABASE))
    try:
        return con.execute(f"SELECT count(*) FROM {table}").fetchall()[0][0]
    finally:
        con.close()


def pointer(root, dataset=A):
    return root / "data/raw/ukpn" / f"{dataset}.parquet.dvc"


def downloads(server):
    return [path for path in server.requests if "/exports/parquet" in path]


def test_add_from_an_empty_project_ends_with_a_queryable_table(root):
    output = ok("add", f"ukpn/{A}")
    assert "Added ukpn/ukpn-local-authorities as table ukpn__local_authorities" in output
    assert count(root, "ukpn__local_authorities") == 5
    for name in ["infradb.yaml", "dvc.lock", "data/raw/ukpn/ukpn-local-authorities.parquet.dvc"]:
        assert f"  {name}" in output
    shown = ok("show", f"ukpn/{A}")
    assert "Site Name -> site_name (VARCHAR)" in shown
    assert "In the archive on this machine:" in shown


def test_add_of_an_uncatalogued_dataset_suggests_a_catalogue_refresh(root):
    result = run("add", "ukpn/not-there")
    assert result.exit_code == 1
    assert "infradb catalogue refresh --portal ukpn" in result.output


def test_add_of_a_dataset_already_in_the_project_names_refresh(root):
    ok("add", f"ukpn/{A}", "--as", "areas")
    result = run("add", f"ukpn/{A}")
    assert result.exit_code == 1
    assert "already in this project as table 'areas'" in result.output
    assert "infradb refresh areas" in result.output


def test_shared_dataset_needs_a_key_with_access(root, fake_ods):
    result = run("add", f"cadent/{SHARED}", "--as", "pipes")
    assert result.exit_code == 1
    assert f"cadent/{SHARED}" in result.output and "infradb keys set cadent" in result.output
    assert project.load_map(root) == {}
    dvc.set_key(settings.get_portal("cadent"), "granted")
    ok("add", f"cadent/{SHARED}", "--as", "pipes")
    assert count(root, "pipes") == 4
    assert dvc.read_pointer(root / "data/raw/cadent" / f"{SHARED}.parquet")["meta"]["access"] == (
        "Shared"
    )


def test_refresh_with_an_unchanged_stamp_downloads_nothing(root, fake_ods):
    ok("add", f"ukpn/{A}", "--as", "areas")
    before = len(downloads(fake_ods["ukpn"]))
    assert "areas: unchanged" in ok("refresh", "areas")
    assert len(downloads(fake_ods["ukpn"])) == before


def test_refresh_with_a_new_stamp_but_the_same_bytes_leaves_the_pointer_alone(root, fake_ods):
    ok("add", f"ukpn/{A}", "--as", "areas")
    pinned = pointer(root).read_text()
    fake_ods["ukpn"].set_file(A, "parquet", sites(5), 5, "s2")
    assert "areas: same data" in ok("refresh", "areas")
    assert pointer(root).read_text() == pinned
    before = len(downloads(fake_ods["ukpn"]))
    assert "areas: unchanged" in ok("refresh", "areas")
    assert len(downloads(fake_ods["ukpn"])) == before


def test_refresh_with_changed_data_updates_pin_and_table_and_keeps_the_old_version(root, fake_ods):
    ok("add", f"ukpn/{A}", "--as", "areas")
    old = dvc.checksum(root / "data/raw/ukpn" / f"{A}.parquet")
    fake_ods["ukpn"].set_file(A, "parquet", sites(8), 8, "s2")
    output = ok("refresh", "areas")
    assert "areas: updated (8 records)" in output
    assert "data/raw/ukpn/ukpn-local-authorities.parquet.dvc" in output
    assert count(root, "areas") == 8
    assert dvc.checksum(root / "data/raw/ukpn" / f"{A}.parquet") != old
    assert dvc.cache_object(old).exists()


def test_refresh_after_a_format_change_replaces_the_old_original(root, fake_ods):
    server = fake_ods["ukpn"]
    server.formats = ["csv"]
    server.set_file(A, "csv", b"name;n\na;1\n", 1, "s1")
    ok("add", f"ukpn/{A}", "--as", "areas")
    server.formats = ["csv", "parquet"]
    server.set_file(A, "parquet", sites(8), 8, "s2")
    assert "areas: updated (8 records)" in ok("refresh", "areas")
    assert count(root, "areas") == 8
    assert sorted(p.name for p in (root / "data/raw/ukpn").glob(f"{A}*")) == [
        f"{A}.metadata.json",
        f"{A}.parquet",
        f"{A}.parquet.dvc",
    ]


def test_long_commands_say_what_they_are_doing(root, fake_ods):
    output = ok("add", f"ukpn/{A}", "--as", "areas")
    steps = [
        f"Downloading (5 records) ukpn/{A}",
        f"Checking every record arrived for ukpn/{A}",
        "Tidying table areas",
        "Writing infrastructure.duckdb (1 tables)",
        f"Added ukpn/{A} as table areas",
    ]
    assert [line for line in output.splitlines() if line in steps] == steps
    fake_ods["ukpn"].set_file(A, "parquet", sites(8), 8, "s2")
    ok("add", f"ukpn/{B}", "--as", "meters")
    output = ok("refresh")
    assert f"[1/2] Asking the portal whether ukpn/{A} changed" in output
    assert f"[2/2] Asking the portal whether ukpn/{B} changed" in output
    assert output.index("areas: updated") < output.index("[2/2]")


def test_refresh_of_every_table_reports_each_outcome(root, fake_ods):
    ok("add", f"ukpn/{A}", "--as", "areas")
    ok("add", f"ukpn/{B}", "--as", "meters")
    fake_ods["ukpn"].set_file(B, "parquet", sites(6), 9, "s2")  # portal claims 9, serves 6
    result = run("refresh")
    assert result.exit_code == 1
    assert "areas: unchanged" in result.output
    assert "meters: failed" in result.output and "6 records but the portal reports 9" in (
        result.output
    )
    assert count(root, "meters") == 3


def test_remove_drops_the_table_and_its_files(root):
    ok("add", f"ukpn/{A}", "--as", "areas")
    ok("add", f"ukpn/{B}", "--as", "meters")
    ok("remove", "areas")
    assert list(project.load_map(root)) == ["meters"]
    assert count(root, "meters") == 3
    with pytest.raises(Exception, match="areas"):
        count(root, "areas")
    left = [p.name for p in root.rglob("*") if ".dvc/" not in p.as_posix()]
    assert not [name for name in left if "areas" in name or "local-authorities" in name]


def test_status_flags_uncommitted_pointers_and_missing_originals(root):
    import subprocess

    ok("add", f"ukpn/{A}", "--as", "areas")
    ok("add", f"ukpn/{B}", "--as", "meters")
    subprocess.run(["git", "add", str(pointer(root))], cwd=root, check=True)
    subprocess.run(["git", "commit", "-qm", "pin areas"], cwd=root, check=True)
    dvc.cache_object(dvc.checksum(root / "data/raw/ukpn" / f"{B}.parquet")).unlink()
    lines = {line.split()[0]: line for line in ok("status").splitlines()}
    assert "committed" in lines["areas"] and "uncommitted" not in lines["areas"]
    assert lines["areas"].rstrip().endswith("yes")
    assert "uncommitted changes" in lines["meters"]
    assert "no: run infradb restore" in lines["meters"]


@pytest.mark.parametrize(
    "args",
    [
        ["add", "ukpn/../secrets"],
        ["add", "ukpn/a/b/c"],
        ["add", f"ukpn/{A}", "--as", "../evil"],
        ["add", f"ukpn/{A}", "--as", "data/evil"],
    ],
)
def test_add_rejects_path_separators_and_parent_references(root, args):
    result = run(*args)
    assert result.exit_code == 1
    assert "not a valid dataset reference" in result.output or "cannot be a table name" in (
        result.output
    )
    assert not (root / "data").exists()


@pytest.mark.parametrize("command", [["add", "ukpn/x"], ["build"], ["refresh"], ["status"]])
def test_project_commands_outside_a_project_name_init(command, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = run(*command)
    assert result.exit_code == 1
    assert "infradb init" in result.output


def test_connect_joins_project_tables_to_the_catalogue(root):
    ok("add", f"ukpn/{A}")
    con = infradb.connect()
    try:
        title = con.execute(
            "SELECT d.title FROM _infradb_tables t "
            "JOIN catalogue.datasets d ON d.portal = t.portal AND d.dataset_id = t.dataset"
        ).fetchall()
        assert title == [
            ("Local Authorities and County Councils within UK Power Networks licence areas",)
        ]
        assert con.execute("SELECT count(*) FROM ukpn__local_authorities").fetchone()[0] == 5
        with pytest.raises(duckdb.Error):
            con.execute("CREATE TABLE mine (i INTEGER)")
        with pytest.raises(duckdb.Error):
            con.execute("CREATE TABLE catalogue.mine (i INTEGER)")
    finally:
        con.close()


def test_connect_again_while_an_earlier_connection_is_open(root):
    ok("add", f"ukpn/{A}")
    first = infradb.connect()
    try:
        second = infradb.connect()
        try:
            query = "SELECT count(*) FROM catalogue.datasets"
            assert second.execute(query).fetchone() == first.execute(query).fetchone()
        finally:
            second.close()
    finally:
        first.close()


def test_connect_converts_a_catalogue_from_the_previous_version(root):
    ok("add", f"ukpn/{A}")
    settings.catalogue_path().unlink()
    write_old_catalogue()
    con = infradb.connect(root)
    try:
        refs = con.execute("SELECT ref FROM catalogue.datasets").fetchall()
    finally:
        con.close()
    assert refs == [("ukpn/old-substations",)]


def test_connect_outside_a_project_says_so(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(project.ProjectError, match="not inside an infradb project"):
        infradb.connect()


def test_connect_before_the_first_build_names_the_build_command(root):
    with pytest.raises(project.ProjectError, match="infradb build"):
        infradb.connect()
