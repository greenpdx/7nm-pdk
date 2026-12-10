"""The thick-oxide transistors' layouts, one cell for each kind and size in SIZES:

    python3 -m pdk.io_cells [node]   -> pdk_<node>/libs.ref/sub10_<node>_io/gds/sub10_<node>_io.gds

As abstract as the cells' layouts: the active area (the fins as one shape), the gate, an
M1 strip on source and on drain, the thick-oxide marker around them, and the names of
the three terminals. The dimensions are assumptions.yaml's io_device; the models are
models/io_device.py's (nfet_io_<n>, pfet_io_<n>, with nfin as here).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import common  # noqa: E402

SIZES = (1, 4, 16)          # fins


def rects(node_name, fins, gate_nm=None):
    """[(layer, x0, y0, x1, y1, name)] in nm, and (width, height)."""
    io = common.assumptions()["io_device"]
    lg, c, e = gate_nm or io["gate_length"], io["contact_length"], io["marker_enclosure"]
    w, h = lg + 2 * c, fins * io["fin_pitch"]
    over = max(e / 2, (lg - h) / 2 + 1.5)                # the gate past the active area: never shorter that way than its length
    strip = c / 2
    out = [("TKOX", 0, 0, w + 2 * e, h + 2 * e, None),
           ("ACTIVE", e, e, e + w, e + h, None),
           ("GATE", e + c, e - over, e + c + lg, e + h + over, None),
           ("M1", e + c / 2 - strip / 2, e, e + c / 2 + strip / 2, e + h, "S"),
           ("M1", e + c + lg + c / 2 - strip / 2, e, e + c + lg + c / 2 + strip / 2, e + h, "D"),
           ("M1", e + c, e + h + over - strip, e + c + lg, e + h + over, "G")]
    return out, (w + 2 * e, h + 2 * e)


def write(node_name, path, cells):
    """cells: {name: (rects, (w, h))}."""
    import klayout.db as db
    pdk = common.assumptions()["pdk"]
    num, um = pdk["gds"], 1e-3
    ly = db.Layout()
    ly.dbu = 1 / pdk["database_microns"]
    for name, (shapes, (w, h)) in cells.items():
        cell = ly.create_cell(name)
        for layer, x0, y0, x1, y1, pin in shapes:
            box = db.DBox(x0 * um, y0 * um, x1 * um, y1 * um)
            cell.shapes(ly.layer(num[layer], 0)).insert(box)
            if pin:
                cell.shapes(ly.layer(num[layer], 2)).insert(box)
                cell.shapes(ly.layer(num[layer], 1)).insert(db.DText(pin, db.DTrans(box.center().x, box.center().y)))
        cell.shapes(ly.layer(num["BOUNDARY"], 0)).insert(db.DBox(0, 0, w * um, h * um))
    path.parent.mkdir(parents=True, exist_ok=True)
    ly.write(str(path))


def main(node_name):
    tag = node_name.replace("nm", "")
    cells = {f"sub10_{node_name}_{kind}fet_io_{tag}_nfin{n}": rects(node_name, n) for kind in "np" for n in SIZES}
    path = ROOT / f"pdk_{node_name}" / "libs.ref" / f"sub10_{node_name}_io" / "gds" / f"sub10_{node_name}_io.gds"
    write(node_name, path, cells)
    print(f"{len(cells)} thick-oxide transistor layouts in {path}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "7nm")
