#!/usr/bin/env python3
"""Per-file JavaScript coverage table for an addon, from the data saved by odoo_jscov.py.

Usage:  python3 report.py <jscov dir> <addons dir> [--addon oducustomer] [--title TEXT]

Inputs: ``<jscov dir>/run-*.json`` (V8 ``Profiler.takePreciseCoverage`` block ranges, one file per page run)
and ``script-<sha1>.js`` (the exact un-minified ``debug=assets`` bundle text V8 executed); the source files
``<addons dir>/<addon>/static/src/**/*.js``.

Method
* In debug=assets bundles ``assetsbundle.py`` prefixes every file with a banner
  ``/****\\n*  Filepath: /<addon>/static/src/x.js  *\\n*  Lines: N  *\\n****/`` and the JS transpiler wraps an ES
  module into ``odoo.define('@<addon>/x', [deps], function (require) {'use strict'; let __exports = {};``
  ... ``return __exports;});`` (3 lines added on top, imports/exports rewritten in place, a few lines appended).
  The file's segment is the text between its banner and the next banner.
* Segment lines are aligned to source lines with difflib on stripped line text; the non-equal blocks
  (rewritten import/export lines) are aligned by a small similarity-based alignment. Segment lines with no
  source counterpart (wrapper, ``__exports`` trailer) are ignored.
* V8 offsets are UTF-16 code units; they are converted to Python indices. Every character of a segment gets
  the count of the innermost V8 range containing it (functions and blocks are properly nested, so painting
  from the largest to the smallest range gives the innermost count). Runs are merged: a character is
  executed if it was executed in any run.
* Code line = source line with something outside comments. A line is "missed" when every non-blank,
  non-comment character of it has count 0; "partial" when it has both executed and never-executed code.
* Functions = V8 function entries that start inside the file's source text, excluding the module factory,
  class-field initializers (``<instance_members_initializer>``/``<static_initializer>``) and transpiler
  helpers on import lines (``const _t = ...``). V8 only reports functions it has compiled, so functions nested
  inside a never-called function are not counted separately (their lines are still counted as missed).
"""
import argparse
import bisect
import difflib
import glob
import json
import os
import re
import sys
import textwrap

HEADER_RE = re.compile(r"\n/\*{5,}\n\*  Filepath: (\S+)\s+\*\n\*  Lines: (\d+)\s+\*\n\*{5,}/\n")
ASTRAL_RE = re.compile("[\U00010000-\U0010FFFF]")
TEMPLATE_NAME_RE = re.compile(r"""t-name=["']([^"']+)["']""")
SYNTHETIC = ("<instance_members_initializer>", "<static_initializer>")


def read_text(path):
    with open(path, encoding="utf-8", errors="surrogatepass", newline="") as fh:
        return fh.read()


class Script:
    """Bundle text with UTF-16 <-> code point conversion and its per-file segments."""

    def __init__(self, text, addon):
        self.text = text
        astral = [m.start() for m in ASTRAL_RE.finditer(text)]
        # UTF-16 offset just after each astral character (which takes 2 UTF-16 units)
        self.astral_ends = [p + k + 2 for k, p in enumerate(astral)]
        self.segments = {}
        banners = list(HEADER_RE.finditer(text))
        prefix = f"/{addon}/static/src/"
        for i, m in enumerate(banners):
            if m.group(1).startswith(prefix) and m.group(1).endswith(".js"):
                end = banners[i + 1].start() if i + 1 < len(banners) else len(text)
                self.segments[m.group(1)[len(prefix):]] = (m.end(), end)

    def to_index(self, utf16):
        return utf16 - bisect.bisect_right(self.astral_ends, utf16)


