"""Yosys elaboration gates: multi-config elaboration, interface match, latch/loop/driver checks, T01 output structure."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from common.eda import find_eda_tool, run_pgroup
from common.filelist import ValidatedSubmission

TOP = 'axi4_async_burst_bridge'
ALLOW_LATCHES = False
YOSYS_TIMEOUT_SEC = 240.0
CONFIGS: dict[str, dict[str, str]] = {'default': {'ADDR_W': '24', 'DATA_W': '32', 'ID_W': '3', 'FIFO_DEPTH': '8'}, 'wide64_id4': {'ADDR_W': '32', 'DATA_W': '64', 'ID_W': '4', 'FIFO_DEPTH': '16'}, 'compact16': {'ADDR_W': '16', 'DATA_W': '16', 'ID_W': '2', 'FIFO_DEPTH': '8'}}
CLOCK_PORTS: dict[str, tuple[str, int]] = {'s_clk': ('S_CLK', 1), 'm_clk': ('M_CLK', 1), 'cfg_clk': ('CFG_CLK', 1)}
RESET_PORTS: tuple[str, ...] = ('s_rst_n', 'm_rst_n', 'cfg_rst_n')
PORT_DOMAINS: dict[str, tuple[str, int]] = {'s_clk': ('S_CLK', 1), 's_rst_n': ('S_CLK', 1), 'm_clk': ('M_CLK', 1), 'm_rst_n': ('M_CLK', 1), 'cfg_clk': ('CFG_CLK', 1), 'cfg_rst_n': ('CFG_CLK', 1), 's_awvalid': ('S_CLK', 1), 's_awready': ('S_CLK', 1), 's_awid': ('S_CLK', 1), 's_awaddr': ('S_CLK', 1), 's_awlen': ('S_CLK', 1), 's_awsize': ('S_CLK', 1), 's_awburst': ('S_CLK', 1), 's_wvalid': ('S_CLK', 1), 's_wready': ('S_CLK', 1), 's_wdata': ('S_CLK', 1), 's_wstrb': ('S_CLK', 1), 's_wlast': ('S_CLK', 1), 's_bvalid': ('S_CLK', 1), 's_bready': ('S_CLK', 1), 's_bid': ('S_CLK', 1), 's_bresp': ('S_CLK', 1), 's_arvalid': ('S_CLK', 1), 's_arready': ('S_CLK', 1), 's_arid': ('S_CLK', 1), 's_araddr': ('S_CLK', 1), 's_arlen': ('S_CLK', 1), 's_arsize': ('S_CLK', 1), 's_arburst': ('S_CLK', 1), 's_rvalid': ('S_CLK', 1), 's_rready': ('S_CLK', 1), 's_rid': ('S_CLK', 1), 's_rdata': ('S_CLK', 1), 's_rresp': ('S_CLK', 1), 's_rlast': ('S_CLK', 1), 'm_awvalid': ('M_CLK', 1), 'm_awready': ('M_CLK', 1), 'm_awid': ('M_CLK', 1), 'm_awaddr': ('M_CLK', 1), 'm_awlen': ('M_CLK', 1), 'm_awsize': ('M_CLK', 1), 'm_awburst': ('M_CLK', 1), 'm_wvalid': ('M_CLK', 1), 'm_wready': ('M_CLK', 1), 'm_wdata': ('M_CLK', 1), 'm_wstrb': ('M_CLK', 1), 'm_wlast': ('M_CLK', 1), 'm_bvalid': ('M_CLK', 1), 'm_bready': ('M_CLK', 1), 'm_bid': ('M_CLK', 1), 'm_bresp': ('M_CLK', 1), 'm_arvalid': ('M_CLK', 1), 'm_arready': ('M_CLK', 1), 'm_arid': ('M_CLK', 1), 'm_araddr': ('M_CLK', 1), 'm_arlen': ('M_CLK', 1), 'm_arsize': ('M_CLK', 1), 'm_arburst': ('M_CLK', 1), 'm_rvalid': ('M_CLK', 1), 'm_rready': ('M_CLK', 1), 'm_rid': ('M_CLK', 1), 'm_rdata': ('M_CLK', 1), 'm_rresp': ('M_CLK', 1), 'm_rlast': ('M_CLK', 1), 'cfg_quiesce_req': ('CFG_CLK', 1), 'cfg_stat_clr': ('CFG_CLK', 1), 'stat_quiesced': ('CFG_CLK', 1), 'stat_busy': ('CFG_CLK', 1), 'stat_wr_done_pulse': ('CFG_CLK', 1), 'stat_rd_done_pulse': ('CFG_CLK', 1), 'stat_err_resp_pulse': ('CFG_CLK', 1), 'stat_wr_cnt': ('CFG_CLK', 1), 'stat_rd_cnt': ('CFG_CLK', 1), 'stat_err_cnt': ('CFG_CLK', 1)}
OUTPUTS: tuple[str, ...] = ('s_awready', 's_wready', 's_bvalid', 's_bid', 's_bresp', 's_arready', 's_rvalid', 's_rid', 's_rdata', 's_rresp', 's_rlast', 'm_awvalid', 'm_awid', 'm_awaddr', 'm_awlen', 'm_awsize', 'm_awburst', 'm_wvalid', 'm_wdata', 'm_wstrb', 'm_wlast', 'm_bready', 'm_arvalid', 'm_arid', 'm_araddr', 'm_arlen', 'm_arsize', 'm_arburst', 'm_rready', 'stat_quiesced', 'stat_busy', 'stat_wr_done_pulse', 'stat_rd_done_pulse', 'stat_err_resp_pulse', 'stat_wr_cnt', 'stat_rd_cnt', 'stat_err_cnt')

LATCH_SEL = "t:$dlatch t:$adlatch t:$dlatchsr t:$sr t:$_DLATCH* t:$_SR_* t:$_FF_ t:$ff"

FF_PINS: dict[str, dict[str, str]] = {
    "$dff": {}, "$dffe": {"en": "EN"}, "$adff": {"arst": "ARST"}, "$adffe": {"arst": "ARST", "en": "EN"},
    "$sdff": {"srst": "SRST"}, "$sdffe": {"srst": "SRST", "en": "EN"}, "$sdffce": {"srst": "SRST", "en": "EN"},
    "$dffsr": {"arst": "CLR", "aset": "SET"}, "$dffsre": {"arst": "CLR", "aset": "SET", "en": "EN"},
    "$aldff": {"aload": "ALOAD", "ad": "AD"}, "$aldffe": {"aload": "ALOAD", "ad": "AD", "en": "EN"},
}
FINE_FF_RE = re.compile(r"^\$_(S?DFFS?R?E?|ALDFFE?|DFFE)_([PN])")
BITWISE = {"$and", "$or", "$xor", "$xnor", "$not", "$pos", "$buf", "$neg"}
TRANSPARENT = {"$pos", "$buf"}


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


def _pint(v: Any) -> int:
    if isinstance(v, int):
        return v
    s = str(v)
    return int(s, 2) if s and set(s) <= {"0", "1"} else 0


def _port_domain(name: str, bit_pos: int, width: int) -> str | None:
    spec = PORT_DOMAINS.get(name)
    if spec is None:
        return None
    prefix, lanes = spec
    if lanes <= 1:
        return prefix
    lane_w = max(1, width // lanes)
    lane = min(lanes - 1, bit_pos // lane_w)
    return f"{prefix}{lane}"


def _chparam_lines(cfg: dict[str, str], top: str = TOP) -> list[str]:
    settings = " ".join(f"-set {k} {v}" for k, v in cfg.items())
    return [f"chparam {settings} {top}"] if cfg else []


def _run_script(script: str, out_dir: Path, tag: str) -> tuple[bool, str, str]:
    ys = out_dir / f"elab_{tag}.ys"
    ys.write_text(script, encoding="utf-8")
    res = run_pgroup(
        [str(find_eda_tool("yosys")), "-q", "-l", str(out_dir / f"elab_{tag}.log"), "-s", str(ys)],
        cwd=out_dir,
        timeout_sec=YOSYS_TIMEOUT_SEC,
    )
    log_path = out_dir / f"elab_{tag}.log"
    log = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else res.stdout + res.stderr
    marks = re.findall(r"STEP_MARK (\w+)", log)
    step = marks[-1] if marks else "read"
    if res.timed_out:
        return False, step, "yosys timeout"
    tail = "\n".join([ln for ln in log.splitlines() if "ERROR" in ln or "Warning" in ln][-15:])
    return res.returncode == 0, step, tail or (res.stderr[-1500:])


def elaborate(sub: ValidatedSubmission, cfg_name: str, out_dir: Path) -> ElabResult:
    cfg = CONFIGS[cfg_name]
    incs = " ".join(f"-I{_q(d)}" for d in sub.include_dirs)
    files = " ".join(_q(f) for f in sub.source_files)
    ports_json = out_dir / f"ports_{cfg_name}.json"
    lines = [
        "log STEP_MARK read", f"read_verilog -sv -defer {incs} {files}",
        "log STEP_MARK hierarchy", *_chparam_lines(cfg), f"hierarchy -check -top {TOP}",
        "log STEP_MARK proc", "proc", "opt_clean", f"write_json {_q(ports_json)}",
        "log STEP_MARK check", "check -assert",
        "log STEP_MARK flatten", "flatten", "opt_clean",
    ]
    if not ALLOW_LATCHES:
        lines.extend([
            "log STEP_MARK scc", "scc -expect 0",
            "log STEP_MARK latch", f"select -assert-none {LATCH_SEL}",
            "select -assert-none a:init",
        ])
    else:
        lines.extend(["log STEP_MARK latch", "select -assert-none a:init"])

    netlist = None
    if cfg_name == "default":
        netlist = out_dir / "work_netlist_default.json"
        lines += ["log STEP_MARK json", "memory -nomap", "opt_dff", "opt_clean", f"write_json {_q(netlist)}"]
    lines.append("log STEP_MARK done")
    ok, step, tail = _run_script("\n".join(lines) + "\n", out_dir, cfg_name)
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
    lines = [
        f"read_verilog -sv -defer {_q(ref_sv)}",
        *_chparam_lines(CONFIGS[cfg_name]),
        f"hierarchy -check -top {TOP}",
        "proc",
        f"write_json {_q(dst)}",
    ]
    ok, _, tail = _run_script("\n".join(lines) + "\n", out_dir, f"ref_{cfg_name}")
    if not ok:
        raise RuntimeError(f"trusted interface_ref.sv failed to elaborate: {tail}")
    return dst


def _top(json_path: Path) -> dict[str, Any]:
    mods = json.loads(json_path.read_text(encoding="utf-8"))["modules"]
    for name, m in mods.items():
        if name == TOP or m.get("attributes", {}).get("top") in (1, "00000000000000000000000000000001"):
            return m
    raise KeyError(TOP)


def _pval(v: Any) -> int | str:
    s = str(v)
    return int(s, 2) if s and set(s) <= {"0", "1"} else s


def compare_interface(cand_json: Path, ref_json: Path, with_params: bool) -> list[str]:
    cand, ref = _top(cand_json), _top(ref_json)
    errs: list[str] = []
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


class _SimpleNetlist:
    """Self-contained flattened Yosys JSON netlist cone analyzer for T01 output checks."""

    def __init__(self, json_path: Path, top: str) -> None:
        mod = _top(json_path)
        self.cells: dict[str, dict[str, Any]] = mod["cells"]
        self.ports: dict[str, dict[str, Any]] = mod["ports"]
        self.driver: dict[int, tuple[str, str, str, int]] = {}
        self.clock_bits: dict[int, str] = {}
        self.src_domain: dict[tuple, str | None] = {}
        self.seq: dict[str, dict[str, Any]] = {}
        self._memo: dict[int, frozenset] = {}
        self._index()

    def _index(self) -> None:
        for pname, p in self.ports.items():
            w = len(p["bits"])
            for pos, b in enumerate(p["bits"]):
                if not isinstance(b, int):
                    continue
                if p["direction"] == "input":
                    self.driver[b] = ("port", pname, "", pos)
                    if pname in CLOCK_PORTS:
                        prefix, lanes = CLOCK_PORTS[pname]
                        self.clock_bits[b] = prefix if lanes <= 1 else f"{prefix}{pos}"
                    else:
                        self.src_domain[("in", pname, pos)] = _port_domain(pname, pos, w)
        for cname, c in self.cells.items():
            dirs = c.get("port_directions", {})
            for pin, bits in c["connections"].items():
                for idx, b in enumerate(bits):
                    if not isinstance(b, int):
                        continue
                    if dirs.get(pin) == "output":
                        self.driver[b] = ("cell", cname, pin, idx)
        for cname, c in self.cells.items():
            self._classify_seq(cname, c)

    def _clk_domain(self, bits: list, pol: int) -> str | None:
        if len(bits) != 1 or not isinstance(bits[0], int) or pol != 1:
            return None
        return self.clock_bits.get(bits[0])

    def _classify_seq(self, cname: str, c: dict[str, Any]) -> None:
        t, conn, prm = c["type"], c["connections"], c.get("parameters", {})
        if t in FF_PINS:
            dom = self._clk_domain(conn["CLK"], _pint(prm.get("CLK_POLARITY", 1)))
            self.src_domain[("ff", cname)] = dom
            self.seq[cname] = {"mem": False, "domain": dom}
        elif FINE_FF_RE.match(t):
            pol = 1 if FINE_FF_RE.match(t).group(2) == "P" else 0  # type: ignore[union-attr]
            dom = self._clk_domain(conn["C"], pol)
            self.src_domain[("ff", cname)] = dom
            self.seq[cname] = {"mem": False, "domain": dom}
        elif t in ("$mem_v2", "$mem"):
            nwr, nrd = _pint(prm["WR_PORTS"]), _pint(prm["RD_PORTS"])
            wclk_en, wpol = str(prm.get("WR_CLK_ENABLE", "")), str(prm.get("WR_CLK_POLARITY", ""))
            doms = set()
            for p_idx in range(nwr):
                if wclk_en[::-1][p_idx:p_idx + 1] == "1":
                    doms.add(self._clk_domain([conn["WR_CLK"][p_idx]], int(wpol[::-1][p_idx])))
            dom = doms.pop() if len(doms) == 1 else None
            self.src_domain[("mem", cname)] = dom
            self.seq[cname] = {"mem": True, "domain": dom}
            width = _pint(prm["WIDTH"])
            rclk_en, rpol = str(prm.get("RD_CLK_ENABLE", "")), str(prm.get("RD_CLK_POLARITY", ""))
            for p_idx in range(nrd):
                if rclk_en[::-1][p_idx:p_idx + 1] == "1":
                    rname = f"{cname}#rd{p_idx}"
                    rdom = self._clk_domain([conn["RD_CLK"][p_idx]], int(rpol[::-1][p_idx]))
                    self.src_domain[("ff", rname)] = rdom
                    self.seq[rname] = {"mem": False, "domain": rdom}
                    for b in conn["RD_DATA"][p_idx * width:(p_idx + 1) * width]:
                        if isinstance(b, int):
                            self.driver[b] = ("seq", rname, "Q", 0)

    def _deps(self, b: int) -> list[tuple[str, Any]]:
        drv = self.driver.get(b)
        if drv is None:
            return []
        kind, name, pin, idx = drv
        if kind == "port":
            return [("src", ("in", name, idx))]
        if kind == "seq" or (name in self.seq and not self.seq[name].get("mem")):
            return [("src", ("ff", name))]
        c = self.cells[name]
        t, conn = c["type"], c["connections"]
        if t in ("$mem_v2", "$mem"):
            prm = c["parameters"]
            width, abits = _pint(prm["WIDTH"]), _pint(prm["ABITS"])
            p_idx = idx // max(1, width)
            return [("src", ("mem", name))] + [("bit", a) for a in conn["RD_ADDR"][p_idx * abits:(p_idx + 1) * abits]]
        dirs = c.get("port_directions", {})
        ins = {k: v for k, v in conn.items() if dirs.get(k) != "output"}
        out_w = len(conn[pin])
        if t == "$mux":
            return [("bit", conn["A"][idx]), ("bit", conn["B"][idx])] + [("bit", s) for s in conn["S"]]
        if t == "$pmux":
            nb = len(conn["S"])
            return (
                [("bit", conn["A"][idx])]
                + [("bit", conn["B"][idx + n * out_w]) for n in range(nb)]
                + [("bit", s) for s in conn["S"]]
            )
        if t == "$bmux":
            na = len(conn["A"]) // max(1, out_w)
            return [("bit", conn["A"][idx + n * out_w]) for n in range(na)] + [("bit", s) for s in conn["S"]]
        if t == "$demux":
            return [("bit", conn["A"][idx % max(1, len(conn["A"]))])] + [("bit", s) for s in conn["S"]]
        if t in ("$shiftx", "$shift"):
            return [("bit", a) for a in conn["A"]] + [("bit", s) for s in conn["B"]]
        if t in BITWISE and all(len(v) == out_w for v in ins.values()):
            return [("bit", v[idx]) for v in ins.values()]
        return [("bit", x) for v in ins.values() for x in v]

    def cone_all(self, bits: list) -> set:
        out: set = set()
        for root in bits:
            if not isinstance(root, int):
                continue
            if root not in self._memo:
                stack: list[tuple[int, bool]] = [(root, False)]
                onstack: set[int] = set()
                while stack:
                    b, expanded = stack.pop()
                    if b in self._memo:
                        continue
                    deps = self._deps(b)
                    if not expanded:
                        if b in onstack:
                            continue
                        onstack.add(b)
                        stack.append((b, True))
                        stack.extend(
                            (x, False)
                            for k, x in deps
                            if k == "bit" and isinstance(x, int) and x not in self._memo
                        )
                        continue
                    acc: set = set()
                    for k, x in deps:
                        if k == "src":
                            acc.add(x)
                        elif isinstance(x, int):
                            acc |= self._memo.get(x, frozenset())
                    self._memo[b] = frozenset(acc)
                    onstack.discard(b)
            out |= self._memo.get(root, frozenset())
        return out


def t01_violations(netlist_json: Path) -> list[str]:
    """Each output may depend only on local register state and optional local reset gating."""
    if ALLOW_LATCHES:
        return []
    nl = _SimpleNetlist(netlist_json, TOP)
    rst_set = set(RESET_PORTS)
    errs: list[str] = []
    for pname in OUTPUTS:
        if pname not in nl.ports:
            errs.append(f"missing output {pname}")
            continue
        bits = nl.ports[pname]["bits"]
        w = len(bits)
        for k, b in enumerate(bits):
            if not isinstance(b, int):
                continue
            dom = _port_domain(pname, k, w)
            bad: set[str] = set()
            for src in nl.cone_all([b]):
                if src[0] == "in":
                    if not (src[1] in rst_set and nl.src_domain.get(src) == dom):
                        bad.add(f"input {src[1]} bit {src[2]}")
                elif src[0] == "mem":
                    bad.add(f"memory {src[1]} read combinationally")
                elif nl.src_domain.get(src) != dom:
                    bad.add(f"register {src[1]} of domain {nl.src_domain.get(src)}")
            if bad:
                errs.append(f"{pname}[{k}] ({dom}) not a registered {dom} output: " + ", ".join(sorted(bad)[:4]))
            if len(errs) >= 40:
                return errs
    return errs
