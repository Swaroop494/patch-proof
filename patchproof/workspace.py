"""The copy of the target repository that one incident works in: a real git repo under data/workspaces."""

import difflib
import os
import re
import shutil
import subprocess
from pathlib import Path, PurePosixPath

from .sandbox import Tree

TEXT = {".py", ".sql", ".toml", ".txt", ".md", ".ini", ".cfg"}
SKIP = {"__pycache__", ".git", ".venv", ".pytest_cache", ".hypothesis"}
# A third party, the test harness: neither is the shop's to fix.
OFF_LIMITS = ("app/provider/", "app/testing.py")
IDENTITY = ["-c", "user.name=PatchProof", "-c", "user.email=agent@patchproof.invalid"]


class PatchError(ValueError):
    """The proposed edit cannot be applied. The message is written for the model."""


def read_tree(folder: Path) -> Tree:
    files = {}
    for path in sorted(folder.rglob("*")):
        relative = path.relative_to(folder)
        if path.is_file() and path.suffix in TEXT and not SKIP & set(relative.parts):
            files[relative.as_posix()] = path.read_text("utf-8")
    return files


def patchable(path: str) -> bool:
    pure = PurePosixPath(path)
    return (
        path.startswith("app/")
        and not path.startswith(OFF_LIMITS)
        and pure.suffix in {".py", ".sql"}
        and ".." not in pure.parts
        and "\\" not in path
    )


def git(folder: Path, *args: str, stdin: str | None = None, env: dict | None = None) -> str:
    done = subprocess.run(
        ["git", "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false", *IDENTITY, *args],
        cwd=folder, input=stdin.encode() if stdin is not None else None, capture_output=True, timeout=120,
        env={**os.environ, "GIT_CONFIG_NOSYSTEM": "1", **(env or {})},
    )  # fmt: skip
    if done.returncode:
        raise RuntimeError(f"git {args[0]} failed: {done.stderr.decode('utf-8', 'replace')[:500]}")
    return done.stdout.decode("utf-8", "replace")


def write_tree(folder: Path, tree: Tree) -> None:
    for path, text in tree.items():
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, "utf-8", newline="\n")


def apply_diff(tree: Tree, diff: str, scratch: Path) -> Tree:
    """`tree` with a unified diff applied by git."""
    folder = scratch / os.urandom(6).hex()
    folder.mkdir(parents=True)
    try:
        write_tree(folder, tree)
        # Without the ceiling, git would find the repository around the scratch folder and skip every path.
        git(folder, "apply", "--whitespace=nowarn", "-", stdin=diff, env={"GIT_CEILING_DIRECTORIES": str(scratch.resolve())})
        return read_tree(folder)
    finally:
        shutil.rmtree(folder)


def _force(function, path, _error) -> None:
    os.chmod(path, 0o700)  # git marks its objects read-only, which Windows refuses to delete
    function(path)


class Workspace:
    def __init__(self, folder: Path) -> None:
        self.folder = folder

    @classmethod
    def create(cls, folder: Path, tree: Tree, history: list[dict]) -> "Workspace":
        """One commit with the code, then the recent history as messages that list the files they touched.

        The history holds no diffs: the diff of the bad commit, read backwards, would be the answer.
        """
        if folder.exists():
            shutil.rmtree(folder, onexc=_force)
        folder.mkdir(parents=True)
        write_tree(folder, tree)
        git(folder, "init", "-q", "-b", "main")
        git(folder, "add", "-A")
        git(folder, "commit", "-q", "-m", "Import shop")
        for commit in history:
            body = "\n".join(f"Touches: {path}" for path in commit["files"])
            git(folder, "commit", "-q", "--allow-empty", "-m", commit["message"], "-m", body)
        return cls(folder)

    def tree(self) -> Tree:
        return read_tree(self.folder)

    def log(self) -> str:
        return git(self.folder, "log", "--format=%h %s%n%b", "-n", "15").strip()

    def commit_branch(self, branch: str, files: Tree, message: str) -> str:
        git(self.folder, "checkout", "-q", "-B", branch, "main")
        write_tree(self.folder, files)
        git(self.folder, "add", "--", *files)
        git(self.folder, "commit", "-q", "-m", message)
        commit = git(self.folder, "rev-parse", "HEAD").strip()
        git(self.folder, "checkout", "-q", "main")
        return commit

    def merge(self, branch: str, by: str) -> None:
        git(self.folder, "merge", "-q", "--no-ff", branch, "-m", f"Merge {branch}, approved by {by}")


_EDIT = re.compile(
    r"^FILE:[ \t]*`?([^\n`]+?)`?[ \t]*\n(?:```\w*\n)?<<<<<<< SEARCH\n(.*?)\n?=======\n(.*?)\n?>>>>>>> REPLACE",
    re.S | re.M,
)


def parse_edits(reply: str) -> list[tuple[str, str, str]]:
    edits = _EDIT.findall(reply.replace("\r\n", "\n"))
    if not edits:
        raise PatchError("No edit block found. Use FILE:, <<<<<<< SEARCH, =======, >>>>>>> REPLACE as shown.")
    return edits


def apply_edits(tree: Tree, edits: list[tuple[str, str, str]]) -> Tree:
    """`tree` with the edits applied. Every search text must match exactly one place."""
    patched = dict(tree)
    for path, old, new in edits:
        path = path.strip().removeprefix("shop/")
        if not patchable(path):
            raise PatchError(f"{path} may not be changed. Only .py and .sql files of the shop under app/ may.")
        if not old.strip():
            if path in patched:
                raise PatchError(f"The SEARCH text for {path} is empty, but the file exists.")
            patched[path] = new + "\n"
            continue
        if path not in patched:
            raise PatchError(f"{path} does not exist.")
        count = patched[path].count(old)
        if count != 1:
            raise PatchError(f"The SEARCH text for {path} matches {count} places, it must match exactly one:\n{old[:300]}")
        patched[path] = patched[path].replace(old, new)
    if patched == tree:
        raise PatchError("The edits change nothing.")
    return patched


def changed_files(old: Tree, new: Tree) -> list[str]:
    return sorted(path for path in old.keys() | new.keys() if old.get(path) != new.get(path))


def diff(old: Tree, new: Tree) -> str:
    parts = []
    for path in changed_files(old, new):
        before, after = old.get(path, ""), new.get(path, "")
        parts.append(f"diff --git a/{path} b/{path}\n")
        if path not in old or path not in new:
            parts.append(f"{'new' if path in new else 'deleted'} file mode 100644\n")
        parts += difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            f"a/{path}" if path in old else "/dev/null",
            f"b/{path}" if path in new else "/dev/null",
        )
    return "".join(part if part.endswith("\n") else part + "\n" for part in parts)


def hunks(old: str, new: str) -> tuple[set[int], list[tuple[int, str]]]:
    """Changed line numbers in `new`, and for each hunk its line and `new` with only that hunk undone."""
    a, b = old.splitlines(keepends=True), new.splitlines(keepends=True)
    lines, reverts = set(), []
    for tag, a1, a2, b1, b2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        lines |= set(range(b1 + 1, b2 + 1))
        if any(line.strip() and not line.strip().startswith("#") for line in a[a1:a2] + b[b1:b2]):
            reverts.append((b1 + 1, "".join(b[:b1] + a[a1:a2] + b[b2:])))
    return lines, reverts
