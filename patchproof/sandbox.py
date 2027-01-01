"""Runs untrusted code in a throwaway container: no network, no secrets, no host files, hard limits.

Files go in as a tar over stdin and results come back over stdout, so nothing of the host is mounted.
"""

import io
import json
import secrets
import subprocess
import tarfile
import threading
import uuid
from pathlib import Path

IMAGE = "patchproof-sandbox:latest"
RUNNER = Path(__file__).with_name("runner.py")
MAX_OUTPUT = 32 * 1024 * 1024
HARDENING = [
    "--network", "none", "--read-only", "--tmpfs", "/tmp:size=512m,exec", "--cap-drop", "ALL",  # noqa: S108
    "--security-opt", "no-new-privileges", "--memory", "1g", "--memory-swap", "1g", "--cpus", "2",
    "--pids-limit", "256",
]  # fmt: skip
# shortcut: fixed at three 1 GB containers for an 8 GB Docker VM, make it a setting when a bigger host runs this
_slots = threading.Semaphore(3)

Tree = dict[str, str]


class SandboxError(RuntimeError):
    """The container itself failed or ran out of time. It says nothing good about the code inside."""


def available() -> bool:
    try:
        probe = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return probe.returncode == 0


def _archive(trees: dict[str, Tree], jobs: list[dict], nonce: str) -> bytes:
    buffer = io.BytesIO()
    files = {f"{tree}/{path}": text for tree, tree_files in trees.items() for path, text in tree_files.items()}
    files["runner.py"] = RUNNER.read_text("utf-8")
    files["jobs.json"] = json.dumps({"nonce": nonce, "jobs": jobs})
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for name, text in files.items():
            content = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(content)
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


def run(trees: dict[str, Tree], jobs: list[dict], timeout: int = 300) -> list[dict]:
    """Run jobs in order in one container. Each job names the tree it works on in `root`."""
    nonce = secrets.token_hex(16)
    name = f"patchproof-{uuid.uuid4().hex[:12]}"
    script = "mkdir /tmp/work && tar -x -C /tmp/work && cd /tmp/work && exec python -B runner.py"
    command = ["docker", "run", "--rm", "-i", "--name", name, *HARDENING, IMAGE, "sh", "-c", script]
    with _slots:
        try:
            done = subprocess.run(command, input=_archive(trees, jobs, nonce), capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "kill", name], capture_output=True, timeout=30)
            raise SandboxError(f"The sandbox ran out of time after {timeout} s") from None
        except OSError as error:
            raise SandboxError(f"Docker could not be started: {error}") from None
    # Code under test could print a fake result, but it never sees the nonce.
    marker = f"@@{nonce}:".encode()
    _, found, payload = done.stdout[-MAX_OUTPUT:].rpartition(marker)
    if not found:
        tail = (done.stderr or done.stdout)[-600:].decode("utf-8", "replace")
        raise SandboxError(f"The sandbox gave no result (exit {done.returncode}): {tail}")
    return json.loads(payload)
