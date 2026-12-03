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
