"""The live shop of compose.yaml: running services, fed by the same traffic. Optional: without it the sandbox stands in."""

import json
import shutil
import subprocess
import threading

from . import benchfiles
from .config import DATA, ROOT
from .sandbox import SandboxError, Tree
from .workspace import write_tree

RELEASE = DATA / "live" / "shop"  # the code the services run, mounted into them
SERVICES = ("catalog", "orders", "inventory", "payments", "provider")
lock = threading.Lock()  # there is one live shop, so one incident at a time may use it


class LiveError(SandboxError):
    """The live shop could not be used."""


def _compose(*args: str, timeout: int = 180) -> str:
    try:
        done = subprocess.run(["docker", "compose", *args], cwd=ROOT, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise LiveError(f"docker compose {args[0]}: {type(error).__name__}") from None
    if done.returncode:
        raise LiveError(f"docker compose {args[0]} failed: {done.stderr.decode('utf-8', 'replace')[-600:]}")
    return done.stdout.decode("utf-8", "replace")


def available() -> bool:
    try:
        return set(SERVICES) <= set(_compose("ps", "--services", "--status", "running", timeout=15).split())
    except LiveError:
        return False


def _release(tree: Tree) -> None:
    """Replace what is in the folder but not the folder, which the running containers have mounted."""
    RELEASE.mkdir(parents=True, exist_ok=True)
    for old in RELEASE.iterdir():
        shutil.rmtree(old) if old.is_dir() else old.unlink()
    write_tree(RELEASE, tree)


def up() -> None:
    _release(benchfiles.clean_tree())
    _compose("up", "--detach", "--build", "--wait", timeout=900)


def down() -> None:
    _compose("--profile", "tools", "down", "--volumes")


def deploy(tree: Tree) -> None:
    """Put this code into the running services."""
    _release(tree)
    _compose("restart", "--timeout", "3", *SERVICES)
    _compose("up", "--detach", "--wait")


def observe(scenario: str) -> dict:
    """What one kind of traffic leaves behind in the live shop, from its seeded state."""
    return json.loads(_compose("run", "--rm", "-T", "traffic", scenario).splitlines()[-1])
