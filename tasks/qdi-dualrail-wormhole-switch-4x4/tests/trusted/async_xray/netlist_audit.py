"""Flattened netlist structural auditor for clockless QDI circuits (`SYN-002` & `T01`)."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

TOP = "qdi_wormhole_switch_4x4"

FORBIDDEN_SEQ_PREFIXES = (
    "$dff", "$adff", "$sdff", "$_DFF", "$_SDFF", "$ff", "$_FF", "$mem",
)
LATCH_PREFIXES = (
    "$dlatch", "$adlatch", "$sr", "$_DLATCH", "$_SR_",
)
INVERTING_CELLS = {
    "$not", "$_NOT_", "$logic_not", "$xnor", "$_XNOR_", "$_NAND_", "$_NOR_",
}


def _top_mod(doc: dict[str, Any]) -> dict[str, Any]:
    mods = doc["modules"]
    if TOP in mods:
        return mods[TOP]
    for m in mods.values():
        if m.get("attributes", {}).get("top") in (1, "00000000000000000000000000000001"):
            return m
    raise KeyError(TOP)


def audit_netlist(netlist_json: Path) -> dict[str, Any]:
    doc = json.loads(netlist_json.read_text(encoding="utf-8"))
    mod = _top_mod(doc)
    ports = mod["ports"]
    cells = mod.get("cells", {})

    violations: list[str] = []
    dualrail_violations: list[str] = []

    forbidden_cells: list[str] = []
    latch_count = 0
    comb_count = 0

    drivers: dict[int, list[tuple[str, str]]] = defaultdict(list)
    for pname, p in ports.items():
        if p["direction"] in ("input", "inout"):
            for k, b in enumerate(p["bits"]):
                if isinstance(b, int):
                    drivers[b].append(("port", f"{pname}[{k}]"))

    # Directed pure-combinational bit graph (latch Q outputs act as stage boundaries, not comb passthrough)
    comb_adj: dict[int, list[tuple[int, bool]]] = defaultdict(list)

    for cname, c in cells.items():
        ctype = str(c.get("type", ""))
        if ctype == "$scopeinfo":
            continue
        if any(ctype.startswith(pfx) for pfx in FORBIDDEN_SEQ_PREFIXES):
            forbidden_cells.append(f"{cname} ({ctype})")
            continue

        pdirs = c.get("port_directions", {})
        conns = c.get("connections", {})
        in_bits: list[int] = []
        out_bits: list[int] = []
        for pin, bits in conns.items():
            d = pdirs.get(pin, "input")
            for k, b in enumerate(bits):
                if isinstance(b, int):
                    if d in ("output", "inout"):
                        drivers[b].append(("cell", f"{cname}.{pin}[{k}]"))
                        out_bits.append(b)
                    else:
                        in_bits.append(b)

        is_latch = any(ctype.startswith(pfx) for pfx in LATCH_PREFIXES)
        if is_latch:
            latch_count += 1
        else:
            comb_count += 1
            inv = ctype in INVERTING_CELLS
            for ib in set(in_bits):
                for ob in set(out_bits):
                    comb_adj[ib].append((ob, inv))

    if forbidden_cells:
        violations.append(
            f"forbidden clocked/memory cells ({len(forbidden_cells)}): " + ", ".join(forbidden_cells[:10])
        )

    # Check multi-drivers, undriven output bits, and floating X/Z constants on outputs
    for bit, drvs in drivers.items():
        if len(drvs) > 1:
            violations.append(f"net {bit} has multiple drivers: {drvs[:4]}")

    for pname, p in ports.items():
        if p["direction"] != "output":
            continue
        for k, b in enumerate(p["bits"]):
            if b in ("x", "z", "X", "Z"):
                violations.append(f"output {pname}[{k}] is tied to `{b}`")
            elif isinstance(b, int) and len(drivers.get(b, ())) == 0:
                violations.append(f"output {pname}[{k}] (net {b}) has no driver")

    # Tarjan SCC on pure combinational graph to catch self-oscillating inverter rings
    index_counter = 0
    indices: dict[int, int] = {}
    lowlink: dict[int, int] = {}
    stack: list[int] = []
    on_stack: set[int] = set()
    comb_sccs: list[list[int]] = []

    all_nodes = sorted(set(comb_adj.keys()) | {v for outs in comb_adj.values() for v, _ in outs})

    for root in all_nodes:
        if root in indices:
            continue
        call_stack: list[tuple[int, int]] = [(root, 0)]
        indices[root] = lowlink[root] = index_counter
        index_counter += 1
        stack.append(root)
        on_stack.add(root)

        while call_stack:
            u, idx = call_stack[-1]
            nbrs = comb_adj.get(u, [])
            if idx < len(nbrs):
                call_stack[-1] = (u, idx + 1)
                v, _ = nbrs[idx]
                if v not in indices:
                    indices[v] = lowlink[v] = index_counter
                    index_counter += 1
                    stack.append(v)
                    on_stack.add(v)
                    call_stack.append((v, 0))
                elif v in on_stack:
                    if indices[v] < lowlink[u]:
                        lowlink[u] = indices[v]
            else:
                call_stack.pop()
                if call_stack:
                    parent = call_stack[-1][0]
                    if lowlink[u] < lowlink[parent]:
                        lowlink[parent] = lowlink[u]
                if lowlink[u] == indices[u]:
                    comp: list[int] = []
                    while True:
                        w = stack.pop()
                        on_stack.remove(w)
                        comp.append(w)
                        if w == u:
                            break
                    has_self = any(v == u for v, _ in comb_adj.get(u, []))
                    if len(comp) > 1 or has_self:
                        comb_sccs.append(comp)

    # Check each combinational SCC for odd-inversion (negative-gain oscillating) loops via 2-coloring
    osc_sccs = 0
    for comp in comb_sccs:
        comp_set = set(comp)
        color: dict[int, int] = {}
        odd_cycle = False
        for start in comp:
            if start in color:
                continue
            color[start] = 0
            q = [start]
            while q and not odd_cycle:
                u = q.pop()
                for v, inv in comb_adj.get(u, []):
                    if v not in comp_set:
                        continue
                    want = color[u] ^ (1 if inv else 0)
                    if v not in color:
                        color[v] = want
                        q.append(v)
                    elif color[v] != want:
                        odd_cycle = True
                        break
            if odd_cycle:
                break
        if odd_cycle:
            osc_sccs += 1
            violations.append(f"oscillating odd-inversion combinational feedback ring on nets {comp[:8]}")

    if latch_count == 0 and len(comb_sccs) == 0:
        violations.append("design contains zero asynchronous state-holding elements (pure combinational wire/const)")

    # Dual-rail structural sanity on m_flit and err_flit
    for t_port, f_port in (("m_flit_t", "m_flit_f"), ("err_flit_t", "err_flit_f")):
        t_bits = ports[t_port]["bits"]
        f_bits = ports[f_port]["bits"]
        for k, (tb, fb) in enumerate(zip(t_bits, f_bits)):
            if tb == fb and tb != "0":
                dualrail_violations.append(f"{t_port}[{k}] and {f_port}[{k}] shorted to identical net/const `{tb}`")
            if tb == "1" and fb == "1":
                dualrail_violations.append(f"{t_port}[{k}] and {f_port}[{k}] tied to illegal codeword 2'b11")

    return {
        "violations": violations,
        "dualrail_violations": dualrail_violations,
        "latch_cells": latch_count,
        "comb_cells": comb_count,
        "comb_sccs": len(comb_sccs),
        "osc_sccs": osc_sccs,
    }
