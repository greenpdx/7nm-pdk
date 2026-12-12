"""The 22 nm SRAM generator's circuits, run on this node's transistors.

ptm22-pdk's SRAM tools (its `tools/sram_*.py`) build each simulation as a SPICE
deck of 22 nm devices and hand it to ngspice. `use()` makes those tools build
the same circuits for this node: every deck is rewritten on its way to ngspice.

- A device `ptm22_nfet w=W` becomes this node's nanosheet stack, W / W0 sheet
  widths wide, with the source and drain resistance and the gate to contact
  capacitance the cells' netlists have (cells/netlist.py). Both resistances are
  put in series at the drain: with one on each side ngspice does not get
  through the whole memory's first time steps, and the node between them and
  the device has 2 aF to ground, without which it stops later. The 22 nm
  low-power devices map
  to the same stack: this node has one threshold.
- A threshold shift (`delvto`, the mismatch cases) becomes BSIM-CMG's DELVTRAND.
- The supplies, the wires' resistance and capacitance and the cell's size are
  this node's (set in `use()`, before a deck is built).

Needs ptm22-pdk beside this repository, or its path in PTM22_PDK.
"""
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE = "7nm"
TAG = NODE.replace("nm", "")
PAR = json.loads((ROOT / "parasitics" / f"{NODE}.json").read_text())
OSDI = ROOT / "models" / "osdi" / "bsimcmg.osdi"
sys.path.insert(0, str(ROOT))
import common  # noqa: E402

# The corner (assumptions.yaml, corners): tt unless SRAM_CORNER names another. Its transistors are
# its model file's; its supply and temperature are set in use().
CORNER = os.environ.get("SRAM_CORNER", "tt")
_C = common.corner(NODE, CORNER)
MODELS = ROOT / "models" / (f"bsimcmg_{NODE}.lib" if CORNER == "tt" else f"bsimcmg_{NODE}_{CORNER}.lib")
COLD = _C["temp"] < 0
SLOWER = {"tt": 1.0, "ss": 1.5, "ff": 1.0}[CORNER]      # the benches' clocks and windows against tt's

SHEETS = 3
SHEET_W, SHEET_T, GATE_L = 12.0, 4.0, 7.0   # nm (assumptions.yaml)
W0 = 135.0      # nm of 22 nm gate width that one sheet width here stands for (the 6T pull-down)
VDD = _C["vdd"]
VDDA = _C["vdd"]     # the array's supply
# Threshold mismatch, sigma = AVT / sqrt(Weff Lg) with Weff the sheets' perimeter.
# Undoped gate-all-around channels are reported at 0.6 to 0.9 mV um; 0.75 is taken.
AVT_MV_UM = 0.75

# The bit cell, in the 22 nm tools' terms (nm of 22 nm width; W0 is one sheet width):
# pull-down 12 nm sheets, pass gate 8 nm, pull-up 6 nm. Read and write margins are
# both over 50 mV with 3 sigma of mismatch at 0.65 V (sram/bitcell.py).
CELL = {"pu": 68, "pg": 90, "pd": 135}
# Its size: two gate pitches along the bitlines; across, the 6T's four sheet rows
# take 8 M1 pitches and the two read stacks of the 10T 5 more.
CELL_H = 2 * 38e-3           # um
CELL6_W = 8 * 27e-3
CELL10_W = 13 * 27e-3
# Wires: capacitance per um from the field solver, on every layer (assumptions.yaml);
# resistance per um of the 1x metal (M1, M3: 13.5 x 27 nm of 7 uohm cm copper).
C_UM = PAR["m1"]["c_per_um"]                 # F per um
R_THIN = 7.0e-8 / (13.5e-9 * 27e-9) * 1e-6   # ohm per um
C_DRAIN = 2e-18     # F: at a device's drain inside its resistance; without it ngspice stops in the whole memory
C_CELL_BL = 6e-18   # F: a cell's pass gate's drain contact on a bitline, beyond the device's own fringe

DEVICE = re.compile(r"^(M\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+ptm22_([np])fet(?:_lp)?\s+(.*)$", re.I)
_real_run = subprocess.run


def width(w22_nm):
    """Sheet widths (of SHEET_W) for a 22 nm gate width."""
    return w22_nm / W0


def sigma_vth(w22_nm, l_nm=None):
    weff_um = SHEETS * 2 * (SHEET_W * width(w22_nm) + SHEET_T) * 1e-3
    return AVT_MV_UM * 1e-3 / math.sqrt(weff_um * GATE_L * 1e-3)


def device(m):
    name, d, g, s, b, kind, rest = m.groups()
    par = dict(p.split("=") for p in rest.split() if "=" in p)
    w = float(par["w"].rstrip("n")) * float(par.get("m", 1))
    k = width(w)
    dv = float(par.get("delvto", 0.0)) * (-1 if kind == "n" else 1)
    r = PAR["series_resistance_ohm"]["nmos" if kind == "n" else "pmos"]["total"] / k
    c = PAR["gate_contact"]["c_gate_source"] * k
    n = name[1:]
    return "\n".join([
        f"X{n} {n}_d {g} {s} {b} {kind}fet_{TAG}v nfin={SHEETS * k:.4g} dv={dv:.5g}",
        f"R{n}_d {d} {n}_d {2 * r:.5g}",
        f"C{n}_gd {g} {d} {c:.4g}",
        f"C{n}_gs {g} {s} {c:.4g}",
        f"C{n}_dj {n}_d 0 {C_DRAIN:.4g}",
    ])


