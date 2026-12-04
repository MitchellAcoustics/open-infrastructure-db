"""Machine locations and the portal registry."""

from __future__ import annotations

import os
from importlib import resources
from pathlib import Path

import platformdirs
import yaml
from pydantic import BaseModel, Field, ValidationError

from infradb.errors import InfradbError

CONNECTOR_TYPES = ("opendatasoft", "arcgis_hub")
UNKNOWN_COMPANY = "unknown"
NOT_CLASSIFIED = "not classified by portal"
OPEN_ACCESS = ("Open", "public", NOT_CLASSIFIED)
# Recorded for data that an anonymous visitor cannot read, when the portal gives no label.
KEY_REQUIRED = "key required"


def is_restricted(access: str | None) -> bool:
    """Whether a portal's access label means the data is shared under an agreement."""
    return access not in OPEN_ACCESS


class SettingsError(InfradbError):
    """A problem with machine settings or the portal registry."""


class CompanyRule(BaseModel):
    name: str
    match: list[str]


class AccessRule(BaseModel):
    value: str
    licence_contains: str | None = None
    theme_contains: str | None = None


class Portal(BaseModel):
    name: str
    type: str
    url: str
    sector: str
    company: str | None = None
    formats: list[str] = Field(default_factory=list)
    companies: list[CompanyRule] = Field(default_factory=list)
    access_rules: list[AccessRule] = Field(default_factory=list)

    @property
    def host(self) -> str:
        return self.url.split("//", 1)[-1].split("/", 1)[0]


def home() -> Path:
    """Where the machine-wide catalogue and archive live."""
    override = os.environ.get("INFRADB_HOME")
    return Path(override) if override else Path(platformdirs.user_data_dir("infradb"))


def catalogue_path() -> Path:
    return home() / "catalogue.duckdb"


def cache_dir() -> Path:
    return home() / "cache"


def user_portals_path() -> Path:
    return Path(platformdirs.user_config_dir("infradb")) / "portals.yaml"


def _read_registry(text: str, origin: str) -> dict[str, dict]:
    data = yaml.safe_load(text) or {}
    portals = data.get("portals") or {}
    if not isinstance(portals, dict):
        raise SettingsError(f"{origin}: 'portals' must be a mapping of portal name to settings")
    return portals


def load_portals() -> dict[str, Portal]:
    """Packaged portals, extended or overridden by the user's own registry."""
    packaged = resources.files("infradb").joinpath("portals.yaml").read_text(encoding="utf-8")
    raw = _read_registry(packaged, "packaged portals.yaml")
    user_file = user_portals_path()
    if user_file.exists():
        raw.update(_read_registry(user_file.read_text(encoding="utf-8"), str(user_file)))
    portals: dict[str, Portal] = {}
    for name, entry in raw.items():
        kind = (entry or {}).get("type")
        if kind not in CONNECTOR_TYPES:
            raise SettingsError(
                f"Portal '{name}' has unknown connector type '{kind}'. "
                f"Supported types: {', '.join(CONNECTOR_TYPES)}."
            )
        try:
            portals[name] = Portal(name=name, **entry)
        except ValidationError as exc:
            raise SettingsError(f"Portal '{name}' is not configured correctly: {exc}") from exc
    return portals


def get_portal(name: str) -> Portal:
    portals = load_portals()
    if name not in portals:
        raise SettingsError(
            f"Unknown portal '{name}'. Known portals: {', '.join(sorted(portals))}."
        )
    return portals[name]


def load_defaults() -> dict[str, list[str]]:
    """Each company's default datasets: the packaged list, extended by the user's own."""
    text = resources.files("infradb").joinpath("defaults.yaml").read_text(encoding="utf-8")
    defaults = dict((yaml.safe_load(text) or {}).get("defaults") or {})
    user_file = user_portals_path().with_name("defaults.yaml")
    if user_file.exists():
        own = yaml.safe_load(user_file.read_text(encoding="utf-8")) or {}
        defaults.update(own.get("defaults") or {})
    return defaults
