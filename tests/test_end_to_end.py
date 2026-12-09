"""The whole journey: once offline against fake portals, once against the real ones."""

import subprocess

import pytest
from typer.testing import CliRunner

from infradb import project, readers
from infradb.cli import app
from tests.data import sites
from tests.fakeportal import point_feature

runner = CliRunner()


def ok(*args):
    result = runner.invoke(app, list(args))
    assert result.exit_code == 0, result.output
    return result.output


def query(root, sql):
    con = readers.connect(str(root / project.DATABASE))
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def test_init_search_add_join_refresh_and_restore_in_a_clone(
    fake_ods, fake_hub, make_project, monkeypatch, tmp_path
):
    areas = "ukpn-local-authorities"
    fake_ods["ukpn"].set_file(areas, "parquet", sites(5), 5, "s1")
    fake_hub.add_service(
        "catch", "Sewerage Catchments", [{"features": [point_feature(n) for n in range(3, 9)]}],
        source="Anglian Water",
    )  # fmt: skip
    root = make_project("analysis")
    monkeypatch.chdir(root)

    ok("catalogue", "refresh")
    assert "stream/catch/0" in ok("search", "sewerage", "--company", "Anglian Water")
    ok("add", f"ukpn/{areas}", "--as", "areas")
    ok("add", "stream/catch/0")
    joined = query(
        root,
        "SELECT a._company, s._company, count(*) FROM areas a "
        "JOIN stream__sewerage_catchments s ON a.site_id = s.fid GROUP BY ALL",
    )
    assert joined == [("UK Power Networks", "Anglian Water", 3)]
    described = query(
        root,
        "SELECT t.title, c.column_name FROM _infradb_columns c JOIN _infradb_tables t "
        "USING (table_name) WHERE c.table_name = 'stream__sewerage_catchments' "
        "AND c.published_name IS NOT NULL ORDER BY c.position",
    )
    assert [row[0] for row in described] == ["Sewerage Catchments"] * len(described)
    assert "fid" in [row[1] for row in described]
    git(root, "add", "-A")
    git(root, "commit", "-qm", "first versions")

    fake_ods["ukpn"].set_file(areas, "parquet", sites(7), 7, "s2")
    assert "areas: updated (7 records)" in ok("refresh")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "newer areas")

    clone = tmp_path / "colleague"
    git(tmp_path, "clone", "-q", str(root), str(clone))
    monkeypatch.chdir(clone)
    assert "From this machine's archive: areas, stream__sewerage_catchments" in ok("restore")
    assert query(clone, "SELECT count(*) FROM areas") == [(7,)]
    assert "committed" in ok("status")


@pytest.mark.live
@pytest.mark.parametrize(
    ("ref", "company"),
    [
        ("ukpn/ukpn-licence-boundaries", "UK Power Networks"),
        ("spen/spen-boundary-information0", "SP Energy Networks"),
        ("cadent/agp-above-ground-pipes-open", "Cadent"),
        ("stream/ee04f0c254fb47efbece5c6181f51513/0", "Anglian Water"),
    ],
)
def test_live_small_open_dataset_from_each_company(ref, company, make_project, monkeypatch):
    portal = ref.split("/")[0]
    root = make_project()
    monkeypatch.chdir(root)
    ok("catalogue", "refresh", "--portal", portal)
    ok("add", ref, "--as", "t")
    rows, companies, geometry = query(
        root,
        "SELECT count(*), any_value(_company), "
        "(SELECT count(*) FROM (DESCRIBE t) WHERE column_type = 'GEOMETRY(''EPSG:27700'')') "
        "FROM t",
    )[0]
    assert rows > 0 and companies == company and geometry >= 1
