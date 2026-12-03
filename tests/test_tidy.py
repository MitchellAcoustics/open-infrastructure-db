import json
from datetime import UTC, datetime

import pytest

from infradb import checks, readers, tidy
from tests.data import parquet_bytes

RETRIEVED = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
# Charing Cross, in longitude and latitude and in British National Grid.
LON, LAT, EAST, NORTH = -0.1276, 51.5072, 530043.19, 180358.21


@pytest.fixture
def run(tmp_path):
    """Tidy a file and return (column records by published name, rows as dicts, types)."""

    def run(name, body, fmt, source_crs=None):
        raw = tmp_path / name
        raw.write_bytes(body if isinstance(body, bytes) else body.encode())
        out, schema = tmp_path / "tidy" / "t.parquet", tmp_path / "tidy" / "t.schema.json"
        tidy.tidy_file(
            raw, fmt, source_crs, company="UK Power Networks", portal="ukpn",
            dataset="sites", retrieved=RETRIEVED, parquet_out=out, schema_out=schema,
        )  # fmt: skip
        con = readers.connect()
        query = con.execute(f"SELECT * EXCLUDE (_retrieved), _retrieved FROM '{out}'")
        names = [d[0] for d in query.description]
        rows = [dict(zip(names, row, strict=True)) for row in query.fetchall()]
        types = {r[0]: r[1] for r in con.execute(f"DESCRIBE SELECT * FROM '{out}'").fetchall()}
        columns = {c["published"]: c for c in json.loads(schema.read_text())["columns"]}
        return columns, rows, types, con, out

    return run


def csv(*lines):
    return "\r\n".join(lines) + "\r\n"


def test_published_name_becomes_snake_case_and_is_recorded(run):
    body = parquet_bytes("SELECT 'Bow' AS \"Primary Substation Name\"")
    columns, rows, _, _, _ = run("a.parquet", body, "parquet")
    assert rows[0]["primary_substation_name"] == "Bow"
    assert columns["Primary Substation Name"]["name"] == "primary_substation_name"


def test_columns_that_normalise_alike_get_distinct_recorded_names(run):
    body = parquet_bytes('SELECT 1 AS "Site ID", 2 AS "site_id", 3 AS "Site-Id"')
    columns, rows, _, _, _ = run("a.parquet", body, "parquet")
    assert (rows[0]["site_id"], rows[0]["site_id_2"], rows[0]["site_id_3"]) == (1, 2, 3)
    assert [columns[n]["name"] for n in ("Site ID", "site_id", "Site-Id")] == [
        "site_id", "site_id_2", "site_id_3",
    ]  # fmt: skip


def test_published_portal_column_does_not_collide_with_provenance(run):
    columns, rows, _, _, _ = run("a.parquet", parquet_bytes("SELECT 'x' AS _portal"), "parquet")
    assert columns["_portal"]["name"] == "portal"
    assert rows[0]["portal"] == "x" and rows[0]["_portal"] == "ukpn"


def test_csv_zero_padded_identifiers_stay_text(run):
    columns, rows, types, _, _ = run("a.csv", csv("code;n", "007;1", "042;2"), "csv")
    assert [r["code"] for r in rows] == ["007", "042"]
    assert types["code"] == "VARCHAR" and types["n"] == "BIGINT"
    assert columns["code"]["note"] == "converting to BIGINT would change 2 of 2 values"


def test_csv_date_column_with_an_invalid_value_stays_text_with_reason(run):
    body = csv("opened", "2024-01-05", "2024-02-30", "2024-03-01")
    columns, rows, types, _, _ = run("a.csv", body, "csv")
    assert types["opened"] == "VARCHAR"
    assert [r["opened"] for r in rows] == ["2024-01-05", "2024-02-30", "2024-03-01"]
    assert columns["opened"]["note"] == "1 of 3 values are not a valid DATE"
    assert columns["opened"]["stored_type"] == "VARCHAR"


def test_csv_clean_iso_dates_become_dates(run):
    columns, rows, types, _, _ = run("a.csv", csv("opened;x", "2024-01-05;a", ";b"), "csv")
    assert types["opened"] == "DATE"
    assert rows[0]["opened"].isoformat() == "2024-01-05" and rows[1]["opened"] is None
    assert columns["opened"] == {
        "published": "opened", "name": "opened", "published_type": "VARCHAR",
        "stored_type": "DATE",
    }  # fmt: skip