def code_mask(lines):
    """For each line, the set of column indexes that are code (not comment, not whitespace)."""
    masks = []
    in_block = False
    quote = None  # ' " or ` (template literals may span lines)
    for line in lines:
        cols = set()
        i, n = 0, len(line)
        while i < n:
            ch = line[i]
            if in_block:
                if line.startswith("*/", i):
                    in_block = False
                    i += 2
                    continue
                i += 1
                continue
            if quote:
                cols.add(i)
                if ch == "\\":
                    cols.add(i + 1)
                    i += 2
                    continue
                if ch == quote:
                    quote = None
                i += 1
                continue
            if line.startswith("//", i):
                break
            if line.startswith("/*", i):
                in_block = True
                i += 2
                continue
            if ch in "'\"`":
                quote = ch
            if not ch.isspace():
                cols.add(i)
            i += 1
        if quote in ("'", '"'):
            quote = None  # unterminated single-line string: do not leak state
        masks.append({c for c in cols if c < n})
    return masks


def _norm(line):
    line = line.strip()
    line = re.sub(r"^export\s+(default\s+)?", "", line)
    line = re.sub(r"__exports(\.\w+|\[[^\]]+\])\s*=\s*", "", line)
    return line


def align(src_lines, seg_lines):
    """Map source line index -> segment line index."""
    a = [s.strip() for s in src_lines]
    b = [s.strip() for s in seg_lines]
    mapping = {}
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                mapping[i1 + k] = j1 + k
        elif tag == "replace":
            # Needleman-Wunsch on the block, score = similarity (pairs below 0.35 are not allowed)
            xs, ys = [_norm(s) for s in a[i1:i2]], [_norm(s) for s in b[j1:j2]]
            n, m = len(xs), len(ys)
            sim = [[difflib.SequenceMatcher(None, x, y).ratio() if x or y else 1.0 for y in ys] for x in xs]
            best = [[0.0] * (m + 1) for _ in range(n + 1)]
            for i in range(n - 1, -1, -1):
                for j in range(m - 1, -1, -1):
                    options = [best[i + 1][j], best[i][j + 1]]
                    if sim[i][j] >= 0.35:
                        options.append(sim[i][j] + best[i + 1][j + 1])
                    best[i][j] = max(options)
            i = j = 0
            while i < n and j < m:
                if sim[i][j] >= 0.35 and best[i][j] == sim[i][j] + best[i + 1][j + 1]:
                    mapping[i1 + i] = j1 + j
                    i += 1
                    j += 1
                elif best[i][j] == best[i + 1][j]:
                    i += 1
                else:
                    j += 1
    return mapping


def wrap(label, text):
    return textwrap.fill(text, width=118, initial_indent=label, subsequent_indent="      ", break_on_hyphens=False)


