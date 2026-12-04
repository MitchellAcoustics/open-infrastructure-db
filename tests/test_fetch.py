import pytest

from infradb import catalogue, checks, dvc, fetch, http, settings
from tests.data import sites
from tests.fakeportal import point_feature

DATASET = "ukpn-local-authorities"
DESCRIBE = {"company": "UK Power Networks", "licence": "CC BY 4.0", "access": "Open"}


def cache_objects():
    folder = settings.cache_dir() / "files"
    return [p for p in folder.rglob("*") if p.is_file()] if folder.exists() else []


def get(root, dataset=DATASET, portal="ukpn", **extra):
    return fetch.fetch(root, portal, dataset, **DESCRIBE, **extra)


def test_valid_download_is_archived_with_pointer_and_meta(fake_ods, make_project):
    fake_ods["ukpn"].set_file(DATASET, "parquet", sites(5), 5, "2026-11-01T00:00:00+00:00")
    root = make_project()
    result = get(root)
    raw = root / "data/raw/ukpn/ukpn-local-authorities.parquet"
    assert result.raw == raw and raw.read_bytes() == sites(5)
    assert result.changed
    pointer = dvc.read_pointer(raw)
    assert pointer["meta"] == {
        "portal": "ukpn",
        "dataset": DATASET,
        "company": "UK Power Networks",
        "format": "parquet",
        "method": "import",
        "source_crs": "OGC:CRS84",
        "retrieved": pointer["meta"]["retrieved"],
        "records_count": 5,
        "portal_stamp": "2026-11-01T00:00:00+00:00",
        "licence": "CC BY 4.0",
        "access": "Open",
        "tool_version": pointer["meta"]["tool_version"],
    }
    assert pointer["deps"][0]["path"].endswith(f"catalog/datasets/{DATASET}/exports/parquet")
    assert pointer["deps"][0]["path"].startswith("remote://infradb-ukpn/")
    assert [p.read_bytes() for p in cache_objects()] == [sites(5)]
    [version] = catalogue_versions()
    assert version.checksum == result.checksum == pointer["outs"][0]["md5"]


def catalogue_versions():
    with catalogue._open() as con:
        return catalogue._versions(con, "ukpn", DATASET)[("ukpn", DATASET)]


def test_header_only_file_fails_naming_dataset_and_key_and_leaves_nothing(fake_ods, make_project):
    server = fake_ods["ukpn"]
    server.formats = ["csv"]
    server.set_file(DATASET, "csv", b"a;b;c\n1;2;3\n", 72750, "s1")
    server.keyed[DATASET] = "secret"
    server.reports_visibility = False
    root = make_project()
    with pytest.raises(fetch.FetchError) as failure:
        get(root)
    message = str(failure.value)
    assert "ukpn/ukpn-local-authorities" in message and "72750 records" in message
    assert "infradb keys set ukpn" in message
    assert not list((root / "data").rglob("*.csv*"))
    assert cache_objects() == []


def test_failed_reimport_keeps_earlier_pointer_and_file(fake_ods, make_project):
    server = fake_ods["ukpn"]
    server.set_file(DATASET, "parquet", sites(5), 5, "s1")
    root = make_project()
    raw = get(root).raw
    pointer_before = dvc.pointer_path(raw).read_text()
    server.set_file(DATASET, "parquet", sites(7), 9, "s2")  # portal claims 9, serves 7
    with pytest.raises(checks.CheckError):
        get(root)
    assert dvc.pointer_path(raw).read_text() == pointer_before
    assert raw.read_bytes() == sites(5)
    assert [p.read_bytes() for p in cache_objects()] == [sites(5)]


def test_changed_data_updates_the_pin_and_keeps_source_and_meta(fake_ods, make_project):
    server = fake_ods["ukpn"]
    server.set_file(DATASET, "parquet", sites(5), 5, "s1")
    root = make_project()
    first = get(root)
    server.set_file(DATASET, "parquet", sites(6), 6, "s2")
    second = get(root)
    assert second.changed and second.checksum != first.checksum
    pointer = dvc.read_pointer(second.raw)
    assert pointer["deps"][0]["path"].startswith("remote://infradb-ukpn/")
    assert pointer["meta"]["records_count"] == 6 and pointer["meta"]["portal_stamp"] == "s2"
    assert len(cache_objects()) == 2


def test_same_bytes_leave_the_pointer_untouched(fake_ods, make_project):
    server = fake_ods["ukpn"]
    server.set_file(DATASET, "parquet", sites(5), 5, "s1")
    root = make_project()
    first = get(root)
    before = dvc.pointer_path(first.raw).read_text()
    server.set_file(DATASET, "parquet", sites(5), 5, "s2")
    again = get(root)
    assert not again.changed
    assert dvc.pointer_path(first.raw).read_text() == before
    assert catalogue.stamp_seen("ukpn", DATASET, first.checksum) == "s2"


def test_row_count_that_matches_on_retry_is_accepted(fake_ods, make_project):
    server = fake_ods["ukpn"]
    server.set_file(DATASET, "parquet", sites(5), 5, "s1")
    server.wrong_counts[DATASET] = [4]
    assert get(make_project()).meta["records_count"] == 5