def point(con, out, column="geom"):
    return con.execute(f"SELECT ST_X({column}), ST_Y({column}) FROM '{out}'").fetchall()[0]


def test_parquet_in_longitude_and_latitude_is_transformed(run):
    body = parquet_bytes(f"SELECT ST_SetCRS(ST_Point({LON}, {LAT}), 'OGC:CRS84') AS geo_point_2d")
    _, _, types, con, out = run("a.parquet", body, "parquet", "OGC:CRS84")
    assert types["geo_point_2d"] == "GEOMETRY('EPSG:27700')"
    assert point(con, out, "geo_point_2d") == pytest.approx((EAST, NORTH), abs=0.5)


def feature(x, y):
    return {
        "type": "Feature",
        "properties": {"Site Name": "Charing Cross"},
        "geometry": {"type": "Point", "coordinates": [x, y]},
    }


def test_geojson_in_longitude_and_latitude_is_transformed(run):
    body = json.dumps({"type": "FeatureCollection", "features": [feature(LON, LAT)]})
    columns, rows, types, con, out = run("a.geojson", body, "geojson", "OGC:CRS84")
    assert types["geom"] == "GEOMETRY('EPSG:27700')"
    assert point(con, out) == pytest.approx((EAST, NORTH), abs=0.5)
    assert rows[0]["site_name"] == "Charing Cross"
    assert "OGC_FID" not in columns


def test_geojson_lines_already_in_national_grid_keep_their_coordinates(run):
    body = json.dumps(feature(EAST, NORTH)) + "\n"
    _, _, types, con, out = run("a.geojsonl", body, "geojsonl", "EPSG:27700")
    assert types["geom"] == "GEOMETRY('EPSG:27700')"
    assert point(con, out) == (EAST, NORTH)


def test_column_name_with_quote_and_semicolon_is_tidied(run):
    body = parquet_bytes('SELECT 1 AS "a"";b; DROP TABLE x"')
    columns, rows, _, _, _ = run("a.parquet", body, "parquet")
    assert rows[0]["a_b_drop_table_x"] == 1
    assert columns['a";b; DROP TABLE x']["name"] == "a_b_drop_table_x"


def test_csv_with_a_geometry_cell_over_two_megabytes_is_read(run):
    shape = '{""coordinates"": [' + ", ".join(["[0.1, 51.5]"] * 200_000) + "]}"
    _, rows, _, _, _ = run("a.csv", csv("name;geo_shape", f'big;"{shape}"'), "csv")
    assert len(rows) == 1 and len(rows[0]["geo_shape"]) > 2_000_000


def test_every_row_has_all_four_provenance_columns(run):
    body = parquet_bytes("SELECT i FROM range(3) t(i)")
    _, rows, types, _, _ = run("a.parquet", body, "parquet")
    for row in rows:
        assert row["_company"] == "UK Power Networks"
        assert (row["_portal"], row["_dataset"]) == ("ukpn", "sites")
        assert row["_retrieved"] == RETRIEVED
    assert types["_retrieved"] == "TIMESTAMP WITH TIME ZONE"


def test_original_with_no_rows_tidies_to_an_empty_table(run):
    columns, rows, types, _, _ = run("a.csv", csv("Site Name;Count"), "csv")
    assert rows == []
    assert list(types) == ["site_name", "count", "_company", "_portal", "_dataset", "_retrieved"]
    assert columns["Count"]["note"] == "no values"


def test_geometry_without_a_recorded_reference_system_fails_and_writes_nothing(run, tmp_path):
    body = json.dumps(feature(LON, LAT)) + "\n"
    with pytest.raises(checks.CheckError, match="reference system is not recorded"):
        run("a.geojsonl", body, "geojsonl")
    assert not (tmp_path / "tidy").exists()


def test_wrongly_recorded_reference_system_is_caught(run):
    # National Grid coordinates recorded as longitude and latitude cannot be transformed.
    body = json.dumps(feature(EAST, NORTH)) + "\n"
    with pytest.raises(checks.CheckError, match="reference system is probably wrong"):
        run("a.geojsonl", body, "geojsonl", "OGC:CRS84")
