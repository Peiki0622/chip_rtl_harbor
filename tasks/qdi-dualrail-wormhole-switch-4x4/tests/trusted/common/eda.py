"""EDA binary discovery and process-group-safe subprocess execution."""

from __future__ import annotations

import dataclasses
import os
import shutil
import signal
import subprocess
from pathlib import Path

OSS_CAD_CANDIDATES = (
    "/opt/openroad/bin",
    "/opt/oss-cad-suite/bin",
)


@dataclasses.dataclass(frozen=True)
class CmdResult:
    argv: list[str]
    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool


def _candidate_bin_dirs() -> list[str]:
    dirs: list[str] = []
    oss_root = os.environ.get("OSS_CAD_SUITE", "").strip()
    if oss_root:
        dirs.append(str(Path(oss_root) / "bin"))
    dirs.extend(OSS_CAD_CANDIDATES)
    return dirs


def build_eda_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {
        k: v for k, v in os.environ.items()
        if k not in ("VERIFIER_LOGS_DIR", "LOGS_DIR", "WORK_DIR", "PYTHONPATH", "MAKEFLAGS", "MFLAGS", "GNUMAKEFLAGS")
    }
    path_parts = [p for p in env.get("PATH", "").split(os.pathsep) if p]
    for cand in reversed(_candidate_bin_dirs()):
        if Path(cand).is_dir() and cand not in path_parts:
            path_parts.insert(0, cand)
    env["PATH"] = os.pathsep.join(path_parts)
    if extra:
        env.update(extra)
    return env


def find_eda_tool(name: str) -> Path:
    env_override = os.environ.get(f"{name.upper()}_BIN", "").strip()
    if env_override:
        p = Path(env_override)
        if p.is_file() and os.access(p, os.X_OK):
            return p.resolve()

    for base in _candidate_bin_dirs():
        cand = Path(base) / name
        if cand.is_file() and os.access(cand, os.X_OK):
            return cand.resolve()

    hit = shutil.which(name, path=build_eda_env().get("PATH"))
    if hit:
        p = Path(hit)
        if p.is_file() and os.access(p, os.X_OK):
            return p.resolve()

    raise FileNotFoundError(f"Required EDA tool not found: {name}")


def run_pgroup(
    argv: list[str],
    *,
    cwd: Path,
    timeout_sec: float,
    env: dict[str, str] | None = None,
) -> CmdResult:
    """Run command in a dedicated process group and reap the whole group on timeout."""
    run_env = build_eda_env(env)
    with subprocess.Popen(
        argv,
        cwd=str(cwd),
        env=run_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
        start_new_session=True,
    ) as proc:
        try:
            out, err = proc.communicate(timeout=timeout_sec)
            return CmdResult(
                argv=list(argv),
                returncode=proc.returncode,
                stdout=out,
                stderr=err,
                timed_out=False,
            )
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            out, err = proc.communicate()
            return CmdResult(
                argv=list(argv),
                returncode=None,
                stdout=out or "",
                stderr=err or "",
                timed_out=True,
            )


def discover_sky130_pdk() -> tuple[Path, Path, Path]:
    """Locate SKY130HD tt_025C_1v80 Liberty, tech LEF, and cell LEF."""
    env_lib = os.environ.get("SKY130_HD_LIBERTY")
    env_tlef = os.environ.get("SKY130_HD_TLEF")
    env_clef = os.environ.get("SKY130_HD_CLEF")
    if env_lib and env_tlef and env_clef:
        p_lib, p_tl, p_cl = Path(env_lib), Path(env_tlef), Path(env_clef)
        if p_lib.is_file() and p_tl.is_file() and p_cl.is_file():
            return p_lib, p_tl, p_cl

    orfs_hd = Path("/opt/orfs/flow/platforms/sky130hd")
    if (
        (orfs_hd / "lib/sky130_fd_sc_hd__tt_025C_1v80.lib").is_file()
        and (orfs_hd / "lef/sky130_fd_sc_hd.tlef").is_file()
        and (orfs_hd / "lef/sky130_fd_sc_hd_merged.lef").is_file()
    ):
        return (
            orfs_hd / "lib/sky130_fd_sc_hd__tt_025C_1v80.lib",
            orfs_hd / "lef/sky130_fd_sc_hd.tlef",
            orfs_hd / "lef/sky130_fd_sc_hd_merged.lef",
        )

    roots: list[Path] = []
    pdk_root = os.environ.get("PDK_ROOT", "").strip()
    if pdk_root:
        roots.append(Path(pdk_root))
    roots.extend([
        Path("/opt/pdks/sky130A/libs.ref/sky130_fd_sc_hd"),
        Path("/opt/pdks/volare/sky130/versions"),
        Path("/opt/pdks/skywater-pdk/libraries/sky130_fd_sc_hd/latest"),
    ])
    for r in roots:
        lib = r / "lib/sky130_fd_sc_hd__tt_025C_1v80.lib"
        tlef = r / "techlef/sky130_fd_sc_hd__nom.tlef"
        clef = r / "lef/sky130_fd_sc_hd.lef"
        if lib.is_file() and tlef.is_file() and clef.is_file():
            return lib, tlef, clef
        if r.is_dir():
            libs = sorted(r.rglob("sky130_fd_sc_hd__tt_025C_1v80.lib"))
            tlefs = sorted(r.rglob("sky130_fd_sc_hd__nom.tlef"))
            clefs = sorted(r.rglob("sky130_fd_sc_hd.lef"))
            if libs and tlefs and clefs:
                return libs[0], tlefs[0], clefs[0]
    raise FileNotFoundError("cannot locate SKY130HD tt_025C_1v80.lib / nom.tlef / .lef")
