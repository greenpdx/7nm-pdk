"""A row of logic drawn from its transistors: placed, and its nets given their tracks, by rule.

    row(name, columns, pins) -> a Block (sram/block.py), checked like any other

columns: [(p, n)], a PMOS and an NMOS under one gate column, each (net one side, gate, net other
side, sheet width nm) or None. They are placed in the order given. Up the row:

    VDD's rail
    tracks for the gates of PMOS whose column's NMOS has another gate net (a transmission gate's)
    the PMOS strip
    the tracks of the nets, as many as the row needs
    the NMOS strip
    tracks for the gates of NMOS in such columns
    VSS's rail

Placing. A column is put next to the last one, turned over if that helps, when the nets on the
LI between them are the same on both strips; otherwise a gate pitch is left free. A transistor
wider than a strip may be is drawn as several, side by side.

Tracks. A net's M1 runs from its first contact to its last. Its track is found the way a
channel is routed: where an LI column has a PMOS's net over an NMOS's, the PMOS's net must have
the higher track; among the nets free to be placed, those that do not overlap share a track,
the leftmost first. A net with a single place on one strip (the node between two transistors in
series) gets no track and no contact. A net with M1 in more than one of the three groups of
tracks has them joined by M2 up a gate column of its own; every pin has such a column too
(Block.access), which is where the macro's M2 meets it.

What this cannot draw is said, not drawn wrong: two nets that must each be above the other.
"""
import math

from . import cell as C
from .block import Block, gx, lx, PAD, ty, MP, MW, EXT

SUPPLY = ("VDD", "VSS")
MAX_P, MAX_N = 96.0, 64.0       # a strip's sheet width at most; wider transistors are drawn as fingers
LI_CLEAR = MW / 2 + MW          # a track's centre from the strip an LI of another net ends on


def fingers(columns, max_p=MAX_P, max_n=MAX_N):
    out = []
    for p, n in columns:
        kp = math.ceil(p[3] / max_p) if p else 0
        kn = math.ceil(n[3] / max_n) if n else 0
        for i in range(max(kp, kn, 1)):
            out.append(((p[0], p[1], p[2], p[3] / kp) if i < kp else None, (n[0], n[1], n[2], n[3] / kn) if i < kn else None))
    return out


def place(columns):
    """The columns in their slots: [(p, n) or None for a gate pitch left free]."""
    flip = lambda d: d and (d[2], d[1], d[0], d[3])      # noqa: E731
    fits = lambda a, b: a is None or b is None or a[2] == b[0]      # noqa: E731
    out, prev = [], None
    for k, (p, n) in enumerate(columns):
        ways = [(p, n), (flip(p), flip(n))]
        nxt = columns[k + 1] if k + 1 < len(columns) else None

        def then(way):      # the next column could follow this one
            return nxt is not None and any(fits(way[0], a) and fits(way[1], b) for a, b in (nxt, (flip(nxt[0]), flip(nxt[1]))))

        good = [w for w in ways if prev is None or (fits(prev[0], w[0]) and fits(prev[1], w[1]))]
        if not good:
            out.append(None)
            good = ways
        way = next((w for w in good if then(w)), good[0])
        out.append(way)
        prev = way
    return out


def pack(spans, above=None):
    """Tracks for wires, the top one 0: {wire: track}, and how many. spans: {wire: (x0, x1)};
    above: {wire: {(a wire that must be higher, by how many tracks)}}."""
    above = above or {}
    level, left, t = {}, set(spans), 0
    while left:
        ready = sorted((n for n in left if all(a in level and t - level[a] >= d for a, d in above.get(n, ()))), key=lambda n: spans[n])
        if not ready and not any(all(a in level for a, _ in above.get(n, ())) for n in left):
            raise ValueError(f"nets that must each be above another: {sorted(left)[:8]}")
        end = None
        for n in ready:
            if end is None or spans[n][0] >= end + MW:
                level[n] = t
                end = spans[n][1]
                left.discard(n)
        t += 1
    return level, t


