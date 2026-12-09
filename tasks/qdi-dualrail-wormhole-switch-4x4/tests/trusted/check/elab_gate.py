"""Yosys elaboration gates: multi-config elaboration, interface match, zero-DFF/MEM & driver checks."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from common.eda import find_eda_tool, run_pgroup
from common.filelist import ValidatedSubmission

TOP = "qdi_wormhole_switch_4x4"
YOSYS_TIMEOUT_SEC = 240.0
CONFIGS: dict[str, dict[str, str]] = {
    "dw8_m1111": {},
    "dw16_m1111": {"DATA_W": "16"},
    "dw8_m1010": {"PORT_EN_MASK": "4'b1010"},
    "dw16_m0000": {"DATA_W": "16", "PORT_EN_MASK": "4'b0000"},
}
FORBIDDEN_CELL_SEL = (
    "t:$dff* t:$adff* t:$sdff* t:$dffe* t:$adffe* t:$sdffe* t:$sdffce* "
    "t:$dffsr* t:$dffsre* t:$_DFF* t:$_SDFF* t:$ff t:$_FF_ t:$mem*"
)


@dataclass
class ElabResult:
    config: str
    ok: bool
    failed_step: str = ""
    log_tail: str = ""
    ports_json: Path | None = None
    netlist_json: Path | None = None
    warnings: list[str] = field(default_factory=list)


def _q(p: Path | str) -> str:
    return '"' + str(p).replace('"', '\\"') + '"'


def _chparam_args(cfg: dict[str, str]) -> str:
    return " ".join(f"-chparam {k} {v}" for k, v in cfg.items())


def _run_script(script: str, out_dir: Path, tag: str) -> tuple[bool, str, str, str]:
    ys = out_dir / f"elab_{tag}.ys"
    log_p = out_dir / f"elab_{tag}.log"
    ys.write_text(script, encoding="utf-8")
    res = run_pgroup(
        [str(find_eda_tool("yosys")), "-q", "-l", str(log_p), "-s", str(ys)],
        cwd=out_dir,
        timeout_sec=YOSYS_TIMEOUT_SEC,
    )
    log = log_p.read_text(encoding="utf-8", errors="replace") if log_p.is_file() else (res.stdout + res.stderr)
    marks = re.findall(r"STEP_MARK (\w+)", log)
    step = marks[-1] if marks else "read"
    if res.timed_out:
        return False, step, "yosys timeout", log
    tail = "\n".join([ln for ln in log.splitlines() if "ERROR" in ln or "Warning" in ln][-18:])
    return res.returncode == 0, step, tail or (res.stderr[-1500:]), log


def elaborate(sub: ValidatedSubmission, cfg_name: str, out_dir: Path) -> ElabResult:
    cfg = CONFIGS[cfg_name]
    incs = " ".join(f"-I{_q(d)}" for d in sub.include_dirs)
    files = " ".join(_q(f) for f in sub.source_files)
    ports_json = out_dir / f"ports_{cfg_name}.json"
    chp = _chparam_args(cfg)
    lines = [
        "log STEP_MARK read",
        f"read_verilog -sv -nomem2reg -defer {incs} {files}",
        "log STEP_MARK hierarchy",
        f"hierarchy -check -top {TOP} {chp}".strip(),
        "log STEP_MARK proc",
        "proc",
        "opt_clean",
        f"write_json {_q(ports_json)}",
        "log STEP_MARK flatten",
        "setattr -mod -unset keep_hierarchy *",
        "flatten",
        "opt_clean",
        "log STEP_MARK check_drivers",
        "check",
        "log STEP_MARK no_dff_mem",
        f"select -assert-none {FORBIDDEN_CELL_SEL}",
        "select -assert-none a:init",
    ]
    netlist = None
    if cfg_name == "dw8_m1111":
        netlist = out_dir / "work_netlist_8.json"
        lines += ["log STEP_MARK json", f"write_json {_q(netlist)}"]
    lines.append("log STEP_MARK done")

    ok, step, tail, full_log = _run_script("\n".join(lines) + "\n", out_dir, cfg_name)
    if ok:
        # Reject undriven used wires or conflicting multi-drivers reported by `check`
        bad_drv = [
            ln.strip() for ln in full_log.splitlines()
            if ("used but has no driver" in ln or "conflicting drivers" in ln or "multiple drivers" in ln)
        ]
        if bad_drv:
            return ElabResult(cfg_name, False, "check_drivers", "\n".join(bad_drv[:15]), None, None)

    return ElabResult(
        cfg_name,
        ok,
        "" if ok else step,
        tail,
        ports_json if ports_json.is_file() else None,
        netlist if ok and netlist and netlist.is_file() else None,
    )


def reference_ports(cfg_name: str, ref_sv: Path, out_dir: Path) -> Path:
    dst = out_dir / f"ref_ports_{cfg_name}.json"
    chp = _chparam_args(CONFIGS[cfg_name])
    lines = [
        f"read_verilog -sv -defer {_q(ref_sv)}",
        f"hierarchy -check -top {TOP} {chp}".strip(),
        "proc",
        f"write_json {_q(dst)}",
    ]
    ok, _, tail, _ = _run_script("\n".join(lines) + "\n", out_dir, f"ref_{cfg_name}")
    if not ok:
        raise RuntimeError(f"trusted interface_ref.sv failed to elaborate: {tail}")
    return dst


def _top(json_path: Path) -> dict:
    mods = json.loads(json_path.read_text(encoding="utf-8"))["modules"]
    for name, m in mods.items():
        if name == TOP or m.get("attributes", {}).get("top") in (1, "00000000000000000000000000000001"):
            return m
    raise KeyError(TOP)


def _pval(v) -> int | str:
    s = str(v)
    return int(s, 2) if s and set(s) <= {"0", "1"} else s


def compare_interface(cand_json: Path, ref_json: Path, with_params: bool) -> list[str]:
    cand, ref = _top(cand_json), _top(ref_json)
    errs = []
    cp = {k: (v["direction"], len(v["bits"])) for k, v in cand["ports"].items()}
    rp = {k: (v["direction"], len(v["bits"])) for k, v in ref["ports"].items()}
    for k in sorted(set(cp) | set(rp)):
        if cp.get(k) != rp.get(k):
            errs.append(f"port {k}: candidate={cp.get(k)} reference={rp.get(k)}")
    if with_params:
        cpar = {k: _pval(v) for k, v in cand.get("parameter_default_values", {}).items()}
        for k, v in ref.get("parameter_default_values", {}).items():
            if k not in cpar:
                errs.append(f"parameter {k} missing")
            elif cpar[k] != _pval(v):
                errs.append(f"parameter {k} default {cpar[k]} != {_pval(v)}")
    return errs
