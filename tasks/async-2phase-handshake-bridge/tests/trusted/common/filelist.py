"""Safe parser and sandbox boundary validator for `/work/rtl/filelist.f`."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

ALLOWED_RTL_SUFFIXES = {".v", ".sv", ".vh", ".svh"}
INCLUDE_TOKEN_RE = re.compile(r"`\s*include\b([^\n]*)")
QUOTED_INC_RE = re.compile(r'^\s*"([^"]+)"\s*$')
MAX_TOTAL_RTL_BYTES = 8 * 1024 * 1024


class SubmissionBoundaryError(ValueError):
    """Raised when `filelist.f` or candidate RTL violates `/work/rtl` sandbox rules."""


@dataclass(frozen=True)
class ValidatedSubmission:
    rtl_root: Path
    filelist_path: Path
    source_files: tuple[Path, ...]
    include_dirs: tuple[Path, ...]


def strip_sv_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    return text


def _ensure_inside_rtl_no_symlinks(target: Path, rtl_root: Path) -> Path:
    cur = target
    while True:
        if cur.is_symlink():
            raise SubmissionBoundaryError(f"symlink forbidden in submission: {target}")
        if cur == rtl_root or cur.parent == cur:
            break
        cur = cur.parent

    resolved = target.resolve()
    try:
        resolved.relative_to(rtl_root)
    except ValueError as exc:
        raise SubmissionBoundaryError(f"path escapes /work/rtl: {target}") from exc
    return resolved


def load_validated_filelist(work_dir: Path) -> ValidatedSubmission:
    rtl_root_raw = work_dir / "rtl"
    if not rtl_root_raw.exists() or rtl_root_raw.is_symlink() or not rtl_root_raw.is_dir():
        raise SubmissionBoundaryError("missing or invalid /work/rtl directory")
    rtl_root = rtl_root_raw.resolve()

    fl_raw = rtl_root / "filelist.f"
    if not fl_raw.exists() or fl_raw.is_symlink() or not fl_raw.is_file():
        raise SubmissionBoundaryError("missing regular file /work/rtl/filelist.f")

    lines = fl_raw.read_text(encoding="utf-8", errors="strict").splitlines()
    sources: list[Path] = []
    seen: set[Path] = set()

    for lineno, raw in enumerate(lines, start=1):
        entry = raw.strip()
        if not entry or entry.startswith("#"):
            continue
        if entry.startswith("/") or entry.startswith("~"):
            raise SubmissionBoundaryError(f"filelist.f:{lineno}: absolute path forbidden: {entry}")
        rel = Path(entry)
        if ".." in rel.parts:
            raise SubmissionBoundaryError(f"filelist.f:{lineno}: '..' traversal forbidden: {entry}")
        cand = _ensure_inside_rtl_no_symlinks(rtl_root / rel, rtl_root)
        if not cand.is_file():
            raise SubmissionBoundaryError(f"filelist.f:{lineno}: file does not exist: {entry}")
        if cand.suffix.lower() not in ALLOWED_RTL_SUFFIXES:
            raise SubmissionBoundaryError(f"filelist.f:{lineno}: unsupported extension: {entry}")
        if cand not in seen:
            seen.add(cand)
            sources.append(cand)

    if not sources:
        raise SubmissionBoundaryError("filelist.f lists zero design source files")

    inc_dirs = sorted({rtl_root, *(p.parent for p in sources)})

    all_rtl_files = list(sources)
    total_bytes = 0
    for extra in rtl_root.rglob("*"):
        if extra.is_symlink():
            raise SubmissionBoundaryError(f"symlink forbidden inside /work/rtl: {extra}")
        if extra.exists() and not extra.is_file() and not extra.is_dir():
            raise SubmissionBoundaryError(f"special file forbidden inside /work/rtl: {extra}")
        if extra.is_file():
            total_bytes += extra.stat().st_size
            if total_bytes > MAX_TOTAL_RTL_BYTES:
                raise SubmissionBoundaryError("submission exceeds 8 MiB total size limit")
            if extra.suffix.lower() in {".vh", ".svh"} and extra not in seen:
                all_rtl_files.append(extra.resolve())

    for src in all_rtl_files:
        clean = strip_sv_comments(src.read_text(encoding="utf-8", errors="replace"))
        for m in INCLUDE_TOKEN_RE.finditer(clean):
            qm = QUOTED_INC_RE.match(m.group(1))
            if not qm:
                raise SubmissionBoundaryError(
                    f"{src.name}: `include must use a literal double-quoted relative path"
                )
            inc_target = qm.group(1).strip()
            if inc_target.startswith("/") or inc_target.startswith("~") or ".." in Path(inc_target).parts:
                raise SubmissionBoundaryError(f"{src.name}: forbidden `include path: {inc_target}")
            resolved_hits = []
            for base in (src.parent, *inc_dirs):
                probe = base / inc_target
                if probe.exists() or probe.is_symlink():
                    resolved_hits.append(_ensure_inside_rtl_no_symlinks(probe, rtl_root))
            if not resolved_hits:
                raise SubmissionBoundaryError(f"{src.name}: unresolved `include: {inc_target}")

    return ValidatedSubmission(
        rtl_root=rtl_root,
        filelist_path=fl_raw,
        source_files=tuple(sources),
        include_dirs=tuple(inc_dirs),
    )
