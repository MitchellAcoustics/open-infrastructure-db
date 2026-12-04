import json

import pytest

from infradb import dvc, http, settings
from infradb.connectors.arcgis_hub import ArcgisHubConnector
from infradb.connectors.base import FormatError
from tests.fakeportal import point_feature


def connector():
    return ArcgisHubConnector(settings.get_portal("stream"))


def test_listing_returns_every_item_across_pages(fake_hub):
    for n in range(230):
        fake_hub.add_file(f"csv{n}", f"File {n}", "CSV")
    entries = connector().list_entries()
    assert len(entries) == 230
    assert len({e.dataset_id for e in entries}) == 230


def test_company_comes_from_source_or_access_information(fake_hub):
    fake_hub.add_file("a", "Reservoir levels", "CSV", source="Anglian Water Services")
    fake_hub.add_file("b", "Reservoir levels", "CSV", accessInformation="Anglian Water")
    fake_hub.add_file("c", "STREAM_Data", "CSV")
    companies = {e.dataset_id: e.company for e in connector().list_entries()}
    assert companies == {"a": "Anglian Water", "b": "Anglian Water", "c": "unknown"}


def test_each_layer_of_a_service_is_its_own_entry(fake_hub):
    fake_hub.add_service(
        "item1",
        "Boundaries",
        [
            {"name": "Supply", "fields": ["FID", "AREA"], "geometryType": "esriGeometryPolygon"},
            {"name": "Lookup", "geometryType": None},
        ],
        source="Anglian Water",
    )
    entries = {e.dataset_id: e for e in connector().list_entries()}
    assert set(entries) == {"item1/0", "item1/1"}
    supply = entries["item1/0"]
    assert supply.title == "Boundaries - Supply"
    assert supply.fields == ["FID", "AREA"]
    assert supply.has_geometry and not entries["item1/1"].has_geometry
    assert supply.access == "public"
    assert supply.licence == "CC-BY-4.0"
    assert supply.sector == "water"
    assert supply.updated.startswith("2025-01-15")


def test_layer_larger_than_a_page_downloads_every_feature_once_in_order(fake_hub, tmp_path):
    fake_hub.max_page = 50
    fake_hub.add_service(
        "big", "Overflows", [{"features": [point_feature(n) for n in range(1, 131)]}]
    )
    c = connector()
    assert c.state("big/0").records_count == 130
    plan = c.fetch_plan("big/0")
    assert (plan.format, plan.method, plan.source_crs) == ("geojsonl", "download", "EPSG:27700")
    target = tmp_path / "out.geojsonl"
    c.download("big/0", plan, target)
    ids = [json.loads(line)["properties"]["FID"] for line in target.read_text().splitlines()]
    assert ids == list(range(1, 131))


def test_csv_item_is_downloaded_as_published(fake_hub, tmp_path):
    fake_hub.add_file("nightflow", "Nightflow", "CSV", body=b"a,b\n1,2\n")
    c = connector()
    plan = c.fetch_plan("nightflow")
    assert plan.format == "csv"
    target = tmp_path / "out.csv"
    c.download("nightflow", plan, target)
    assert target.read_bytes() == b"a,b\n1,2\n"


def test_csv_file_host_is_not_sent_the_portal_key(fake_hub, tmp_path):
    dvc.set_key(settings.get_portal("stream"), "hub-key")
    fake_hub.add_file("nightflow", "Nightflow", "CSV", body=b"a,b\n1,2\n")
    c = connector()
    c.download("nightflow", c.fetch_plan("nightflow"), tmp_path / "out.csv")
    sent = dict(zip(fake_hub.requests, fake_hub.request_headers, strict=True))
    assert sent["/api/search/v1/collections/dataset/items/nightflow"]["Authorization"] == (
        "Apikey hub-key"
    )
    assert "Authorization" not in sent["/content/nightflow/data"]


def test_feature_service_hosts_are_not_sent_the_portal_key(fake_hub, tmp_path):
    dvc.set_key(settings.get_portal("stream"), "hub-key")
    fake_hub.add_service("sites", "Sites", [{"features": [point_feature(1)]}])
    c = connector()
    c.list_entries()
    c.state("sites/0")
    c.download("sites/0", c.fetch_plan("sites/0"), tmp_path / "out.geojsonl")
    service = [
        headers
        for path, headers in zip(fake_hub.requests, fake_hub.request_headers, strict=True)
        if "/FeatureServer" in path
    ]
    assert len(service) >= 4
    assert not any("Authorization" in headers for headers in service)


def test_service_that_fails_to_list_its_layers_fails_the_listing(fake_hub):
    fake_hub.add_service("sites", "Sites", [{"features": [point_feature(1)]}])
    fake_hub.layers_status = 500
    with pytest.raises(http.PortalError):
        connector().list_entries()


def test_service_that_is_private_or_gone_lists_no_layers(fake_hub):
    fake_hub.add_service("sites", "Sites", [{"features": [point_feature(1)]}])
    fake_hub.add_file("levels", "Levels", "CSV")
    fake_hub.layers_status = 404
    assert [e.dataset_id for e in connector().list_entries()] == ["levels"]


def test_service_error_sent_with_status_200_fails_the_listing(fake_hub):
    fake_hub.add_service("sites", "Sites", [{"features": [point_feature(1)]}])
    fake_hub.error_code = 503
    with pytest.raises(http.PortalError, match="503"):
        connector().list_entries()


def test_token_required_error_sent_with_status_200_lists_no_layers(fake_hub):
    fake_hub.add_service("sites", "Sites", [{"features": [point_feature(1)]}])
    fake_hub.add_file("levels", "Levels", "CSV")
    fake_hub.error_code = 499
    assert [e.dataset_id for e in connector().list_entries()] == ["levels"]


def test_service_error_sent_with_status_200_is_a_portal_error_for_one_dataset(fake_hub):
    fake_hub.add_service("sites", "Sites", [{"features": [point_feature(1)]}])
    [entry] = connector().list_entries()
    fake_hub.error_code = 503
    with pytest.raises(http.PortalError, match="503"):
        connector().state(entry.dataset_id)


def test_file_geodatabase_is_catalogued_but_cannot_be_fetched(fake_hub):
    fake_hub.add_file("gdb", "Supply area", "File Geodatabase")
    [entry] = connector().list_entries()
    assert entry.formats == ["unsupported: File Geodatabase"]
    with pytest.raises(FormatError, match="stream/gdb.*File Geodatabase.*unsupported"):
        connector().fetch_plan("gdb")
