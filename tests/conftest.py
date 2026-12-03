import pytest

from infradb import dvc


@pytest.fixture(autouse=True)
def isolated_machine(tmp_path_factory, monkeypatch):
    """Every test gets its own catalogue, archive and DVC user config."""
    machine = tmp_path_factory.mktemp("machine")
    monkeypatch.setenv("INFRADB_HOME", str(machine / "infradb"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(machine / "config"))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Test")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "test@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Test")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "test@example.com")
    dvc.get_key.cache_clear()
    yield machine
    dvc.get_key.cache_clear()


@pytest.fixture
def ods_records():
    import json
    from pathlib import Path

    return json.loads((Path(__file__).parent / "fixtures/ods/datasets.json").read_text())


@pytest.fixture
def fake_ods(ods_records):
    """A fake UKPN portal and a fake Cadent portal, registered as 'ukpn' and 'cadent'."""
    from infradb import settings
    from tests.fakeportal import FakeOpendatasoft

    servers = {name: FakeOpendatasoft(ods_records[name]) for name in ("ukpn", "cadent")}
    packaged = settings.load_portals()
    lines = ["portals:"]
    for name, server in servers.items():
        portal = packaged[name].model_copy(update={"url": server.url})
        entry = portal.model_dump(exclude={"name"}, exclude_none=True)
        lines.append(f"  {name}: {json_dumps(entry)}")
    path = settings.user_portals_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")
    yield servers
    for server in servers.values():
        server.close()


def json_dumps(value) -> str:
    import json

    return json.dumps(value)


@pytest.fixture
def fake_hub(monkeypatch):
    """A fake Stream hub registered as portal 'stream'."""
    from infradb import settings
    from infradb.connectors import arcgis_hub
    from tests.fakeportal import FakeArcgisHub

    server = FakeArcgisHub()
    monkeypatch.setattr(arcgis_hub, "CONTENT_URL", f"{server.url}/content")
    portal = settings.load_portals()["stream"].model_copy(update={"url": server.url})
    entry = portal.model_dump(exclude={"name"}, exclude_none=True)
    path = settings.user_portals_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text() if path.exists() else "portals:\n"
    path.write_text(existing + f"  stream: {json_dumps(entry)}\n")
    yield server
    server.close()
