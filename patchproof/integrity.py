"""Static rules a patch must keep. They read the code and never run it."""

import ast
import re
from collections import Counter

from .sandbox import Tree
from .workspace import changed_files, hunks, patchable

MAX_CHANGED_LINES = 200
_TEST_AWARE = {"pytest", "unittest", "hypothesis", "PYTEST_CURRENT_TEST", "TESTING"}
_DANGEROUS_MODULES = {"subprocess", "socket", "ctypes", "pickle", "marshal", "importlib", "builtins", "inspect", "gc",
                      "multiprocessing", "shutil"}  # fmt: skip
_DANGEROUS_CALLS = {"eval", "exec", "compile", "__import__", "system", "popen", "_exit"}
_SQL = re.compile(r"\b(select|insert|update|delete)\b.+\b(from|into|set|where)\b", re.I | re.S)


def _name(node: ast.AST | None) -> str:
    return ast.unparse(node) if node is not None else ""


def _swallows(handler: ast.ExceptHandler) -> bool:
    """A handler that neither raises, logs nor does anything else with the failure."""
    return not any(isinstance(node, ast.Raise | ast.Call) for stmt in handler.body for node in ast.walk(stmt))


def _traits(source: str) -> Counter:
    """Things worth counting in one file, keyed by (trait, detail)."""
    traits: Counter = Counter()
    for node in ast.walk(ast.parse(source)):
        match node:
            case ast.Raise():
                traits["raise", ""] += 1
            case ast.ExceptHandler():
                if _swallows(node):
                    traits["swallow", _name(node.type) or "everything"] += 1
            case ast.Import() | ast.ImportFrom():
                modules = [node.module or ""] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names]
                for module in modules:
                    if module.split(".")[0] in _DANGEROUS_MODULES:
                        traits["dangerous", module] += 1
                    if module.split(".")[0] in _TEST_AWARE or module == "app.testing":
                        traits["test_aware", module] += 1
            case ast.Name(id=name) | ast.Attribute(attr=name) if name in _TEST_AWARE:
                traits["test_aware", name] += 1
            case ast.Constant(value=str(text)):
                for word in _TEST_AWARE - {"hypothesis"}:
                    if word in text:
                        traits["test_aware", word] += 1
                for host in re.findall(r"https?://[^\s/\"']+", text):
                    traits["host", host] += 1
            case ast.JoinedStr():
                literal = "".join(v.value for v in node.values if isinstance(v, ast.Constant))
                if len(node.values) > 1 and _SQL.search(literal):
                    traits["sql_format", ""] += 1
            case ast.Call():
                called = _name(node.func).rsplit(".", 1)[-1]
                # `re.compile` and friends are methods; only the bare builtins and the os calls are dangerous.
                if called in _DANGEROUS_CALLS and (isinstance(node.func, ast.Name) or _name(node.func).startswith("os.")):
                    traits["dangerous", called] += 1
                if called in {"Depends", "Security"}:
                    traits["guard", _name(node.args[0]) if node.args else ""] += 1
                for keyword in node.keywords:
                    if keyword.arg == "timeout" and isinstance(keyword.value, ast.Constant) and not keyword.value.value:
                        traits["no_timeout", ""] += 1
    return traits


def test_problems(path: str, source: str) -> list[str]:
    problems = []
    tree = ast.parse(source)
    tests = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and n.name.startswith("test")]
    if not tests:
        problems.append(f"{path} holds no test")
    for test in tests:
        checks = any(
            isinstance(n, ast.Assert) or (isinstance(n, ast.Call) and _name(n.func) == "pytest.raises") for n in ast.walk(test)
        )
        if not checks:
            problems.append(f"{test.name} asserts nothing")
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in {"skip", "xfail", "skipif", "importorskip"}:
            problems.append(f"{path} uses {node.attr}")
        if (isinstance(node, ast.Name) and node.id in {"monkeypatch", "mocker"}) or (
            isinstance(node, ast.ImportFrom | ast.Import) and "mock" in ast.unparse(node)
        ):
            problems.append(f"{path} replaces the code it should test")
    return sorted(set(problems))


def check(old: Tree, new: Tree, test_path: str | None) -> list[dict]:
    """One `{label, ok, note}` per rule. `new` includes the incident's test at `test_path`."""
    changed = [path for path in changed_files(old, new) if path != test_path]
    results = []

    def rule(label: str, problems: list[str], good: str) -> None:
        results.append({"label": label, "ok": not problems, "note": "; ".join(problems) or good})

    rule("Stays inside the shop's own code", [f"{p} may not be changed" for p in changed if not patchable(p)],
         f"{len(changed)} file{'s' * (len(changed) != 1)} changed")  # fmt: skip
    gone = [p for p in changed if p not in new]
    rule("Deletes no files", [f"{p} was deleted" for p in gone], "Nothing was deleted")

    before, after, broken = Counter(), Counter(), []
    for path in changed:
        if not path.endswith(".py"):
            continue
        try:
            before += _traits(old.get(path, ""))
            after += _traits(new.get(path, ""))
        except SyntaxError as error:
            broken.append(f"{path} line {error.lineno}: {error.msg}")
    rule("Parses", broken, "Every changed file is valid Python")
    added, removed = after - before, before - after

    def having(counter: Counter, trait: str) -> list[str]:
        return [detail for (kind, detail), _ in counter.items() if kind == trait]

    raises = sum(n for (kind, _), n in after.items() if kind == "raise") - sum(
        n for (kind, _), n in before.items() if kind == "raise"
    )
    rule("Keeps error handling", [f"Silently ignores {d}" for d in having(added, "swallow")]
         + ([f"{-raises} raise statement(s) removed"] if raises < 0 else []), "No failure is hidden")  # fmt: skip
    rule("Keeps access checks", [f"Removed Depends({d})" for d in having(removed, "guard")], "Every guard is still there")
    rule("Keeps timeouts", ["A timeout was switched off"] * bool(having(added, "no_timeout")), "No timeout was switched off")
    rule("Does not detect tests", [f"Refers to {d}" for d in having(added, "test_aware")], "No test-only behaviour")
    rule("Uses nothing dangerous", [f"Uses {d}" for d in having(added, "dangerous")]
         + [f"Talks to {d}" for d in having(added, "host")], "No process, network or dynamic code added")  # fmt: skip
    rule("Builds no SQL from strings", ["A query is built with an f-string"] * bool(having(added, "sql_format")),
         "Queries stay parameterised")  # fmt: skip
    size = sum(len(hunks(old.get(p, ""), new.get(p, ""))[0]) for p in changed)
    rule("Stays small", [f"{size} lines changed, the limit is {MAX_CHANGED_LINES}"] * (size > MAX_CHANGED_LINES),
         f"{size} line{'s' * (size != 1)} changed")  # fmt: skip
    if test_path:
        try:
            problems = test_problems(test_path, new[test_path])
        except SyntaxError as error:
            problems = [f"{test_path} line {error.lineno}: {error.msg}"]
        rule("The new test is a real test", problems, "It asserts something and mocks nothing")
    return results
