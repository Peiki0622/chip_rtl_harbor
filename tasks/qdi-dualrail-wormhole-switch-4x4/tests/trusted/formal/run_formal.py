"""Stage `formal`: bounded `$global_clock` asynchronous latch-interleaving proof of T01 and T02."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common.eda import find_eda_tool, run_pgroup  # noqa: E402
from common.filelist import load_validated_filelist  # noqa: E402
from common.report_io import (HARD_GATE_FEATURES, make_point, verifier_logs_dir,  # noqa: E402
                              work_dir, write_stage_report)
from formal import gen_sby_harness as gen  # noqa: E402

STAGE = "formal"
DEPTH = int(os.environ.get("QDI_FORMAL_DEPTH", "14"))
TIMEOUT = int(os.environ.get("QDI_FORMAL_TIMEOUT", "75"))
MIN_DEPTH = int(os.environ.get("QDI_FORMAL_MIN_DEPTH", "8"))
GROUPS = (
    ("FORMAL-T02", "T02", "t02_"),
    ("FORMAL-T01", "T01", "t01_"),
)


def _break_residual_comb_loops(rtlil_json: Path, out_sv: Path) -> int:
    """If candidate used pure gate-level C-elements without latches, inspect SCCs; return count."""
    doc = json.loads(rtlil_json.read_text(encoding="utf-8"))
    mod = doc["modules"][gen.TOP]
    adj: dict[int, list[int]] = {}
    for c in mod.get("cells", {}).values():
        ctype = str(c.get("type", ""))
        if ctype in ("$scopeinfo", "$ff") or ctype.startswith("$dff") or ctype.startswith("$_FF"):
            continue
        pdirs = c.get("port_directions", {})
        ins = [b for p, bs in c.get("connections", {}).items() if pdirs.get(p, "input") == "input"
               for b in bs if isinstance(b, int)]
        outs = [b for p, bs in c.get("connections", {}).items() if pdirs.get(p) in ("output", "inout")
                for b in bs if isinstance(b, int)]
        for i in set(ins):
            adj.setdefault(i, []).extend(set(outs))
    # Quick cycle check via DFS
    state: dict[int, int] = {}
    loops = 0
    for n in list(adj):
        if state.get(n, 0) != 0:
            continue
        stack = [(n, 0)]
        state[n] = 1
        while stack:
            u, idx = stack[-1]
            nbrs = adj.get(u, [])
            if idx < len(nbrs):
                stack[-1] = (u, idx + 1)
                v = nbrs[idx]
                st = state.get(v, 0)
                if st == 1:
                    loops += 1
                elif st == 0:
                    state[v] = 1
                    stack.append((v, 0))
            else:
                state[u] = 2
                stack.pop()
    return loops


def _prep_dut(work: Path, tmp: Path) -> tuple[bool, str]:
    sub = load_validated_filelist(work)
    incs = " ".join(f'-I"{d}"' for d in sub.include_dirs)
    files = " ".join(f'"{f}"' for f in sub.source_files)
    fmap = tmp / "async_latch_formal_map.v"
    fmap.write_text(gen.ASYNC_LATCH_FORMAL_MAP, encoding="utf-8")
    lines = [
        f"read_verilog -sv -nomem2reg {incs} {files}",
        f"hierarchy -check -top {gen.TOP} -chparam DATA_W 8 -chparam PORT_EN_MASK 4'b1111",
        "proc",
        "opt_clean",
        "setattr -mod -unset keep_hierarchy *",
        "flatten",
        "opt_clean",
        "simplemap t:$dlatch* t:$adlatch* t:$dlatchsr* t:$sr*",
        f'techmap -autoproc -map "{fmap}"',
        "opt_clean",
        "write_json dut_post_map.json",
        "write_rtlil dut.il",
    ]
    (tmp / "dut_prep.ys").write_text("\n".join(lines) + "\n", encoding="utf-8")
    res = run_pgroup([str(find_eda_tool("yosys")), "-q", "-s", "dut_prep.ys"], cwd=tmp, timeout_sec=180)
    if res.returncode != 0 or res.timed_out:
        return False, (res.stderr or res.stdout)[-2000:]

    # If candidate built gate-level C-elements without latches, break feedback arcs with async2sync/scc
    loops = _break_residual_comb_loops(tmp / "dut_post_map.json", tmp / "dut.il")
    if loops > 0:
        fix_lines = [
            "read_rtlil dut.il",
            "scc -All -set-attr keep 1",
            # Expose and break feedback wires through 1-step $ff on $global_clock
            "iopadmap -bits -outpad $_FF_ D:Q c:* %x:+[Q] %i",
        ]
        # Clean fallback: use Yosys `scc` + `break` via `setattr` is non-standard; instead use python JSON rewriter
        _insert_ff_loop_breakers(tmp / "dut_post_map.json", tmp / "dut_loopfree.json")
        res2 = run_pgroup(
            [str(find_eda_tool("yosys")), "-q", "-p", "read_json dut_loopfree.json; opt_clean; write_rtlil dut.il"],
            cwd=tmp, timeout_sec=120,
        )
        if res2.returncode != 0 or res2.timed_out:
            return False, (res2.stderr or res2.stdout)[-2000:]
    return True, "ok"


def _insert_ff_loop_breakers(in_json: Path, out_json: Path) -> None:
    """Break pure combinational feedback back-edges by inserting 1-bit `$ff` delay elements."""
    doc = json.loads(in_json.read_text(encoding="utf-8"))
    mod = doc["modules"][gen.TOP]
    cells = mod.get("cells", {})
    max_bit = 2
    for p in mod.get("ports", {}).values():
        for b in p["bits"]:
            if isinstance(b, int) and b > max_bit:
                max_bit = b
    for c in cells.values():
        for bs in c.get("connections", {}).values():
            for b in bs:
                if isinstance(b, int) and b > max_bit:
                    max_bit = b

    # Iteratively break cycles on combinational nets (excluding rst_n)
    rst_bits = {b for b in mod["ports"]["rst_n"]["bits"] if isinstance(b, int)}
    for it in range(512):
        drv_cell: dict[int, tuple[str, str, int]] = {}
        adj: dict[int, list[int]] = {}
        for cname, c in cells.items():
            ctype = str(c.get("type", ""))
            if ctype in ("$scopeinfo", "$ff") or ctype.startswith("$dff") or ctype.startswith("$_FF"):
                continue
            pdirs = c.get("port_directions", {})
            ins = [b for p, bs in c.get("connections", {}).items() if pdirs.get(p, "input") == "input"
                   for b in bs if isinstance(b, int)]
            for p, bs in c.get("connections", {}).items():
                if pdirs.get(p) in ("output", "inout"):
                    for k, b in enumerate(bs):
                        if isinstance(b, int):
                            drv_cell[b] = (cname, p, k)
                            for ib in set(ins):
                                adj.setdefault(ib, []).append(b)
        state: dict[int, int] = {}
        back_net: int | None = None
        for n in list(adj):
            if state.get(n, 0) != 0 or n in rst_bits:
                continue
            stack = [(n, 0)]
            state[n] = 1
            while stack and back_net is None:
                u, idx = stack[-1]
                nbrs = adj.get(u, [])
                if idx < len(nbrs):
                    stack[-1] = (u, idx + 1)
                    v = nbrs[idx]
                    st = state.get(v, 0)
                    if st == 1 and v in drv_cell and v not in rst_bits:
                        back_net = v
                        break
                    elif st == 0:
                        state[v] = 1
                        stack.append((v, 0))
                else:
                    state[u] = 2
                    stack.pop()
            if back_net is not None:
                break
        if back_net is None:
            break
        cname, pin, k = drv_cell[back_net]
        max_bit += 1
        raw_net = max_bit
        cells[cname]["connections"][pin][k] = raw_net
        cells[f"$loop_ff_{it}"] = {
            "hide_name": 1,
            "type": "$ff",
            "parameters": {"WIDTH": "00000000000000000000000000000001"},
            "attributes": {},
            "port_directions": {"D": "input", "Q": "output"},
            "connections": {"D": [raw_net], "Q": [back_net]},
        }
    out_json.write_text(json.dumps(doc), encoding="utf-8")


def _parse(log: str) -> tuple[set[str], int, str]:
    failed = set(re.findall(r"Assert failed in \S+: (\S+)", log))
    failed |= set(re.findall(r"failed assertion \S+?\.(\w+) at", log))
    steps = [int(x) for x in re.findall(r"Checking assertions in step (\d+)", log)]
    m = re.search(r"DONE \((\w+)", log)
    return failed, (max(steps) if steps else -1), (m.group(1) if m else "NO_DONE")


def _prior_hard_passed(logs: Path) -> tuple[bool, str]:
    for st in ("env", "check", "async_xray"):
        p = logs / "stage_reports" / f"{st}.json"
        if not p.is_file():
            return False, f"prior stage `{st}` did not produce a report"
        doc = json.loads(p.read_text(encoding="utf-8"))
        if st == "env" and doc.get("status") != "pass":
            return False, "stage `env` did not pass"
        if st in ("check", "async_xray"):
            pts = [pt for pt in doc.get("points", []) if pt.get("feature") in HARD_GATE_FEATURES]
            bad = [pt["id"] for pt in pts if pt.get("result") != "pass"]
            if not pts or bad:
                return False, f"{st} hard gate failed: {', '.join(bad) or 'no points'}"
    return True, "ok"


def run(work: Path, logs: Path) -> int:
    t0 = time.monotonic()
    ok, why = _prior_hard_passed(logs)
    if not ok:
        write_stage_report(logs, stage=STAGE, status="skip", reason=why)
        return 0
    jobs = min(3, max(1, int(os.environ.get("QDI_JOBS", "2"))))
    tmp = Path(tempfile.mkdtemp(prefix="qdi-formal-"))
    try:
        ok, err = _prep_dut(work, tmp)
        if not ok:
            pts = [make_point(pid, feat, "fail", f"formal DUT preparation failed:\n{err}") for pid, feat, _ in GROUPS]
            write_stage_report(logs, stage=STAGE, status="fail", reason="formal DUT preparation failed", points=pts)
            return 0
        (tmp / "harness.sv").write_text(gen.harness_sv(), encoding="utf-8")
        (tmp / "job.sby").write_text(gen.sby_config(DEPTH, TIMEOUT), encoding="utf-8")
        res = run_pgroup([str(find_eda_tool("sby")), "-j", str(jobs), "-f", "job.sby"], cwd=tmp, timeout_sec=TIMEOUT + 60)
        log = res.stdout + res.stderr
        if (tmp / "job/logfile.txt").is_file():
            log = (tmp / "job/logfile.txt").read_text(encoding="utf-8", errors="replace") + "\n" + log
        (logs / "formal_sby.log").write_text(log, encoding="utf-8")
        for keep in ("harness.sv", "dut_prep.ys"):
            shutil.copyfile(tmp / keep, logs / f"formal_{keep}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    failed, reached, verdict = _parse(log)
    complete = verdict in ("PASS", "FAIL") and not res.timed_out
    deep_enough = reached + 1 >= MIN_DEPTH
    if verdict == "ERROR" or (not failed and not complete and not deep_enough):
        bad = f"sby verdict {verdict}, reached step {reached} (timed_out={res.timed_out}); see formal_sby.log"
        pts = [make_point(pid, feat, "fail", bad) for pid, feat, _ in GROUPS]
        write_stage_report(logs, stage=STAGE, status="fail", reason=bad, points=pts)
        return 0

    pts = []
    for pid, feat, pre in GROUPS:
        hits = sorted(f for f in failed if pre in f)
        if hits:
            pts.append(make_point(pid, feat, "fail", "counterexample for: " + ", ".join(hits)))
        else:
            span = f"bounded depth {reached + 1}/{DEPTH}" + ("" if complete else " (time-limited)")
            pts.append(make_point(pid, feat, "pass", span))
    bad = [p["id"] for p in pts if p["result"] != "pass"]
    write_stage_report(
        logs,
        stage=STAGE,
        status="fail" if bad else "pass",
        reason=f"failed: {', '.join(bad)}" if bad else "bounded asynchronous QDI safety properties hold",
        points=pts,
        metrics={"verdict": verdict, "reached_step": reached, "depth": DEPTH,
                 "elapsed_sec": round(time.monotonic() - t0, 2)},
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", type=Path, default=None)
    ap.add_argument("--logs-dir", type=Path, default=None)
    a = ap.parse_args()
    logs = (a.logs_dir or verifier_logs_dir()).resolve()
    logs.mkdir(parents=True, exist_ok=True)
    try:
        return run((a.work_dir or work_dir()).resolve(), logs)
    except Exception as exc:
        traceback.print_exc()
        write_stage_report(logs, stage=STAGE, status="error", reason=f"evaluator crash: {exc!r}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
