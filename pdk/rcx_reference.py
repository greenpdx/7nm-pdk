"""The reference OpenRCX's rules are made from: the capacitance and resistance
of each of its calibration patterns, from a 2D field solver.

OpenRCX makes its rules from wire patterns it draws itself (`bench_wires`)
and a SPEF saying what each pattern's wires really have (`bench_read_spef`,
then `write_rules`). A foundry gives that SPEF from its sign-off extractor;
here it comes from Laplace's equation on each pattern's cross-section.

    python3 rcx_reference.py <stack.json> <patterns.def> <reference.spef> [--jobs N]

stack.json: {"eps": relative permittivity of the dielectric,
             "layers": {"M1": {"z": bottom, "t": thickness, "w": width (nm),
                               "rsq": ohms per square}, ...}}

A pattern is up to five parallel wires of one metal (the third is the one
measured) at two spacings, over one layer, under another, or both; or a
wire with one of a higher metal beside it (the diagonal patterns). The
layer over or under is drawn as wires across, a pitch apart: here it is a
solid plate at that layer's height, and the substrate a plate at 0. So a
wire's capacitance to a crossing layer is that to a plate: the most it
can be.
"""

import argparse
import json
import re
from collections import OrderedDict
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla

EPS0 = 8.8541878128e-12  # F/m


def lines(edges, step, far):
    """Grid lines through every edge: `step` apart near an edge, growing
    to `far` away from them."""
    edges = sorted(set(edges))
    out = [edges[0]]
    for a, b in zip(edges, edges[1:]):
        # Steps from each end, each 1.3 times the last, meeting in the middle.
        half, at, h, side = (b - a) / 2, 0.0, step, []
        while at + h < half:
            at += h
            side.append(at)
            h = min(h * 1.3, far)
        if side and half - side[-1] < 0.5 * step:
            side.pop()
        out += [a + s for s in side] + [a + half] + [b - s for s in reversed(side)] + [b]
    return np.array(out)


def matrix(boxes, z_low, z_high, step):
    """The capacitance matrix (F/m, in vacuum) of conductors, each a box
    (x0, x1, z0, z1) in nm, over a grounded plate at z_low and under one at
    z_high (None: open above). Finite volumes on a grid through the boxes'
    edges; no flux through the sides, set well away."""
    x0, x1 = min(b[0] for b in boxes), max(b[1] for b in boxes)
    top = max(b[3] for b in boxes)
    reach = max(top - z_low, 4 * step)
    margin = 4 * reach
    open_top = z_high is None
    z_end = top + margin if open_top else z_high
    far = max(step, reach / 6)
    xs = lines([x0 - margin, x1 + margin] + [v for b in boxes for v in b[:2]], step, far)
    zs = lines([z_low, z_end] + [v for b in boxes for v in b[2:]], step, far)
    nx, nz = len(xs), len(zs)
    idx = np.arange(nx * nz).reshape(nx, nz)
    # Each node's share of the grid, across and up: half the steps either side.
    dx, dz = np.diff(xs), np.diff(zs)
    wx = np.r_[dx[0], dx[:-1] + dx[1:], dx[-1]] / 2
    wz = np.r_[dz[0], dz[:-1] + dz[1:], dz[-1]] / 2
    a = np.r_[idx[:-1, :].ravel(), idx[:, :-1].ravel()]
    b = np.r_[idx[1:, :].ravel(), idx[:, 1:].ravel()]
    g = np.r_[(wz[None, :] / dx[:, None]).ravel(), (wx[:, None] / dz[None, :]).ravel()]
    n = nx * nz
    lap = sp.coo_matrix((np.r_[g, g, -g, -g], (np.r_[a, b, a, b], np.r_[b, a, a, b])), shape=(n, n)).tocsr()
    fixed = np.full((nx, nz), -1)
    fixed[:, 0] = len(boxes)  # the plate below, and above: ground
    if not open_top:
        fixed[:, -1] = len(boxes)
    tol = 1e-6
    for c, (bx0, bx1, bz0, bz1) in enumerate(boxes):
        inside = ((xs >= bx0 - tol) & (xs <= bx1 + tol))[:, None] & ((zs >= bz0 - tol) & (zs <= bz1 + tol))[None, :]
        fixed[inside] = c
    fx = fixed.ravel()
    free = fx < 0
    lu = spla.splu(lap[free][:, free].tocsc())
    coupled = lap[free][:, ~free]
    out = np.zeros((len(boxes), len(boxes)))
    for c in range(len(boxes)):
        v = (fx == c).astype(float)
        phi = v.copy()
        phi[free] = lu.solve(-coupled @ v[~free])
        flux = g * (phi[a] - phi[b])
        for d in range(len(boxes)):
            out[d, c] = flux[(fx[a] == d) & free[b]].sum() - flux[(fx[b] == d) & free[a]].sum()
    return out * EPS0


def read_def(path):
    """The patterns' wires: {net: (layer, x0, y0, x1, y1)} in nm."""
    text = open(path).read()
    dbu = int(re.search(r"UNITS DISTANCE MICRONS (\d+)", text).group(1))
    nets = OrderedDict()
    wire = re.compile(r"- (\S+) [^\n]*\n\s*\+ ROUTED (\S+) \( (-?\d+) (-?\d+)(?: \d+)? \) \( (\S+) (\S+)(?: \d+)? \)")
    for name, layer, x0, y0, x1, y1 in wire.findall(text[text.index("\nNETS "):]):
        x0, y0 = int(x0), int(y0)
        x1, y1 = x0 if x1 == "*" else int(x1), y0 if y1 == "*" else int(y1)
        nets[name] = (layer, *(v * 1000 / dbu for v in (x0, y0, x1, y1)))
    return nets


