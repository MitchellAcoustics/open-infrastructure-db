"""The only module that runs DVC. Everything goes through its command line."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Callable
from functools import cache
from pathlib import Path

import platformdirs
import yaml

from infradb import settings
from infradb.errors import InfradbError
from infradb.settings import Portal

REMOTE_PREFIX = "infradb-"
SHARED_REMOTE = "shared"
KEY_PREFIX = "Apikey "


class DvcError(InfradbError):
    """A DVC command failed. Carries its output."""


def run(
    *args: str,
    cwd: Path | None = None,
    check: bool = True,
    secret: str | None = None,
    on_line: Callable[[str], None] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a DVC command. With `on_line`, each line of its output is passed on as it appears."""
    env = dict(os.environ)
    env["DVC_NO_ANALYTICS"] = "true"
    # Pipeline stages call `infradb`, so the running interpreter's scripts must be found.
    env["PATH"] = os.pathsep.join([str(Path(sys.executable).parent), env.get("PATH", "")])
    command = [sys.executable, "-m", "dvc", *args]
    if on_line is None:
        result = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True)
    else:
        lines = []
        with subprocess.Popen(
            command, cwd=cwd, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        ) as process:
            assert process.stdout is not None
            for line in process.stdout:
                lines.append(line)
                on_line(line.rstrip())
        result = subprocess.CompletedProcess(command, process.returncode, "".join(lines), "")
    if check and result.returncode != 0:
        shown = " ".join(args)
        output = (result.stdout + result.stderr).strip()
        if secret:
            shown, output = shown.replace(secret, "***"), output.replace(secret, "***")
        raise DvcError(f"dvc {shown} failed:\n{output}")
    return result


def user_config_path() -> Path:
    return Path(platformdirs.user_config_dir("dvc", "iterative")) / "config"


def remote_name(portal_name: str) -> str:
    return f"{REMOTE_PREFIX}{portal_name}"


def ensure_portal_remote(portal: Portal) -> str:
    """Make sure this machine's DVC config has a remote for the portal. Returns its name."""
    return _ensure_remote(portal.name, portal.url)


@cache
def _ensure_remote(portal_name: str, url: str) -> str:
    name = remote_name(portal_name)
    current = run("config", "--global", f"remote.{name}.url", check=False).stdout.strip()
    if current != url:
        run("remote", "add", "--global", "--force", name, url)
    return name


def set_key(portal: Portal, key: str) -> None:
    """Store a portal key in DVC's user-level config, readable only by the owner."""
    name = ensure_portal_remote(portal)
    run("remote", "modify", "--global", name, "auth", "custom")
    run("remote", "modify", "--global", name, "custom_auth_header", "Authorization")
    run("remote", "modify", "--global", name, "password", KEY_PREFIX + key, secret=key)
    if os.name == "posix":
        user_config_path().chmod(0o600)
    get_key.cache_clear()


@cache
def get_key(portal_name: str) -> str | None:
    """The stored key for a portal, or None when requests should be anonymous."""
    result = run("config", "--global", f"remote.{remote_name(portal_name)}.password", check=False)
    value = result.stdout.strip()
    if result.returncode != 0 or not value.startswith(KEY_PREFIX):
        return None
    return value[len(KEY_PREFIX) :]


def init(root: Path, subdir: bool = False) -> None:
    """Make `root` a DVC project that keeps its data in this machine's shared cache."""
    if not (root / ".dvc").exists():
        run("init", "--quiet", *(["--subdir"] if subdir else []), cwd=root)
    use_machine_cache(root)


def use_machine_cache(root: Path) -> None:
    settings.cache_dir().mkdir(parents=True, exist_ok=True)
    run("config", "--local", "cache.dir", str(settings.cache_dir()), cwd=root)
    run("config", "--local", "cache.type", "reflink,hardlink,copy", cwd=root)


def pointer_path(raw: Path) -> Path:
    return raw.with_name(raw.name + ".dvc")


def read_pointer(raw: Path) -> dict:
    return yaml.safe_load(pointer_path(raw).read_text(encoding="utf-8"))


def checksum(raw: Path) -> str:
    """The checksum a pointer file pins."""
    return read_pointer(raw)["outs"][0]["md5"]


def meta(raw: Path) -> dict:
    """The provenance block of a pointer file. Empty when the pointer has none."""
    return read_pointer(raw).get("meta") or {}


def write_meta(raw: Path, meta: dict) -> None:
    """Record provenance in the pointer file's `meta` block, which DVC preserves."""
    pointer = read_pointer(raw)
    pointer["meta"] = meta
    pointer_path(raw).write_text(yaml.safe_dump(pointer, sort_keys=False), encoding="utf-8")


def cache_object(md5: str) -> Path:
    return settings.cache_dir() / "files" / "md5" / md5[:2] / md5[2:]


def import_url(root: Path, portal: Portal, source: str, raw: Path) -> None:
    """Have DVC download `source` from the portal, replacing any earlier version."""
    remote = ensure_portal_remote(portal)
    raw.parent.mkdir(parents=True, exist_ok=True)
    run(
        "import-url", "--force", f"remote://{remote}/{source}", str(raw.relative_to(root)),
        cwd=root, secret=get_key(portal.name),
    )  # fmt: skip


def add(root: Path, raw: Path) -> None:
    run("add", str(raw.relative_to(root)), cwd=root)


def checkout(root: Path, *raws: Path) -> None:
    """Put the pinned version of each original back in the working tree."""
    if raws:
        run("checkout", "--force", *_pointers(root, raws), cwd=root)


def remove(root: Path, raw: Path) -> None:
    """Stop tracking an original and delete its working copy."""
    run("remove", "--outs", str(pointer_path(raw).relative_to(root)), cwd=root)


_RUNNING_STAGE = re.compile(r"Running stage '([^']+)'")


def repro(
    root: Path,
    *stages: str,
    force: bool = False,
    single: bool = False,
    on_stage: Callable[[str], None] | None = None,
) -> None:
    """Run pipeline stages whose inputs changed, or regardless when forced.

    `on_stage` is told the name of each stage as it starts.
    """
    flags = (["--force"] if force else []) + (["--single-item"] if single else [])

    def watch(line: str) -> None:
        started = _RUNNING_STAGE.search(line)
        if started and on_stage:
            on_stage(started.group(1))

    run("repro", *flags, *stages, cwd=root, on_line=watch if on_stage else None)


def _pointers(root: Path, raws: tuple[Path, ...]) -> list[str]:
    return [str(pointer_path(raw).relative_to(root)) for raw in raws]


def default_remote(root: Path) -> str | None:
    """The project's shared location for originals, if one is set."""
    return run("config", "core.remote", cwd=root, check=False).stdout.strip() or None


def set_default_remote(root: Path, location: str) -> None:
    run("remote", "add", "--default", "--force", SHARED_REMOTE, location, cwd=root)


def fetch(root: Path, *raws: Path) -> str | None:
    """Copy what the shared location holds of these originals into the machine's archive.

    Returns DVC's output when it could not fetch everything, for the caller to report.
    """
    if not raws:
        return None
    result = run("fetch", *_pointers(root, raws), cwd=root, check=False)
    return (result.stdout + result.stderr).strip() if result.returncode else None


def push(root: Path, *raws: Path) -> None:
    if raws:
        run("push", *_pointers(root, raws), cwd=root)
