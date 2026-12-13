"""The blocks a banked memory adds to its banks (sram/banked.py), each drawn with sram/logic.py and checked
alone, as the periphery's are:

    python3 -m sram.bank [block ...]          every block, or those named

A banked memory is BANKS copies of the 128-row macro (sram/macro.py) side by side, each a whole memory
with its own decoders, timing and column circuits, so that no bitline is longer than 128 cells. For each
port, its extra address bits pick the bank:
  bankctl   one a port: the clock's two inverters; the bank bits' flip-flops, which load only in a cycle
            the port is enabled (each holds its value through the hold NAND mux before it), so the outputs
            keep showing the last word read; their decode, a select line a bank (S0, S1, ...), driven hard
            (each passes every data bit's mux); and each bank's enable (E0, E1, ...): the port's enable and
            the bank's address, straight from the pins, as the bank's own flip-flops take them
  outmux    one a data bit and a port: a NAND2 a bank (its output and its select line), a NAND of those,
            and two inverters to the macro's pin
"""
import sys

from . import cell as C
from . import periphery as PF
from .logic import row

# widths at 22 nm, as the control's (sram/periphery.py, sheet)
SMALL = (540, 360)          # a gate's PMOS and NMOS
SEL_DRIVE = (3240, 2160)    # a select line's last inverter: 32 NAND2 inputs and the strip's height of M2
OUT_DRIVE = (1620, 1080)    # a data output's last inverter, as the macro's own data output (sram/periphery.py, databit)
FF_OUT = (540, 360)


def bits_for(banks):
    assert banks in (2, 4), "2 or 4 banks"
    return banks.bit_length() - 1


def bankctl(banks, name=None):
    """A port's bank control (see the module's docstring). Pins: CLK, EN, B0.. (the bank bits), S0.. (the
    select lines), E0.. (each bank's enable), VDD, VSS."""
    LG = PF.reference().LG
    nb = bits_for(banks)
    cols = LG.inv_cols("CLK", "CKB", *SMALL) + LG.inv_cols("CKB", "CK", *SMALL)
    cols += LG.inv_cols("EN", "ENB", *SMALL)
    for i in range(nb):
        b, q = f"B{i}", f"Q{i}"
        # D = EN ? B : Q, as NAND(NAND(B, EN), NAND(Q, ENB))
        cols += LG.nand_cols([b, "EN"], f"{b}L", *SMALL, f"{b}L") + LG.nand_cols([q, "ENB"], f"{b}H", *SMALL, f"{b}H")
        cols += LG.nand_cols([f"{b}L", f"{b}H"], f"{b}D", *SMALL, f"{b}D")
        cols += LG.ff_columns(f"{b}D", q, f"{q}B", "CK", "CKB", out=FF_OUT)
        cols += LG.inv_cols(q, f"{q}N", *SMALL)                   # Q's complement, for the decode
        cols += LG.inv_cols(b, f"{b}N", *SMALL)                   # the pin's, for the enables
    for k in range(banks):
        pick_q = [f"Q{i}" if k >> i & 1 else f"Q{i}N" for i in range(nb)]
        pick_b = [f"B{i}" if k >> i & 1 else f"B{i}N" for i in range(nb)]
        cols += LG.nand_cols(pick_q, f"S{k}X", *SMALL, f"S{k}X") + LG.inv_cols(f"S{k}X", f"S{k}", *SEL_DRIVE)
        cols += LG.nand_cols(["EN"] + pick_b, f"E{k}X", *SMALL, f"E{k}X") + LG.inv_cols(f"E{k}X", f"E{k}", *SMALL)
    pins = ["CLK", "EN"] + [f"B{i}" for i in range(nb)] + [f"S{k}" for k in range(banks)] + [f"E{k}" for k in range(banks)]
    return row(name or f"{C.LIB}_bankctl{banks}", PF.columns(cols), pins + ["VDD", "VSS"])


def outmux(banks, name=None):
    """A data bit's output mux (see the module's docstring). Pins: D0.. (each bank's output), S0.. (the
    select lines), Y (the macro's output), VDD, VSS."""
    LG = PF.reference().LG
    cols = []
    for k in range(banks):
        cols += LG.nand_cols([f"D{k}", f"S{k}"], f"M{k}", *SMALL, f"M{k}")
    cols += LG.nand_cols([f"M{k}" for k in range(banks)], "YP", *SMALL, "YP")
    cols += LG.inv_cols("YP", "YN", *SMALL) + LG.inv_cols("YN", "Y", *OUT_DRIVE)
    pins = [f"D{k}" for k in range(banks)] + [f"S{k}" for k in range(banks)] + ["Y"]
    return row(name or f"{C.LIB}_outmux{banks}", PF.columns(cols), pins + ["VDD", "VSS"])


BLOCKS = {"bankctl2": lambda: bankctl(2), "bankctl4": lambda: bankctl(4), "outmux2": lambda: outmux(2), "outmux4": lambda: outmux(4)}


def main():
    from . import check as K
    bad = 0
    for name in sys.argv[1:] or BLOCKS:
        b = BLOCKS[name]()
        n, lines = K.block(b)
        bad += n
        print("\n".join(lines), flush=True)
    print("BANK BLOCKS " + ("OK" if not bad else "BAD"))
    return bad


if __name__ == "__main__":
    sys.exit(main())
