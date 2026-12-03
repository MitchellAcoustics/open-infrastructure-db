import pytest

from infradb import checks, readers
from infradb.tidy import Column


def test_row_count_passes_when_equal_or_unknown_and_names_both_counts_otherwise():
    checks.row_count("ukpn/x", 5, 5)
    checks.row_count("stream/x", 5, None)
    with pytest.raises(checks.CheckError, match="ukpn/x.*4 records.*reports 5"):
        checks.row_count("ukpn/x", 4, 5)


@pytest.fixture
def con():
    con = readers.connect()
    con.execute("CREATE TABLE source AS SELECT * FROM (VALUES ('1'), ('2')) t(n)")
    yield con
    con.close()


PROVENANCE = "'c' AS _company, 'p' AS _portal, 'd' AS _dataset, now() AS _retrieved"
COLUMNS = [Column(published="n", name="n", published_type="VARCHAR", stored_type="BIGINT")]


def check(con, select, converted=()):
    con.execute(f"CREATE TABLE tidied AS {select}")
    checks.tidied(con, "source", "tidied", COLUMNS, list(converted), [], "ukpn/x")


def test_tidied_table_that_holds_everything_passes(con):
    check(con, f"SELECT n::BIGINT AS n, {PROVENANCE} FROM source", [("n", "n")])


def test_lost_row_fails(con):
    with pytest.raises(checks.CheckError, match="row count from 2 to 1"):
        check(con, f"SELECT n, {PROVENANCE} FROM source LIMIT 1")


def test_lost_column_fails(con):
    with pytest.raises(checks.CheckError, match="lost published columns: n"):
        check(con, f"SELECT {PROVENANCE} FROM source")


def test_empty_provenance_fails(con):
    broken = PROVENANCE.replace("'p' AS _portal", "NULL AS _portal")
    with pytest.raises(checks.CheckError, match="_portal empty"):
        check(con, f"SELECT n, {broken} FROM source")


def test_geometry_outside_national_grid_fails(con):
    with pytest.raises(checks.CheckError, match="geometry column 'g'"):
        check(con, f"SELECT n, ST_Point(0, 0) AS g, {PROVENANCE} FROM source")


def test_changed_value_fails(con):
    with pytest.raises(checks.CheckError, match="changed 1 values in column 'n'"):
        check(con, f"SELECT (n::BIGINT * 2 - 1) AS n, {PROVENANCE} FROM source", [("n", "n")])
