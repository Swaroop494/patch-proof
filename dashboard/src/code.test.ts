import { expect, test } from "vitest";
import { highlight, highlightLines, parseDiff } from "./code";

test("highlighting never changes the source", () => {
  const source = '@app.get("/x")\nasync def f(a: int = 1_000):  # "note"\n    """doc\n    two"""\n    s = f"{a!r}" + \'it\\\'s\n    return None';
  expect(highlight(source).map((t) => t.text).join("")).toBe(source);
  expect(highlightLines(source).map((l) => l.map((t) => t.text).join("")).join("\n")).toBe(source);
  expect(highlight("# def x").map((t) => t.kind)).toEqual(["comment"]);
  expect(highlight('"# no"').map((t) => t.kind)).toEqual(["string"]);
});

test("a diff keeps line numbers, files, and deleted lines that look like headers", () => {
  const files = parseDiff("diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -3,3 +3,2 @@ def f\n x\n--- old\n y\n\\ No newline at end of file\n--- a/b.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-gone\n");
  expect(files.map((f) => f.path)).toEqual(["a.py", "b.py (deleted)"]);
  expect(files[0].lines).toEqual([
    { kind: "hunk", text: "def f" }, { kind: "same", text: "x", old: 3, new: 3 }, { kind: "del", text: "-- old", old: 4 }, { kind: "same", text: "y", old: 5, new: 4 },
  ]);
  expect(files[1].lines.at(-1)).toEqual({ kind: "del", text: "gone", old: 1 });
});

test("text that is no diff gives no files", () => expect(parseDiff("hello")).toEqual([]));