def patterns(nets):
    """The wires by pattern: {pattern: [(net, layer, place across, length)]},
    without the wires of the layers over and under (their nets are named
    `..._cntxM<n>_<i>`), which are returned apart."""
    found, context = OrderedDict(), []
    for name, (layer, x0, y0, x1, y1) in nets.items():
        pattern = name.rsplit("_", 1)[0]
        if "_cntx" in pattern:
            context.append(name)
            continue
        across, length = (y0, abs(x1 - x0)) if y0 == y1 else (x0, abs(y1 - y0))
        found.setdefault(pattern, []).append((name, layer, across, length))
    return found, context


def planes(pattern, stack):
    """The plates under and over a pattern, from its name: `M3oM1uM5` is
    M3 over M1 under M5; M0 is the substrate; `uu` a diagonal pattern,
    with nothing over it."""
    layers = stack["layers"]
    told = pattern.split("_")[1]
    under = re.search(r"o(M\d+)", told)
    over = re.search(r"(?<!u)u(M\d+)", told)
    low = 0.0
    if under and under.group(1) != "M0":
        low = layers[under.group(1)]["z"] + layers[under.group(1)]["t"]
    high = layers[over.group(1)]["z"] if over and "uu" not in told else None
    return low, high


def solve(job):
    """One pattern's wires: each one's capacitance to ground and to each
    of the others (F), and its resistance (ohms)."""
    pattern, wires, stack = job
    layers = stack["layers"]
    low, high = planes(pattern, stack)
    boxes = []
    for _, layer, across, _ in wires:
        m = layers[layer]
        boxes.append((across - m["w"] / 2, across + m["w"] / 2, m["z"], m["z"] + m["t"]))
    gaps = [b[2] - low for b in boxes] + ([high - b[3] for b in boxes] if high is not None else [])
    ordered = sorted(boxes)
    gaps += [r[0] - l[1] for l, r in zip(ordered, ordered[1:]) if r[0] - l[1] > 0]
    small = min(gaps + [m for b in boxes for m in (b[1] - b[0], b[3] - b[2])])
    c = matrix(boxes, low, high, small / 6) * stack["eps"]
    out = []
    for i, (name, layer, _, length) in enumerate(wires):
        metres = length * 1e-9
        couple = {wires[j][0]: -c[j, i] * metres for j in range(len(wires)) if j != i}
        ground = c[:, i].sum() * metres
        m = layers[layer]
        out.append((name, ground, couple, m["rsq"] * length / m["w"]))
    return out


def spef(results, context, design="blk"):
    """The SPEF OpenRCX reads back: capacitance in fF, resistance in ohms.
    A wire's two ends are its net's pins, `<net>` and `<net>_BL`; half its
    capacitance to ground is put at each, its couplings at the first. The
    wires of the layers over and under are ground here: they get no
    capacitance of their own."""
    out = [
        '*SPEF "IEEE 1481-1998"', f'*DESIGN "{design}"', '*DATE "-"', '*VENDOR "-"', '*PROGRAM "rcx_reference.py"',
        '*VERSION "1"', '*DESIGN_FLOW "PIN_CAP NONE" "NAME_SCOPE LOCAL"', "*DIVIDER /", "*DELIMITER :",
        "*BUS_DELIMITER [ ]", "*T_UNIT 1 NS", "*C_UNIT 1 FF", "*R_UNIT 1 OHM", "*L_UNIT 1 HENRY", "",
    ]
    names = [name for name, *_ in results] + context
    out += ["*PORTS", ""] + [f"{n} O\n{n}_BL I" for n in names] + [""]
    for name, ground, couple, ohms in results:
        total = (ground + sum(couple.values())) * 1e15
        out += [f"*D_NET {name} {total:.6g}", "*CONN", f"*P {name} O", f"*P {name}_BL I", "*CAP"]
        out += [f"1 {name} {ground * 0.5e15:.6g}", f"2 {name}_BL {ground * 0.5e15:.6g}"]
        out += [f"{k} {name} {other} {cap * 1e15:.6g}" for k, (other, cap) in enumerate(couple.items(), 3)]
        out += ["*RES", f"1 {name} {name}_BL {ohms:.6g}", "*END", ""]
    for name in context:
        out += [f"*D_NET {name} 0", "*CONN", f"*P {name} O", f"*P {name}_BL I", "*END", ""]
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("stack")
    parser.add_argument("patterns")
    parser.add_argument("spef")
    parser.add_argument("--jobs", type=int, default=8)
    args = parser.parse_args()
    stack = json.load(open(args.stack))
    found, context = patterns(read_def(args.patterns))
    jobs = [(pattern, wires, stack) for pattern, wires in found.items()]
    with ProcessPoolExecutor(args.jobs) as pool:
        results = [wire for solved in pool.map(solve, jobs, chunksize=8) for wire in solved]
    open(args.spef, "w").write(spef(results, context))
    print(f"{len(jobs)} patterns, {len(results)} wires: {args.spef}")


if __name__ == "__main__":
    main()
