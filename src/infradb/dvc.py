"""The only module that runs DVC. Everything goes through its command line."""

from __future__ import annotations

import os
import subprocess
import sys
from functools import cache
from pathlib import Path

import platformdirs

from infradb.errors import InfradbError
from infradb.settings import Portal

REMOTE_PREFIX = "infradb-"
KEY_PREFIX = "Apikey "


class DvcError(InfradbError):
    """A DVC command failed. Carries its output."""


def run(
    *args: str, cwd: Path | None = None, check: bool = True, secret: str | None = None
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["DVC_NO_ANALYTICS"] = "true"
    # Pipeline stages call `infradb`, so the running interpreter's scripts must be found.
    env["PATH"] = os.pathsep.join([str(Path(sys.executable).parent), env.get("PATH", "")])
    result = subprocess.run(
        [sys.executable, "-m", "dvc", *args], cwd=cwd, env=env, capture_output=True, text=True
    )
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
    name = remote_name(portal.name)
    current = run("config", "--global", f"remote.{name}.url", check=False).stdout.strip()
    if current != portal.url:
        run("remote", "add", "--global", "--force", name, portal.url)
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
