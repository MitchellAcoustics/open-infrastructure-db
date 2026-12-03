import pytest

from infradb import dvc, settings

LOAD_ALL_PORTALS = settings.load_portals


@pytest.fixture(autouse=True)
def isolated_machine(request, tmp_path_factory, monkeypatch):
    """Every test gets its own catalogue, archive and DVC user config."""
    machine = tmp_path_factory.mktemp("machine")
    monkeypatch.setenv("INFRADB_HOME", str(machine / "infradb"))
    if not request.node.get_closest_marker("live"):
        # Live tests keep the real DVC user config, which holds the portal keys.
        monkeypatch.setenv("XDG_CONFIG_HOME", str(machine / "config"))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Test")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "test@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Test")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "test@example.com")
    dvc.get_key.cache_clear()

    # Once a test registers fake portals, the real ones are hidden so nothing reaches the network.
    def load_fakes_only():
        portals = LOAD_ALL_PORTALS()
        fakes = {name: p for name, p in portals.items() if "//127.0.0.1" in p.url}
        return fakes or portals

    monkeypatch.setattr(settings, "load_portals", load_fakes_only)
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
    from tests.fakeportal import FakeOpendatasoft

    servers = {name: FakeOpendatasoft(ods_records[name]) for name in ("ukpn", "cadent")}
    packaged = LOAD_ALL_PORTALS()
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
    from infradb.connectors import arcgis_hub
    from tests.fakeportal import FakeArcgisHub

    server = FakeArcgisHub()
    monkeypatch.setattr(arcgis_hub, "CONTENT_URL", f"{server.url}/content")
    portal = LOAD_ALL_PORTALS()["stream"].model_copy(update={"url": server.url})
    entry = portal.model_dump(exclude={"name"}, exclude_none=True)
    path = settings.user_portals_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text() if path.exists() else "portals:\n"
    path.write_text(existing + f"  stream: {json_dumps(entry)}\n")
    yield server
    server.close()


@pytest.fixture
def make_project(tmp_path, monkeypatch):
    """Create projects with `infradb init`, without resolving dependencies over the network."""
    from infradb import __version__, project

    def stub_lock(root):
        lock = f'version = 1\n\n[[package]]\nname = "infradb"\nversion = "{__version__}"\n'
        (root / "uv.lock").write_text(lock)

    monkeypatch.setattr(project, "lock_dependencies", stub_lock)

    def make(name="project"):
        root = tmp_path / name
        project.init(root)
        return root

    return make
