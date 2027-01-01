export type TokenKind = "keyword" | "string" | "comment" | "number" | "call" | "decorator" | "plain";
export interface Token { kind: TokenKind; text: string }

const PYTHON = new RegExp(
  [
    /(?<comment>#.*)/,
    /(?<string>(?:\b[rbfuRBFU]{1,2})?(?:"""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?))/,
    /(?<decorator>^\s*@[\w.]+)/,
    /(?<keyword>\b(?:False|None|True|and|as|assert|async|await|break|class|continue|def|del|elif|else|except|finally|for|from|global|if|import|in|is|lambda|nonlocal|not|or|pass|raise|return|try|while|with|yield)\b)/,
    /(?<number>\b\d[\d_]*(?:\.\d+)?\b)/,
    /(?<call>\b[A-Za-z_]\w*(?=\())/,
  ].map((r) => r.source).join("|"),
  "gm",
);

/** Splits Python into coloured runs. Joining the texts always gives the source back. */
export function highlight(source: string): Token[] {
  const out: Token[] = [];
  let end = 0;
  for (const m of source.matchAll(PYTHON)) {
    if (!m[0]) continue;
    if (m.index > end) out.push({ kind: "plain", text: source.slice(end, m.index) });
    const kind = Object.entries(m.groups!).find(([, v]) => v !== undefined)![0] as TokenKind;
    out.push({ kind, text: m[0] });
    end = m.index + m[0].length;
  }
  if (end < source.length) out.push({ kind: "plain", text: source.slice(end) });
  return out;
}

/** The same runs, cut at line ends. */
export function highlightLines(source: string): Token[][] {
  const lines: Token[][] = [[]];
  for (const t of highlight(source)) {
    t.text.split("\n").forEach((text, i) => {
      if (i) lines.push([]);
      if (text) lines.at(-1)!.push({ kind: t.kind, text });
    });
  }
  return lines;
}

export interface DiffLine { kind: "add" | "del" | "same" | "hunk"; text: string; old?: number; new?: number }
export interface DiffFile { path: string; lines: DiffLine[] }

/** Reads a unified diff as `git diff` writes it. */
export function parseDiff(diff: string): DiffFile[] {
  const files: DiffFile[] = [];
  let oldNo = 0, newNo = 0, oldLeft = 0, newLeft = 0;
  let from = "";
  for (const line of diff.replace(/\r\n/g, "\n").split("\n")) {
    // Inside a hunk a line starting with --- is a deleted line, not a file header
    if (oldLeft > 0 || newLeft > 0) {
      const file = files.at(-1)!;
      const text = line.slice(1);
      if (line[0] === "+") { file.lines.push({ kind: "add", text, new: newNo++ }); newLeft--; continue; }
      if (line[0] === "-") { file.lines.push({ kind: "del", text, old: oldNo++ }); oldLeft--; continue; }
      if (line[0] === "\\") continue;
      file.lines.push({ kind: "same", text, old: oldNo++, new: newNo++ });
      oldLeft--; newLeft--;
      continue;
    }
    if (line.startsWith("--- ")) from = line.slice(4).replace(/^a\//, "");
    else if (line.startsWith("+++ ")) {
      const to = line.slice(4).replace(/^b\//, "");
      files.push({ path: to === "/dev/null" ? `${from} (deleted)` : to, lines: [] });
    } else {
      const hunk = line.match(/^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)/);
      if (!hunk) continue;
      if (!files.length) files.push({ path: "patch", lines: [] });
      oldNo = +hunk[1]; newNo = +hunk[3];
      oldLeft = +(hunk[2] ?? 1); newLeft = +(hunk[4] ?? 1);
      files.at(-1)!.lines.push({ kind: "hunk", text: hunk[5].trim() || `line ${newNo}` });
    }
  }
  return files;
}
