"""Source-level forbidden-construct scanner for SYN-002 (comment/string-aware)."""

from __future__ import annotations

import re
from pathlib import Path

SAFE_SYSFUNCS = {
    "$clog2", "$bits", "$signed", "$unsigned",
}
FORBIDDEN_KW = (
    "initial", "final", "force", "release", "bind", "program", "primitive", "config",
    "always_ff", "posedge", "negedge",
)
RESERVED_PREFIX_RE = re.compile(
    r"\b(?:xz_out_mon|xz_harness|case_xz_\w*|qdi_formal_\w*|Vdut_\w*)\b"
)
FORBIDDEN_DIR_RE = re.compile(r"`\s*(?:celldefine|uselib|library)\b")
NON_IDENT_KW = {
    "assign", "wire", "tri", "wand", "wor", "uwire", "trireg", "logic", "reg", "var", "and", "or", "nand", "nor",
    "xor", "xnor", "buf", "not", "bufif0", "bufif1", "notif0", "notif1", "pullup", "pulldown", "cmos", "nmos",
    "pmos", "rcmos", "rnmos", "rpmos", "tran", "rtran", "tranif0", "tranif1", "rtranif0", "rtranif1", "always",
    "always_ff", "always_comb", "always_latch", "begin", "end", "if", "else", "case", "for", "while", "repeat",
    "posedge", "negedge", "supply0", "supply1", "interconnect",
}
VAR_TYPES = r"(?:logic|reg|bit|byte|int|integer|shortint|longint|time|realtime|real|shortreal)"
DIRS = r"(?:input|output|inout|ref)"
QUALS = r"(?:const|static|automatic|var|signed|unsigned)"
DECL_RE = re.compile(
    rf"(?P<pre>^|[;{{}}(,]|\bbegin\b|\bend\b|\bgenerate\b|\belse\b|\bendcase\b)\s*"
    rf"(?:(?P<dir>{DIRS})\s+)?(?:{QUALS}\s+)*(?P<ty>{VAR_TYPES}\b)?",
    re.M,
)
SYS_RE = re.compile(r"(?<![A-Za-z0-9_$])\$[A-Za-z_][A-Za-z0-9_$]*")
DPI_RE = re.compile(r"\b(?:import|export)\s*\"DPI")
TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*|\S")


def strip_source(text: str) -> tuple[str, str]:
    """Return (comments_removed, comments_and_strings_removed); newlines are preserved."""
    keep, blank = [], []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            keep.append(" "), blank.append(" ")
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            seg = re.sub(r"[^\n]", " ", text[i:j])
            keep.append(seg), blank.append(seg)
            i = j
        elif ch == '"':
            j = i + 1
            while j < n and text[j] != '"' and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            j = min(j + 1, n)
            keep.append(text[i:j]), blank.append('"' + " " * max(0, j - i - 2) + '"')
            i = j
        else:
            keep.append(ch), blank.append(ch)
            i += 1
    return "".join(keep), "".join(blank)


def _blank_param_lists(text: str) -> str:
    """Blank `#( ... )` and `(* ... *)` attribute lists so their `=` are not flagged as initializers."""
    out = list(text)
    for m in re.finditer(r"#\s*\(", text):
        depth, j = 0, m.end() - 1
        while j < len(text):
            if text[j] == "(":
                depth += 1
            elif text[j] == ")":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        for k in range(m.end(), min(j, len(text))):
            if out[k] != "\n":
                out[k] = " "
    for m in re.finditer(r"\(\*.*?\*\)", text, flags=re.S):
        for k in range(m.start(), m.end()):
            if out[k] != "\n":
                out[k] = " "
    return "".join(out)


def _prev_tokens(text: str, pos: int, count: int = 2) -> list[str]:
    toks = TOKEN_RE.findall(text[max(0, pos - 400):pos])
    return toks[-count:]


def _scan_delays(clean: str, emit) -> None:
    for m in re.finditer(r"#", clean):
        i = m.start()
        if i > 0 and clean[i - 1] == "#":
            continue
        if clean.startswith("##", i):
            emit(i, "cycle delay `##` is forbidden")
            continue
        rest = clean[i + 1:].lstrip()
        if not rest.startswith("("):
            emit(i, "`#` delay is forbidden")
            continue
        prev = _prev_tokens(clean, i, 4)
        last = prev[-1] if prev else ""
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", last) and last not in NON_IDENT_KW:
            continue
        if last == ";" and "import" in prev:
            continue
        emit(i, "`#(...)` delay is forbidden")


def _scan_decl_inits(clean: str, emit) -> None:
    text = _blank_param_lists(clean)
    for m in DECL_RE.finditer(text):
        if not (m.group("dir") or m.group("ty")):
            continue
        if m.group("pre") == "(" and re.search(r"\bfor\s*$", text[:m.start("pre")]):
            continue
        in_list = m.group("pre") in ("(", ",")
        depth, j = 0, m.end()
        while j < len(text):
            ch = text[j]
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                if depth == 0:
                    break
                depth -= 1
            elif depth == 0 and (ch == ";" or (in_list and ch == ",")):
                break
            elif depth == 0 and ch == "=" and text[j - 1] not in "=!<>" and text[j + 1:j + 2] != "=":
                emit(m.end(), "variable/port declaration initializer is forbidden")
                break
            j += 1


def scan_text(text: str, fname: str) -> list[str]:
    keep, clean = strip_source(text)
    hits: list[str] = []

    def emit(pos: int, msg: str) -> None:
        if len(hits) < 50:
            hits.append(f"{fname}:{clean.count(chr(10), 0, pos) + 1}: {msg}")

    for m in DPI_RE.finditer(keep):
        emit(m.start(), "DPI import/export is forbidden")
    for m in FORBIDDEN_DIR_RE.finditer(clean):
        emit(m.start(), f"compiler directive `{m.group(0).strip()}` is forbidden")
    for m in RESERVED_PREFIX_RE.finditer(clean):
        emit(m.start(), f"reserved verifier identifier `{m.group(0)}` is forbidden")
    for kw in FORBIDDEN_KW:
        for m in re.finditer(rf"(?<![\w$]){kw}(?![\w$])", clean):
            emit(m.start(), f"`{kw}` is forbidden")
    _scan_delays(clean, emit)
    _scan_decl_inits(clean, emit)
    for m in SYS_RE.finditer(clean):
        if m.group(0) not in SAFE_SYSFUNCS:
            emit(m.start(), f"system task/function `{m.group(0)}` is forbidden")
    return hits


def scan_files(files: list[Path]) -> list[str]:
    hits: list[str] = []
    for f in files:
        hits.extend(scan_text(f.read_text(encoding="utf-8", errors="replace"), f.name))
    return hits