def test_row_count_that_differs_twice_fails_naming_both_counts(fake_ods, make_project):
    server = fake_ods["ukpn"]
    server.set_file(DATASET, "parquet", sites(5), 8, "s1")
    root = make_project()
    with pytest.raises(checks.CheckError, match="5 records but the portal reports 8"):
        get(root)
    assert not list((root / "data").rglob("*.parquet*"))
    assert cache_objects() == []


def test_dropped_feature_service_download_leaves_no_partial_file(fake_hub, make_project):
    fake_hub.max_page = 50
    fake_hub.add_service("big", "Sites", [{"features": [point_feature(n) for n in range(1, 131)]}])
    fake_hub.break_at = 100
    root = make_project()
    with pytest.raises(http.PortalError):
        get(root, dataset="big/0", portal="stream")
    assert [p for p in root.rglob("*") if "big-0" in p.name] == []
    fake_hub.break_at = None
    result = get(root, dataset="big/0", portal="stream")
    assert result.raw == root / "data/raw/stream/big-0.geojsonl"
    assert result.meta["method"] == "download" and result.meta["source_crs"] == "EPSG:27700"
    assert result.meta["records_count"] == 130


def test_two_projects_with_the_same_bytes_share_one_cache_object(fake_ods, make_project):
    fake_ods["ukpn"].set_file(DATASET, "parquet", sites(5), 5, "s1")
    first, second = get(make_project("one")), get(make_project("two"))
    assert first.checksum == second.checksum
    assert len(cache_objects()) == 1


def test_data_that_differs_from_an_expected_pin_is_refused(fake_ods, make_project):
    fake_ods["ukpn"].set_file(DATASET, "parquet", sites(5), 5, "s1")
    root = make_project()
    with pytest.raises(fetch.FetchError, match="no longer matches the pinned version"):
        get(root, expect_checksum="0" * 32)
    assert not list((root / "data").rglob("*.parquet*"))


def test_dataset_the_key_cannot_read_is_refused_before_any_download(fake_ods, make_project):
    server = fake_ods["ukpn"]
    server.set_file(DATASET, "parquet", sites(5), 5, "s1")
    server.keyed[DATASET] = "secret"
    root = make_project()
    with pytest.raises(http.PortalError, match="not readable with this machine's key"):
        get(root)
    assert not [path for path in server.requests if "/exports/parquet" in path]
    assert not (root / "data").exists()


def test_failed_download_keeps_an_original_another_project_pins(fake_ods, make_project):
    server = fake_ods["ukpn"]
    server.set_file(DATASET, "parquet", sites(5), 5, "s1")
    other = get(make_project("other"))
    with pytest.raises(fetch.FetchError, match="no longer matches"):
        get(make_project("mine"), expect_checksum="0" * 32)
    assert dvc.cache_object(other.checksum).exists()


def test_interrupted_download_leaves_the_earlier_pin(fake_ods, make_project, monkeypatch):
    server = fake_ods["ukpn"]
    server.set_file(DATASET, "parquet", sites(5), 5, "s1")
    root = make_project()
    first = get(root)
    pinned = dvc.pointer_path(first.raw).read_text()
    server.set_file(DATASET, "parquet", sites(8), 8, "s2")

    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(catalogue, "record_version", interrupt)
    with pytest.raises(KeyboardInterrupt):
        get(root)
    assert dvc.pointer_path(first.raw).read_text() == pinned
    assert first.raw.read_bytes() == sites(5)


def test_same_bytes_keep_the_terms_they_were_first_retrieved_under(fake_ods, make_project):
    fake_ods["ukpn"].set_file(DATASET, "parquet", sites(5), 5, "s1")
    root = make_project()
    first = get(root)
    again = fetch.fetch(root, "ukpn", DATASET, **{**DESCRIBE, "access": "Shared"})
    assert not again.changed
    assert dvc.meta(first.raw) == first.meta == again.meta


def test_data_only_a_key_can_read_is_recorded_as_restricted(fake_ods, make_project):
    server = fake_ods["ukpn"]
    server.set_file(DATASET, "parquet", sites(5), 5, "s1")
    server.keyed[DATASET] = "secret"
    dvc.set_key(settings.get_portal("ukpn"), "secret")
    result = get(make_project())
    assert result.meta["access"] == settings.KEY_REQUIRED
    assert settings.is_restricted(dvc.meta(result.raw)["access"])


def test_open_data_fetched_with_a_key_keeps_its_open_label(fake_ods, make_project):
    fake_ods["ukpn"].set_file(DATASET, "parquet", sites(5), 5, "s1")
    dvc.set_key(settings.get_portal("ukpn"), "secret")
    assert get(make_project()).meta["access"] == DESCRIBE["access"]


@pytest.mark.parametrize("body", [b"", b"<html>Sign in</html>", b"a,b\n"])
def test_hub_file_that_is_empty_or_unreadable_is_refused(fake_hub, make_project, body):
    fake_hub.add_file("levels", "Levels", "CSV", body=body)
    root = make_project()
    with pytest.raises(fetch.FetchError, match="stream/levels"):
        get(root, dataset="levels", portal="stream")
    assert [p for p in root.rglob("*") if "levels" in p.name] == []
