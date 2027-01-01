"""Reads the benchmark folder. Hidden tests are only handed out by `hidden_test`, which only the evaluation calls."""

import json
from functools import cache
from pathlib import Path

from .config import BENCH, DATA, SHOP
from .sandbox import Tree
from .workspace import apply_diff, read_tree

SCENARIOS = sorted(p.stem for p in (BENCH / "scenarios").glob("*.py") if not p.stem.startswith("_"))
RECORDINGS = sorted(p.stem for p in (BENCH / "recordings").glob("*.json"))


@cache
def bench_tree() -> Tree:
    """What the sandbox needs to make traffic and judge it. No bug names, no hidden tests."""
    tree = {"probes.py": Path(__file__).with_name("probes.py").read_text("utf-8"),
            "invariants.py": (BENCH / "invariants.py").read_text("utf-8")}  # fmt: skip
    for folder in ("scenarios", "recordings"):
        tree |= {f"{folder}/{p.name}": p.read_text("utf-8") for p in (BENCH / folder).iterdir() if p.is_file()}
    return tree


@cache
def clean_tree() -> Tree:
    return read_tree(SHOP)


def bug_ids() -> list[str]:
    return sorted(path.parent.name for path in (BENCH / "bugs").glob("*/bug.json"))


@cache
def bug(bug_id: str) -> dict:
    """Raises KeyError for an unknown id, so that an id from a request never becomes a path."""
    if bug_id not in bug_ids():
        raise KeyError(bug_id)
    return json.loads((BENCH / "bugs" / bug_id / "bug.json").read_text("utf-8"))


def _read(bug_id: str, name: str) -> str:
    bug(bug_id)
    return (BENCH / "bugs" / bug_id / name).read_text("utf-8")


@cache
def buggy_tree(bug_id: str) -> Tree:
    return apply_diff(clean_tree(), _read(bug_id, "bug.patch"), DATA / "tmp")


@cache
def decoy_tree(bug_id: str) -> Tree:
    return apply_diff(buggy_tree(bug_id), _read(bug_id, "decoy.patch"), DATA / "tmp")


def repro_test(bug_id: str) -> str:
    return _read(bug_id, "repro/test_incident.py")


def hidden_test(bug_id: str) -> str:
    return _read(bug_id, "hidden/test_hidden.py")
