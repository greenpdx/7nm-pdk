"""Shared by every stage: the assumptions, the paths, and the compute log."""
import csv
import datetime
import os
import resource
import time
from contextlib import contextmanager
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
COMPUTE_LOG = RESULTS / "compute_log.csv"
FIELDS = ["when", "stage", "node", "item", "wall_s", "cpu_s", "peak_mb", "note"]


def assumptions():
    return yaml.safe_load((ROOT / "assumptions.yaml").read_text())


def node(name):
    """One node's numbers, plus the shared device, grid and carrier numbers."""
    a = assumptions()
    return {**a["nodes"][name], **{k: a[k] for k in ("device", "grid", "carriers", "sweep", "parasitics")},
            "name": name}


def corner(node_name, name="tt"):
    """A corner of a node: its supply (V), temperature (C), threshold shift (V) and mobility factor."""
    c = assumptions()["corners"][name]
    return {"name": name, "vdd": round(node(node_name)["vdd"] * c["vdd_scale"], 4), "temp": c["temperature"],
            "dvth": c["dvth"], "mobility": c["mobility"]}


def corners():
    return list(assumptions()["corners"])


def corner_tag(node_name, name="tt"):
    """tt_0p65v_25c, ss_0p585v_100c, ff_0p715v_n40c: as the Liberty files are named."""
    c = corner(node_name, name)
    volts = f"{c['vdd']:.3f}".rstrip("0").replace(".", "p")
    temp = f"n{-c['temp']}" if c["temp"] < 0 else f"{c['temp']}"
    return f"{name}_{volts}v_{temp}c"


def _cpu():
    me = resource.getrusage(resource.RUSAGE_SELF)
    kids = resource.getrusage(resource.RUSAGE_CHILDREN)
    return me.ru_utime + me.ru_stime + kids.ru_utime + kids.ru_stime


def _peak_mb():
    """Largest resident size of this process or any child it waited for, in MB."""
    me = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    kids = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    return max(me, kids) / 1024


def log(stage, node, item, wall_s, cpu_s, peak_mb, note=""):
    RESULTS.mkdir(exist_ok=True)
    new = not COMPUTE_LOG.exists()
    with COMPUTE_LOG.open("a", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        if new:
            w.writeheader()
        w.writerow({
            "when": datetime.datetime.now().isoformat(timespec="seconds"), "stage": stage, "node": node,
            "item": item, "wall_s": f"{wall_s:.2f}", "cpu_s": f"{cpu_s:.2f}", "peak_mb": f"{peak_mb:.0f}",
            "note": note,
        })


@contextmanager
def timed(stage, node, item, note=""):
    """Log wall clock, CPU (this process and its children) and peak memory of the block.

    Peak memory is the high-water mark of the process so far, so run each stage as
    its own process for a clean number.
    """
    start, cpu = time.time(), _cpu()
    extra = {"note": note}
    yield extra
    log(stage, node, item, time.time() - start, _cpu() - cpu, _peak_mb(), extra["note"])


def single_thread():
    """One BLAS thread per process; the stages parallelize over processes."""
    for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ.setdefault(v, "1")
