"""Everything the agent can do besides answering. All of it reads; nothing can merge, deploy, run or write."""

import json
from collections.abc import Callable

from .sandbox import Tree
from .workspace import Workspace

MAX_CHARS = 14_000


class Tools:
    """A fixed list. A name outside `SPEC` is refused, whatever the model or its input says."""

    SPEC = {
        "list_files": "{} : paths of all source files",
        "read_file": '{"path": str, "start": int?, "end": int?} : numbered lines of a file',
        "search_code": '{"text": str} : lines containing this exact text, ignoring case',
        "git_log": "{} : recent commits and the files they touched",
        "search_logs": '{"text": str} : log records containing this text',
        "get_trace": '{"trace_id": str} : all spans and logs of one request',
    }

    def __init__(self, tree: Tree, workspace: Workspace, evidence: dict) -> None:
        self._tree, self._workspace, self._evidence = tree, workspace, evidence
        self.files_read: list[str] = []

    def call(self, name: str, args: dict) -> str:
        if name not in self.SPEC:
            return f"Refused: there is no tool called {name!r}. Available: {', '.join(self.SPEC)}"
        method: Callable[..., str] = getattr(self, f"_{name}")
        try:
            return method(**args)[:MAX_CHARS]
        except (TypeError, ValueError, AttributeError) as error:
            return f"Bad arguments for {name}: {error}"

    def _list_files(self) -> str:
        return "\n".join(f"{path} ({text.count(chr(10))} lines)" for path, text in self._tree.items() if path.startswith("app/"))

    def _read_file(self, path: str, start: int = 1, end: int = 400) -> str:
        path = path.removeprefix("shop/")
        if path not in self._tree:
            return f"{path} does not exist"
        if path not in self.files_read:
            self.files_read.append(path)
        lines = self._tree[path].splitlines()
        first = max(1, int(start))
        return "\n".join(f"{n:4} {line}" for n, line in enumerate(lines[first - 1 : int(end)], first)) or "No such lines"

    def _search_code(self, text: str) -> str:
        if not text.strip():
            raise ValueError("text is empty")
        hits = [
            f"{path}:{n}: {line.strip()[:200]}"
            for path, source in self._tree.items()
            for n, line in enumerate(source.splitlines(), 1)
            if text.lower() in line.lower()
        ]
        return "\n".join(hits[:60]) or "No match"

    def _git_log(self) -> str:
        return self._workspace.log()

    def _search_logs(self, text: str) -> str:
        records = (json.dumps(record) for record in self._evidence["logs"])
        return "\n".join([r[:1200] for r in records if text.lower() in r.lower()][:20]) or "No match"

    def _get_trace(self, trace_id: str) -> str:
        found = [s for s in self._evidence["spans"] + self._evidence["logs"] if s.get("trace_id") == trace_id]
        return "\n".join(json.dumps(item)[:800] for item in found[:60]) or "No such trace"