def compress(numbers):
    out, start, prev = [], None, None
    for n in numbers:
        if start is None:
            start = prev = n
        elif n == prev + 1:
            prev = n
        else:
            out.append(f"{start}" if start == prev else f"{start}-{prev}")
            start = prev = n
    if start is not None:
        out.append(f"{start}" if start == prev else f"{start}-{prev}")
    return ", ".join(out)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("jscov_dir")
    parser.add_argument("addons_dir")
    parser.add_argument("--addon", default="oducustomer")
    parser.add_argument("--title", default="")
    args = parser.parse_args()
    addon = args.addon
    src_root = os.path.join(args.addons_dir, addon, "static", "src")
    files = sorted(os.path.relpath(p, src_root) for p in glob.glob(os.path.join(src_root, "**", "*.js"), recursive=True))
    run_paths = sorted(glob.glob(os.path.join(args.jscov_dir, "run-*.json")), key=lambda p: int(re.sub(r"\D", "", os.path.basename(p))))
    if not run_paths:
        sys.exit(f"no run-*.json in {args.jscov_dir}: the instrumented page run did not complete")

    sources = {f: read_text(os.path.join(src_root, f)).split("\n") for f in files}
    src_masks = {f: code_mask(lines) for f, lines in sources.items()}
    import_lines = {}
    for f, lines in sources.items():
        import_lines[f], inside = set(), False
        for i, line in enumerate(lines):
            if re.match(r"\s*import\b", line):
                inside = True
            if inside:
                import_lines[f].add(i)
                if re.search(r"""\bfrom\s*["']|^\s*import\s*["']""", line) or line.rstrip().endswith(";"):
                    inside = False

    executed = {f: {} for f in files}   # source line -> [any code char executed, any code char never executed]
    seen_lines = {f: set() for f in files}
    functions = {f: {} for f in files}  # (line, col, name) -> called
    loaded = {f: False for f in files}
    unmapped = {f: set() for f in files}
    templates, runs_info, scripts = set(), [], {}
    for run_path in run_paths:
        run = json.load(open(run_path, encoding="utf-8"))
        runs_info.append(f"{os.path.basename(run_path)}: {run['test'].rsplit('.', 2)[-2:][-1]} "
                         f"{run['page_url'].split('?')[1].split('&id=')[0]}")
        templates.update(t["name"] for t in run.get("templates", []))
        if run.get("templates_truncated"):
            runs_info[-1] += f" (template scan truncated: {run['templates_truncated']} scripts not read)"
        for bundle in run["bundles"]:
            name = bundle["source"]
            if name not in scripts:
                scripts[name] = Script(read_text(os.path.join(args.jscov_dir, name)), addon)
            script = scripts[name]
            ranges = []
            for order, fn in enumerate(bundle["functions"]):
                for k, r in enumerate(fn["ranges"]):
                    s, e = script.to_index(r["startOffset"]), script.to_index(r["endOffset"])
                    ranges.append((-(e - s), order, k, s, e, r["count"]))
            ranges.sort()
            for f in files:
                if f not in script.segments:
                    continue
                p0, p1 = script.segments[f]
                seg_text = script.text[p0:p1]
                seg_lines = seg_text.split("\n")
                counts = [None] * (p1 - p0)
                for _, _, _, s, e, c in ranges:
                    a, b = max(s, p0), min(e, p1)
                    if a < b:
                        counts[a - p0:b - p0] = [c] * (b - a)
                mapping = align(sources[f], seg_lines)
                reverse = {j: i for i, j in mapping.items()}
                seg_masks = code_mask(seg_lines)
                line_starts, pos = [], 0
                for line in seg_lines:
                    line_starts.append(pos)
                    pos += len(line) + 1
                for i, mask in enumerate(src_masks[f]):
                    if not mask:
                        continue
                    if i not in mapping:
                        unmapped[f].add(i + 1)
                        continue
                    j = mapping[i]
                    state = executed[f].setdefault(i + 1, [False, False])
                    seen_lines[f].add(i + 1)
                    seg_line = seg_lines[j]
                    # `;` and `,` belong to the enclosing statement/list (e.g. the `;` after a class field
                    # initializer is outside the initializer's range): ignore them unless nothing else is there
                    cols = [c for c in seg_masks[j] if seg_line[c] not in ";,"] or list(seg_masks[j])
                    for col in cols:
                        c = counts[line_starts[j] + col]
                        if c is None:
                            continue
                        if c > 0:
                            state[0] = True
                        elif i not in import_lines[f]:
                            # never-called transpiler helpers on import lines (`const _t = ...`) are not source
                            state[1] = True
                # functions
                for fn in bundle["functions"]:
                    s = script.to_index(fn["ranges"][0]["startOffset"])
                    if not p0 <= s < p1 or fn["functionName"] in SYNTHETIC:
                        continue
                    j = bisect.bisect_right(line_starts, s - p0) - 1
                    if j not in reverse:
                        continue  # module factory (wrapper line) or transpiler trailer
                    i = reverse[j]
                    if i in import_lines[f]:
                        continue  # transpiler helper generated on an import line (e.g. `const _t = ...`)
                    key = (i + 1, s - p0 - line_starts[j], fn["functionName"] or "(anonymous)")
                    called = fn["ranges"][0]["count"] > 0
                    functions[f][key] = functions[f].get(key, False) or called
                # module loaded = the factory body executed
                first_code = min((mapping[i] for i, m in enumerate(src_masks[f]) if m and i in mapping), default=None)
                if first_code is not None:
                    c = counts[line_starts[first_code] + min(seg_masks[first_code] or {0})]
                    loaded[f] = loaded[f] or bool(c)

    xml_templates = set()
    for xml in glob.glob(os.path.join(src_root, "**", "*.xml"), recursive=True):
        xml_templates.update(n for n in TEMPLATE_NAME_RE.findall(read_text(xml)) if n.startswith(addon + "."))

    out = []
    out.append(f"JS coverage of {addon}/static/src/**/*.js {args.title}".rstrip())
    out.append("Measured: V8 precise block coverage (Profiler.startPreciseCoverage callCount+detailed) of the Hoot page")
    out.append("run(s) below, on the un-minified debug=assets bundle, mapped back to source lines. A code line is a")
    out.append("non-blank, non-comment source line; Miss = no code character of the line ever executed; Part = line")
    out.append("with both executed and never-executed code (e.g. an untaken ternary branch); Funcs = source functions")
    out.append("V8 reported (methods, getters, arrows, callbacks; not class-field initializers), FMiss = never called.")
    out.append("Not measured: Owl XML templates (compiled at runtime; only the names of compiled templates are listed),")
    out.append("SCSS, and functions nested inside never-called functions (not reported by V8; their lines count as Miss).")
    out.extend("  " + r for r in runs_info)
    out.append("")
    width = max(len(f) for f in files)
    out.append(f"{'File':<{width}}  {'Lines':>5} {'Miss':>5} {'Part':>5} {'Line%':>6}  {'Funcs':>5} {'FMiss':>5} {'Func%':>6}  Missing lines")
    out.append("-" * (width + 50))
    tot = [0, 0, 0, 0, 0]
    details = []
    for f in files:
        code = [i + 1 for i, m in enumerate(src_masks[f]) if m]
        if not loaded[f]:
            miss = list(code)
            part = []
            note = "  (module never loaded)" if seen_lines[f] else "  (not in any executed bundle)"
        else:
            miss = [n for n in code if n in executed[f] and not executed[f][n][0]]
            part = [n for n in code if n in executed[f] and executed[f][n][0] and executed[f][n][1]]
            note = ""
        fn = functions[f]
        fmiss = sorted(k for k, called in fn.items() if not called or not loaded[f])
        nlines, nfn = len(code), len(fn)
        line_pct = 100.0 * (nlines - len(miss)) / nlines if nlines else 100.0
        fn_pct = f"{100.0 * (nfn - len(fmiss)) / nfn:5.1f}%" if nfn else "   n/a"
        out.append(f"{f:<{width}}  {nlines:>5} {len(miss):>5} {len(part):>5} {line_pct:5.1f}%  {nfn:>5} {len(fmiss):>5} {fn_pct:>6}  {compress(miss)}{note}")
        tot = [tot[0] + nlines, tot[1] + len(miss), tot[2] + len(part), tot[3] + nfn, tot[4] + len(fmiss)]
        if fmiss or part or unmapped[f]:
            details.append(f"{f}:")
            if fmiss:
                details.append(wrap("  never called: ", ", ".join(f"{name}@{line}" for line, _, name in fmiss)))
            if part:
                details.append(wrap("  partial lines: ", compress(part)))
            if unmapped[f]:
                details.append("  WARNING code lines not aligned to the bundle (not counted): " + compress(sorted(unmapped[f])))
    out.append("-" * (width + 50))
    tl = 100.0 * (tot[0] - tot[1]) / tot[0] if tot[0] else 100.0
    tf = f"{100.0 * (tot[3] - tot[4]) / tot[3]:5.1f}%" if tot[3] else "   n/a"
    out.append(f"{'TOTAL':<{width}}  {tot[0]:>5} {tot[1]:>5} {tot[2]:>5} {tl:5.1f}%  {tot[3]:>5} {tot[4]:>5} {tf:>6}")
    out.append("")
    compiled = sorted(t for t in templates if t.startswith(addon + "."))
    out.append(wrap("Owl templates compiled (= rendered at least once) during the run(s): ", ", ".join(compiled) or "none"))
    out.append(wrap(f"Owl templates of {addon} never compiled: ", ", ".join(sorted(xml_templates - set(compiled))) or "none"))
    out.append("(Inline xml`` templates are not included in either list.)")
    out.append("")
    out.extend(details)
    print("\n".join(out))


if __name__ == "__main__":
    main()
