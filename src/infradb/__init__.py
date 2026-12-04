"""Dataset manager for open data published by UK infrastructure companies."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("infradb")
except PackageNotFoundError:  # running from a source tree that is not installed
    __version__ = "0.0.0"

from infradb.query import connect  # noqa: E402  (needs __version__, which project.py imports)

__all__ = ["__version__", "connect"]