def row(name, columns, pins, max_p=MAX_P, max_n=MAX_N):
    slots = place(fingers(columns, max_p, max_n))
    cols = range(len(slots))
    li_p, li_n = {}, {}             # LI column: net
    where = {}                      # net: {zone: [x]}; zone "m" between the strips, "p" over the PMOS's, "n" under the NMOS's
    split = set()
    for k, slot in enumerate(slots):
        if slot is None:
            continue
        p, n = slot
        if p and n and p[1] != n[1]:
            assert p[1] not in SUPPLY and n[1] not in SUPPLY, f"{name}: column {k}'s two gates, {p[1]} and {n[1]}: one is a supply"
            split.add(k)
        for dev, li, s in ((p, li_p, "p"), (n, li_n, "n")):
            if dev is None:
                continue
            a, g, b, w = dev
            for col, net in ((k, a), (k + 1, b)):
                assert li.get(col, net) == net, f"{name}: two nets on LI {col}"
                li[col] = net
                where.setdefault(net, {}).setdefault("m", set()).add(lx(col) + (0.001 if s == "p" else 0.002))
            where.setdefault(g, {}).setdefault(s if k in split else "m", set()).add(gx(k))
    wires = {}                      # (net, zone): [x]
    for net, zones in where.items():
        if net in SUPPLY or (sum(len(v) for v in zones.values()) < 2 and net not in pins):
            continue
        for zone, xs in zones.items():
            wires[(net, zone)] = sorted({round(x) if abs(x - round(x)) < 0.01 else x for x in xs})
    # a net with wires in more than one zone, and every pin: a gate column of its own, for M2
    used, jumps, access = set(), {}, {}
    for net in sorted({n for n, _ in wires}):
        mine = [w for w in wires if w[0] == net]
        if len(mine) < 2 and net not in pins:
            continue
        cost = lambda k: sum(max(0, min(wires[w]) - gx(k), gx(k) - max(wires[w])) for w in mine)      # noqa: E731
        k = min((k for k in cols if k not in used), key=lambda k: (cost(k), k))
        used.add(k)
        access[net] = k
        for w in mine:
            wires[w] = sorted(set(wires[w]) | {gx(k)})
        if len(mine) > 1:
            jumps[net] = k
    span = {w: (min(xs) - PAD, max(xs) + PAD) for w, xs in wires.items()}
    above = {}
    for col in set(li_p) & set(li_n):
        a, b = (li_p[col], "m"), (li_n[col], "m")
        if a != b and a in wires and b in wires:
            above.setdefault(b, set()).add((a, 1))
    try:
        mid, count = pack({w: v for w, v in span.items() if w[1] == "m"}, above)
    except ValueError as e:
        raise ValueError(f"{name}: {e}") from None
    over, kp = pack({w: v for w, v in span.items() if w[1] == "p"})
    under, kn = pack({w: v for w, v in span.items() if w[1] == "n"})
    wp = max((s[0][3] for s in slots if s and s[0]), default=C.ND["sheet_width"])
    wn = max((s[1][3] for s in slots if s and s[1]), default=C.ND["sheet_width"])
    n_lo = (kn + 1) * MP
    first = math.ceil((n_lo + wn + LI_CLEAR - MP / 2) / MP)         # the lowest track between the strips
    last = first + max(count, 1) - 1
    p_lo = ty(last) + LI_CLEAR
    top = math.ceil((p_lo + wp + MW / 2 - MP / 2) / MP)             # the lowest track over the PMOS
    rail = top + kp
    tracks = max(rail + 1, math.ceil((p_lo + wp + EXT + (C.CPP - C.LG) / 2) / MP))
    track = {w: last - t for w, t in mid.items()}
    track.update({w: rail - 1 - t for w, t in over.items()})
    track.update({w: kn - t for w, t in under.items()})
    b = Block(name, len(slots), tracks)
    b.strip("n", "n", (n_lo + wn / 2 - MP / 2) / MP, wn)
    b.strip("p", "p", (p_lo + wp / 2 - MP / 2) / MP, wp)
    for k, slot in enumerate(slots):
        if slot is None:
            continue
        for dev, s in zip(slot, "pn"):
            if dev:
                a, g, c, w = dev
                b.mos(s, k, g, a, c, w, gt=track.get((g, s if k in split else "m")), at=track.get((a, "m")), bt=track.get((c, "m")))
    b.wire("VSS", 0, x0=-PAD, x1=b.w + PAD)
    b.wire("VDD", rail, x0=-PAD, x1=b.w + PAD)
    for w in sorted(wires):
        b.wire(w[0], track[w], x0=span[w][0], x1=span[w][1])
    for net, k in jumps.items():
        b.jump(net, k, [track[w] for w in wires if w[0] == net])
    b.pin(*pins)
    b.net_tracks = (kn, count, kp)
    b.access = {net: (k, sorted(track[w] for w in wires if w[0] == net)) for net, k in access.items()}     # net: (gate column, its tracks)
    return b
