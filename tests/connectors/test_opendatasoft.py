import pytest

from infradb import dvc, http, settings
from infradb.connectors.base import FormatError
from infradb.connectors.opendatasoft import OpendatasoftConnector


def connector(name):
    return OpendatasoftConnector(settings.get_portal(name))


def test_listing_returns_every_dataset_with_its_details(fake_ods):
    # more datasets than one page, so paging is exercised
    server = fake_ods["ukpn"]
    template = server.datasets["ukpn-smart-meter-installation-volumes"]
    for n in range(230):
        server.datasets[f"extra-{n}"] = {**template, "dataset_id": f"extra-{n}"}
    entries = {e.dataset_id: e for e in connector("ukpn").list_entries()}
    assert len(entries) == 233
    la = entries["ukpn-local-authorities"]
    assert la.title.startswith("Local Authorities and County Councils")
    assert "<" not in la.description
    assert {"geo_shape", "lad24cd", "lad24nm"} <= set(la.fields)
    assert la.licence == "CC BY 4.0"
    assert la.records_count == 133
    assert la.updated == "2025-01-07T14:55:53.533000+00:00"
    assert la.company == "UK Power Networks"
    assert la.sector == "electricity"
    assert la.has_geometry
    assert la.formats == ["parquet", "shp", "geojson", "csv"]
    assert entries["ukpn-rota-load-disconnection"].formats == ["parquet", "csv"]


def test_cadent_classification_comes_from_licence_and_theme(fake_ods):
    entries = {e.dataset_id: e for e in connector("cadent").list_entries()}
    assert entries["la_pipe_infrastructure_south_cambridgeshire_shared"].access == "Shared"
    assert entries["la_pipe_infrastructure_kensington_and_chelsea_open"].access == "Open"


def test_ukpn_has_no_portal_classification(fake_ods):
    entries = connector("ukpn").list_entries()
    assert {e.access for e in entries} == {settings.NOT_CLASSIFIED}


def test_state_reads_current_count_and_stamp(fake_ods):
    state = connector("ukpn").state("ukpn-local-authorities")
    assert state.records_count == 133
    assert state.stamp == "2025-01-07T14:55:53.533000+00:00"


def test_parquet_is_preferred_and_address_has_no_query_string(fake_ods):
    plan = connector("ukpn").fetch_plan("ukpn-local-authorities")
    assert plan.format == "parquet"
    assert plan.method == "import"
    assert plan.source.endswith("catalog/datasets/ukpn-local-authorities/exports/parquet")
    assert "?" not in plan.source


def test_falls_back_through_the_configured_order(fake_ods):
    fake_ods["ukpn"].formats = ["csv", "json", "geojson", "xlsx"]
    assert connector("ukpn").fetch_plan("ukpn-local-authorities").format == "geojson"
    fake_ods["ukpn"].formats = ["csv", "json"]
    assert connector("ukpn").fetch_plan("ukpn-local-authorities").format == "csv"
    fake_ods["ukpn"].formats = ["xlsx"]
    with pytest.raises(FormatError, match="none of the supported formats"):
        connector("ukpn").fetch_plan("ukpn-local-authorities")


def test_changing_the_registry_order_changes_the_format(fake_ods):
    path = settings.user_portals_path()
    path.write_text(path.read_text().replace('["parquet", "shp", "geojson", "csv"]', '["csv"]'))
    assert connector("ukpn").fetch_plan("ukpn-local-authorities").format == "csv"


def test_unauthorised_names_the_portal_and_the_key(fake_ods):
    fake_ods["ukpn"].status = 401
    with pytest.raises(http.PortalError, match=r"'ukpn'.*infradb keys set ukpn"):
        connector("ukpn").list_entries()


def test_rate_limit_gives_the_reset_time(fake_ods):
    fake_ods["ukpn"].status = 429
    fake_ods["ukpn"].status_headers = {"X-RateLimit-Reset": "2026-12-04 00:00:00+00:00"}
    with pytest.raises(http.PortalError, match="2026-12-04 00:00:00"):
        connector("ukpn").list_entries()


def test_stored_key_is_sent_in_the_authorization_header(fake_ods):
    seen = {}
    original = fake_ods["ukpn"].handle

    def spy(path, query, headers):
        seen.update(headers)
        return original(path, query, headers)

    fake_ods["ukpn"].handle = spy
    dvc.set_key(settings.get_portal("ukpn"), "abc123")
    connector("ukpn").state("ukpn-local-authorities")
    assert seen["Authorization"] == "Apikey abc123"
    assert all("abc123" not in request for request in fake_ods["ukpn"].requests)


def test_licence_stated_only_in_dublin_core_rights_marks_the_dataset_shared(fake_ods):
    record = fake_ods["ukpn"].datasets["ukpn-local-authorities"]
    record["metas"]["default"]["license"] = None
    record["metas"]["dublin-core"] = {"rights": "SP Energy Networks Shared Data Licence"}
    entries = {e.dataset_id: e for e in connector("ukpn").list_entries()}
    shared = entries["ukpn-local-authorities"]
    assert shared.licence == "SP Energy Networks Shared Data Licence"
    assert shared.access == "Shared"
    assert entries["ukpn-smart-meter-installation-volumes"].access == "not classified by portal"
