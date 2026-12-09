"""What the database says about its tables and columns."""

import pytest

from infradb import catalogue, dvc, metadata, project
from infradb.errors import InfradbError
from tests.data import sites
from tests.fakeportal import point_feature
from tests.test_project import query

A = "ukpn-local-authorities"
SITE_NAME = "<p>The site's <b>published</b> name</p>"
TABLES, COLUMNS = project.TABLE_LIST, project.COLUMN_LIST
PROVENANCE = ["_company", "_portal", "_dataset", "_retrieved"]


@pytest.fixture
def ukpn(fake_ods):
    server = fake_ods["ukpn"]
    server.set_file(A, "parquet", sites(5), 5, "s1")
    server.datasets[A]["metas"]["default"]["keyword"] = ["Boundaries", "Planning"]
    server.datasets[A]["fields"] = [
        {"name": "site_id", "label": "Site number", "description": None, "type": "int"},
        {"name": "Site Name", "label": "Name of site", "description": SITE_NAME, "type": "text"},
    ]
    catalogue.refresh(["ukpn"])
    return server


@pytest.fixture
def root(ukpn, make_project):
    root = make_project()
    project.add(root, f"ukpn/{A}", "areas")
    return root


def columns(root):
    return query(
        root, f"SELECT * EXCLUDE (table_name) FROM {project.COLUMN_LIST} ORDER BY position"
    )


def comments(root):
    rows = query(
        root,
        "SELECT column_name, comment FROM duckdb_columns() WHERE table_name = 'areas' "
        "ORDER BY column_index",
    )
    return dict(rows)


def test_column_list_has_one_row_per_column_in_table_order(root):
    described = query(root, "DESCRIBE areas")
    listed = columns(root)
    assert [(row[0], row[-1]) for row in listed] == [(row[0], row[1]) for row in described]
    assert [row[1] for row in listed] == list(range(1, len(described) + 1))
    assert listed[0] == ("site_id", 1, "site_id", "Site number", None, "int", "BIGINT")
    assert listed[1] == ("site_name", 2, "Site Name", "Name of site", SITE_NAME, "text", "VARCHAR")
    for row in listed[2:]:
        assert row[2:5] == (None, None, project.PROVENANCE_COMMENTS[row[0]])


def test_comments_carry_the_description_else_a_differing_label(root):
    found = comments(root)
    assert found["site_name"] == SITE_NAME
    assert found["site_id"] == "Site number"
    assert [found[name] for name in PROVENANCE] == list(project.PROVENANCE_COMMENTS.values())
    title = query(root, "SELECT comment FROM duckdb_tables() WHERE table_name = 'areas'")
    assert title == [(ukpn_title(root),)]


def ukpn_title(root):
    return query(root, f"SELECT title FROM {project.TABLE_LIST}")[0][0]


def test_column_whose_label_is_its_published_name_has_no_comment(ukpn, make_project):
    ukpn.datasets[A]["fields"][0]["label"] = "site_id"
    root = make_project()
    project.add(root, f"ukpn/{A}", "areas")
    assert comments(root)["site_id"] is None


def test_table_list_holds_the_portals_fields_and_the_pinned_terms(root, ukpn):
    default = ukpn.datasets[A]["metas"]["default"]
    pinned = dvc.meta(root / "data/raw/ukpn" / f"{A}.parquet")
    (row,) = query(
        root,
        "SELECT title, description, publisher, licence, access, subject, source_url "
        f"FROM {project.TABLE_LIST}",
    )
    assert row[:3] == (default["title"], default["description"], default["publisher"])
    assert "<h2>" in row[1]
    assert row[3:5] == (pinned["licence"], pinned["access"])
    assert row[5] == ["Boundaries", "Planning", "Supporting Information"]
    assert row[6] == f"{ukpn.url}/explore/dataset/{A}/"


def test_dataset_pinned_before_records_were_saved_builds_without_descriptions(root):
    metadata.path(root, "ukpn", A).unlink()
    project.build(root)
    (row,) = query(root, f"SELECT * FROM {project.TABLE_LIST}")
    assert row[0] == "areas" and row[6] == 5
    assert row[7:10] == (None, None, None) and row[12:] == (None, None, None, None, None)
    assert row[10] is not None
    listed = columns(root)
    assert [row[2:5] for row in listed[:2]] == [("site_id", None, None), ("Site Name", None, None)]
    found = comments(root)
    assert found["site_id"] is None and found["site_name"] is None
    assert found["_company"] == project.PROVENANCE_COMMENTS["_company"]
    assert query(root, "SELECT comment FROM duckdb_tables() WHERE table_name = 'areas'") == [
        (None,)
    ]


def test_building_twice_gives_the_same_descriptions_in_the_same_order(root):
    def described():
        lists = [query(root, f"SELECT * FROM {name}") for name in (TABLES, COLUMNS)]
        return lists, comments(root)

    first = described()
    project.build(root)
    assert described() == first


def test_record_that_cannot_be_read_fails_the_build_naming_the_file(root):
    saved = metadata.path(root, "ukpn", A)
    saved.write_text("<<<<<<< HEAD\n")
    with pytest.raises(
        InfradbError, match=r"ukpn-local-authorities\.metadata\.json cannot be read"
    ):
        project.build(root)


def test_stream_table_takes_its_title_and_column_labels_from_the_layer(fake_hub, make_project):
    fake_hub.add_service(
        "catch",
        "Sewerage Catchments",
        [
            {
                "features": [point_feature(n) for n in range(3)],
                "fields": [{"name": "FID", "alias": "Feature number"}, {"name": "NAME"}],
            }
        ],
        source="Anglian Water",
        tags=["Wastewater"],
    )
    catalogue.refresh(["stream"])
    root = make_project()
    project.add(root, "stream/catch/0", "areas")
    labels = {row[2]: (row[0], row[3], row[4]) for row in columns(root) if row[2]}
    assert labels["FID"] == ("fid", "Feature number", None)
    assert labels["NAME"] == ("name", None, None)
    found = comments(root)
    assert found["fid"] == "Feature number" and found["name"] is None
    (row,) = query(root, f"SELECT title, publisher, subject FROM {TABLES}")
    assert row == ("Sewerage Catchments", "Anglian Water", ["Wastewater"])