HEAD = "\n".join(([".option rshunt=1e10"] if _C["temp"] < 0 else []) + [     # cold: see char/spice.py
    f".include {MODELS}",
    f".subckt nfet_{TAG}v d g s b nfin=1 dv=0",
    f"N1 d g s b nmos_{TAG} L={GATE_L}e-09 NFIN={{nfin}} DELVTRAND={{dv}}",
    ".ends",
    f".subckt pfet_{TAG}v d g s b nfin=1 dv=0",
    f"N1 d g s b pmos_{TAG} L={GATE_L}e-09 NFIN={{nfin}} DELVTRAND={{dv}}",
    ".ends",
])


def convert(deck):
    out = []
    for line in deck.splitlines():
        if line.lower().startswith(".lib ") and "ptm22" in line:
            out.append(HEAD)
            continue
        m = DEVICE.match(line)
        out.append(device(m) if m else line)
    return "\n".join(out) + "\n"


def run(args, *a, **kw):
    """subprocess.run, with an ngspice deck rewritten first."""
    if isinstance(args, (list, tuple)) and args and Path(str(args[0])).name == "ngspice":
        deck = Path(args[-1])
        text = convert(deck.read_text())
        if _C["temp"] < 0:      # cold, ngspice finds no starting point with the tools' own shunt (see char/spice.py)
            text = text.replace("option rshunt=1e12", "option rshunt=" + os.environ.get("SRAM_SHUNT", "1e9"))
        deck.write_text(text)
        # one thread: this .spiceinit replaces the user's, and the system's spinit sets 8
        (deck.parent / ".spiceinit").write_text(f"set num_threads=1\nosdi {OSDI}\n")
        kw.setdefault("cwd", str(deck.parent))
        if os.environ.get("SRAM7_KEEP"):
            Path(os.environ["SRAM7_KEEP"]).write_text(deck.read_text())
        done = _real_run(args, *a, **kw)
        said = (done.stdout or "") + (done.stderr or "") if kw.get("capture_output") else ""
        end = re.search(r"^tran \S+ ([0-9.eE+-]+)p", text, re.M)
        at = re.search(r"Timestep too small; time = ([0-9.eE+-]+)", said)
        whole = bool(end and at and float(at.group(1)) >= float(end.group(1)) * 1e-12 * (1 - 1e-9))   # it stalled on the last point: all is there
        if ("simulation(s) aborted" in said or "Timestep too small" in said) and not whole:
            for f in deck.parent.glob("*.txt"):   # a part of a run is not a result
                f.unlink()
            done.stderr = (done.stderr or "") + "\nngspice gave up: " + " ".join(l for l in said.splitlines() if "too small" in l or "aborted" in l)[:300]
        return done
    return _real_run(args, *a, **kw)


def ptm22_tools():
    path = Path(os.environ.get("PTM22_PDK", ROOT.parent / "ptm22-pdk")) / "tools"
    if not (path / "sram_bitcell.py").exists():
        raise SystemExit(f"ptm22-pdk's tools not found at {path}: set PTM22_PDK")
    return path


def use():
    """Import the 22 nm tools set for this node; returns their rules module."""
    sys.path.insert(0, str(ptm22_tools()))
    subprocess.run = run
    import rules as R
    R.CORNERS.clear()
    R.CORNERS[CORNER] = {"dvth": 0.0, "mobility": 1.0, "vdd": VDD, "vdda": VDDA, "temp": _C["temp"]}   # the shifts are in the model file
    import sram_bitcell as B
    import sram_periph as S
    B.sigma_vth = sigma_vth
    for sizes in (B.SIZES6, B.SIZES10):
        sizes.update(CELL)
    B.SIZES10.update(rpd=CELL["pd"], rpg=CELL["pd"])
    S.R_PER_UM, S.C_PER_UM = R_THIN, C_UM * 1e12
    S.CELL_W, S.CELL_H, S.C_CELL_BL = CELL6_W, CELL_H, C_CELL_BL
    return R


def dual():
    """The two-port bench (sram_dual_ctl), set for this node."""
    use()
    import sram_dual_ctl as D
    import sram_periph as S
    D.CELL_W, D.CELL_H = CELL10_W, CELL_H
    D.C_CELL_RBL = S.C_CELL_BL * CELL["pd"] / CELL["pg"]
    # GAP: the first clock is high for 200 ps, and sram_dual_char.py looks for the measured edge from GAP - 200 on
    D.T_RUN[CORNER], D.GAP[CORNER], D.SETUP[CORNER], D.STEP = int(1400 * SLOWER), int(500 * SLOWER), int(80 * SLOWER), float(os.environ.get("SRAM_STEP", 0.5))
    D.K1 = 1    # port 1's replica: one cell on, so its amplifier fires on 120 mV (3 sigma of its offset is 62)
    D.OUT = ROOT / "build" / "sram" / NODE
    D.OUT.mkdir(parents=True, exist_ok=True)
    return D


def wires(rows=128, cols=128):
    """The macro's wires (sram/wires.py), as the 22 nm bench takes an extraction."""
    import sram_bank_ctl as BC
    return BC.Pex(ROOT / "sram" / NODE / f"wires_{rows}x{cols}.json")
