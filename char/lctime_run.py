"""lctime, with a long enough clock-to-output window for flip-flops.

lctime sets the clock period of its clock-to-output measurement from the
flip-flop's minimum pulse width, and stops the simulation four periods after
the clock edge. At the slow corner with the largest load, Q is then still
rising when the simulation ends, and lctime stops with "Signal has neither a
rising edge nor a falling edge". Here the period is at least PERIOD; the
delay is measured from the clock edge, so it doesn't change with the period.

Usage: the same arguments as lctime.
"""
import os
import re
import sys
from pathlib import Path

# tools/liberty.py would hide the liberty package lctime imports.
here = Path(__file__).resolve().parent
sys.path = [p for p in sys.path if Path(p or ".").resolve() != here]

from lctime.characterization import main_lctime, ngspice_subprocess, timing_sequential


def library_temperature(argv):
    """nom_temperature of the --liberty file: lctime simulates combinational cells
    at 25 C whatever the library says (only its sequential passes take the
    configured temperature), so every simulation is started at this one."""
    if "--liberty" not in argv:
        return None
    path = Path(argv[argv.index("--liberty") + 1])
    found = re.search(r"\bnom_temperature\s*:\s*(-?[0-9.]+)", path.read_text())
    return float(found.group(1)) if found else None


TEMPERATURE = library_temperature(sys.argv)
start = ngspice_subprocess.CellSimulation._init_simulation


def start_at_temperature(self, *args, **kwargs):
    if TEMPERATURE is not None:
        self.temperature = TEMPERATURE
    return start(self, *args, **kwargs)


ngspice_subprocess.CellSimulation._init_simulation = start_at_temperature

PERIOD = float(os.environ.get("LCTIME_MIN_PERIOD", "1e-9"))   # set per node by char/characterize.py

measure = timing_sequential.measure_clock_to_output_delay


def measure_long(*args, **kwargs):
    if "clock_cycle_hint" in kwargs:
        kwargs["clock_cycle_hint"] = max(kwargs["clock_cycle_hint"], PERIOD)
    else:
        args = list(args)
        args[12] = max(args[12], PERIOD)
    return measure(*args, **kwargs)


timing_sequential.measure_clock_to_output_delay = measure_long

if __name__ == "__main__":
    sys.argv[0] = "lctime"
    sys.exit(main_lctime.main())
