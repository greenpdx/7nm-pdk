# 7nm-pdk: an open 7 nm nanosheet PDK, from quantum transport to timing

A free 7 nm process for learning, comparing designs and testing open-source tools. Nothing in
it comes from a foundry. The transistors start from the physics: a quantum-transport (NEGF)
simulation of a gate-all-around nanosheet gives their currents. A BSIM-CMG model is fitted to
those currents, and from that model come 57 standard cells, their layouts and their timing
in three corners, ready for Yosys and OpenSTA. With them come a 1.8 V transistor, five small
macros a chip needs around its logic, and a design rule deck.

**It cannot be manufactured.** It is a predictive process, made to show what 7 nm logic can do.

## What you get

- **57 standard cells:** the same set as its 22 nm sibling,
  [ptm22-pdk](https://github.com/greenpdx/ptm22-pdk), and three delay cells, with layouts
  (GDS), LEF abstracts and transistor netlists that include wire and contact R and C.
- **Liberty timing and power in three corners** (typical, slow, fast): 7×7 delay tables,
  setup and hold for the flip-flops, and leakage per input state.
- **A 1.8 V thick-oxide transistor**, NMOS and PMOS, with models in three corners and
  layouts, for anything that must stand more than the core supply.
- **Five macros**, each simulated whole and delivered with LEF, GDS, a Verilog model and
  Liberty: a 1 MHz reference oscillator, a pair of free-running rings for a random number
  generator, a digitally controlled oscillator, a power-on reset, and a 128-bit fuse array.
- **A design rule deck** for KLayout, written from the same numbers as everything else,
  with wrong layouts it is proven to reject.
- **A tech LEF** with a 7-metal stack, its vias, and R and C per layer.
- **Transistor models** that you can open and change: BSIM-CMG cards fitted to the NEGF
  currents, for ngspice.
- **Every step in the open:** one rules file, `assumptions.yaml`, holds every number that
  is not computed, each with its reason. `make all` rebuilds everything, from the device
  physics to the timing report.

## How fast

| | 7 nm (this PDK) | 22 nm ([ptm22](https://github.com/greenpdx/ptm22-pdk)) |
| --- | --- | --- |
| FO4 inverter delay | **3.1 ps** | 7.4 ps |
| Inverter area | **0.0123 µm²** | 0.180 µm² |
| Inverter leakage | **0.066 nW** | 10.1 nW |
| Flip-flop area | **0.111 µm²** | 1.71 µm² |
| Flip-flop clock to Q | **10.7 ps** | 29.4 ps |
| Same small design, Yosys + OpenSTA | **40 ps** worst path (about 24 GHz) | 142 ps (about 7 GHz) |

All values are tt, without routing wires. A cell's own wires and contacts are included.
A 32-bit counter maps to 133 cells in 5.95 µm² and times at 15.6 GHz.

## The process in brief

- **Transistor:** gate-all-around nanosheets, 3 sheets each 12 nm wide and 4 nm thick.
  Gate length 7 nm, EOT 0.6 nm.
- **Supply:** 0.65 V. Off current 1 nA/µm.
- **NMOS (NEGF, intrinsic):** on current 0.63 mA/µm, subthreshold slope 70 mV/dec,
  DIBL 81 mV/V.
- **Model fit:** BSIM-CMG matches the NEGF on current, off current and slope to within 10 %,
  for both NMOS and PMOS.
- **Geometry:**
  - contacted gate pitch 38 nm;
  - M1 pitch 27 nm;
  - cells are 6 tracks, 162 nm tall.
- **Metals:** seven layers, M1 to M7, with pitches stepping up from the gate pitch to 4 × M1.
  Copper resistivity includes the size effect.
- **Corners:** typical, slow and fast (below).

## Three corners

| Corner | Process | Supply | Temperature | FO4 | Liberty |
| --- | --- | --- | --- | --- | --- |
| tt | typical | 0.65 V | 25 °C | 3.10 ps | `sub10_7nm_tt_0p65v_25c.lib` |
| ss | threshold +30 mV, mobility ×0.9 | 0.585 V | 100 °C | 4.26 ps | `sub10_7nm_ss_0p585v_100c.lib` |
| ff | threshold −30 mV, mobility ×1.1 | 0.715 V | −40 °C | 2.53 ps | `sub10_7nm_ff_0p715v_n40c.lib` |

Both flip-flops are timed in every corner. Setup and hold, at the middle clock and data slew:

| | tt | ss | ff |
| --- | --- | --- | --- |
| DFF_X1 setup, hold | 30.9, 24.2 ps | 49.4, 37.4 ps | 22.5, 19.0 ps |
| DFFR_X1 setup, hold | 30.8, 22.4 ps | 48.6, 34.7 ps | 22.7, 17.7 ps |

No fab stands behind the spreads. They are the usual size for a process of this kind, and
`assumptions.yaml` gives each with its reason. The temperature dependence is not assumed:
the NEGF runs again at −40 and 100 °C and the model is fitted to it. The typical process
is a little slower cold than hot, as real nanosheet and FinFET processes are at low supply.

## The cells (sub10_7nm_sc)

| Kind | Cells |
| --- | --- |
| Inverters, buffers | INV 1/2/4/8, BUF 1/2/4/8, CLKBUF 1/4 |
| One stage | NAND2 1/2, NAND3, NAND4, NOR2 1/2, NOR3, NOR4, AOI21, AOI22, AOI211, AOI221, AOI222, OAI21, OAI22, OAI211 |
| Two stages | AND2 1/2, AND3, AND4, OR2 1/2, OR3, OR4, XOR2, XNOR2, MUX2, MUX4 |
| Arithmetic | HA (half adder), FA (full adder) |
| Sequential | LATCH, DFF (flip-flop), DFFR (flip-flop with RESET_B), ICG (clock gate) |
| Delay | DLY 1/2/4 |
| Ties | TIEHI, TIELO |
| Physical | TAP, FILL 1/2/4/8, DECAP 4/8, ANTENNA |

Cells are named `<CELL>_X<drive>`, for example `NAND2_X1`.

The delay cells are for slow rings and for delay lines that must follow the logic over
process, supply and temperature. Their number is a delay and not a drive. Each is made of
inverters with four transistors in series, so a long delay costs little power.

| Cell | Delay tt | ss | ff | In FO4 (tt, ss, ff) | Area |
| --- | --- | --- | --- | --- | --- |
| DLY_X1 | 20.7 ps | 30.2 ps | 15.9 ps | 6.7, 7.1, 6.3 | 0.068 µm² |
| DLY_X2 | 43.2 ps | 62.9 ps | 33.4 ps | 13.9, 14.8, 13.2 | 0.123 µm² |
| DLY_X4 | 88.2 ps | 128.1 ps | 68.3 ps | 28.4, 30.1, 27.0 | 0.222 µm² |

A delay cell stays within 7 % of the same number of FO4 in every corner
(`char/check_delay.py`).

## The 1.8 V transistor

A thick-oxide device on the same fins, for input and output cells, level shifters and
anything else that sees more than the core supply. Gate length 150 nm, oxide 3.0 nm
(equivalent), 84 nm of width per fin. The sheets are not released, so the gate is on
three sides.

| | tt, 1.8 V, 25 °C | ss, 1.62 V, 100 °C | ff, 1.98 V, −40 °C |
| --- | --- | --- | --- |
| On current, NMOS / PMOS | 600 / 450 µA/µm | 365 / 268 µA/µm | 936 / 735 µA/µm |
| Off current, NMOS / PMOS | 9.7 / 9.5 pA/µm | 413 / 722 pA/µm | 0.64 / 0.68 pA/µm |
| Subthreshold slope | 59 mV/dec | 76 mV/dec | 45 mV/dec |
| Five-stage ring | 8.1 GHz | 5.3 GHz | 12.0 GHz |

Its numbers are targets and not physics. On and off current are set to what published
1.8 V devices of this class give, and the model is solved to meet them
(`models/io_device.py`). The oxide field at 1.98 V is 6.6 MV/cm, under the 7 MV/cm limit.
Models are `nfet_io_7` and `pfet_io_7` in `libs.tech/ngspice/bsimcmg_7nm_io*.lib`, layouts
in `libs.ref/sub10_7nm_io/`, and the marker layer TKOX tells the rule deck which gates
are thick.

## The macros (sub10_7nm_macros)

Five blocks that a chip needs and that cells alone do not give. Each is simulated whole
in ngspice in every corner, and comes with a LEF and GDS abstract, a Verilog model, a
blackbox and Liberty.

| Macro | What it does | Size | Typical | Slow to fast |
| --- | --- | --- | --- | --- |
| `sub10_7nm_ro_ref` | reference clock, a ring and a divider by 1024 | 2.3 × 2.3 µm | 0.99 MHz, 6.7 µW | 0.68 to 1.28 MHz |
| `sub10_7nm_ro_trng` | two free rings whose jitter a sampler turns into random bits | 0.65 × 1.3 µm | 11.2 and 7.6 GHz, 18 µW | 7.8 and 5.3 to 14.4 and 9.8 GHz |
| `sub10_7nm_dco` | oscillator set by a 7-bit code, 128 steps | 3.4 × 3.2 µm | 27 to 74 MHz, 25 µW | reaches 40 to 50 MHz in every corner |
| `sub10_7nm_por` | power-on reset, with a brownout detector | 3.0 × 3.1 µm | releases at 0.41 V, holds 2.1 ms, 88 nA | 0.36 to 0.47 V |
| `sub10_7nm_efuse_128` | 128 one-time fuses, read and programmed a bit at a time | 32 × 32 µm | programs with 2.4 mA at 1.8 V | 1.4 to 3.9 mA |

**Reference oscillator.** Six delay cells and a NAND make a ring near 1 GHz, and ten
flip-flops divide it. It moves with the corner as the logic does (−31 % to +29 %), so it is
a reference for a watchdog or a clock monitor and not for a baud rate.

**Random number rings.** Two rings of two and three delay cells, enabled together and
otherwise free of each other. Thermal noise in the rings' own
transistors gives each period a jitter of 0.23 to 0.34 % (270 and 310 fs typical). Sampled
on every clock at 40 MHz a ring gives almost no entropy. Sampled every 64 clocks, the
faster ring gives 0.87 to 0.99 bit of min-entropy per sample over the corners and the slower
one 0.41 to 0.85 (the bounds of Baudet et al.), so a sampler must wait and a conditioner
must follow. The rings run at 5 to 14 GHz, so the sampling flip-flops belong beside the
macro.

**Controlled oscillator.** A ring whose length the code sets, one buffer delay per step,
so the frequency falls steadily with the code and a step is never more than 1.4 %. The
code is taken in once per clock period at the one moment the ring can change length
without a glitch. Stepping from 63 to 64 and back while it runs, which switches every section, gives no period outside the two codes' own (784.7 and 789.0 ps at the ring). A loop that locks it must change the code by one at a time and
launch it on the rising clock edge.

**Power-on reset.** This process has no resistor and no voltage reference, so the level
comes from two currents that rise differently: the leakage of core transistors against a
thick-oxide diode. Nothing reads as good below the level in any process corner from −40
to 125 °C, on a 1 µs or a 20 ms ramp. A sag to 0.2 V is seen if it lasts 10 ns to 1 µs,
depending on the corner, and starts a whole new reset. The level moves 110 mV over
process and temperature, which is the price of having no reference.

**Fuse array.** Each bit is a neck of M1, 13.5 nm wide, which a 1.8 V pulse opens for
good. The programming switch and the read select are thick-oxide transistors, so no core
transistor sees the fuse supply, and with that supply at ground no input combination can
put current in a fuse beyond a read's. A latch compares the fuse against a 1 kΩ
reference. A whole fuse (100 Ω) and a badly blown one (2 kΩ) are each at least 6.7 sigma
of transistor and capacitance mismatch from the point where the bit turns over, in every
corner and with the slow process cold. The Verilog model takes `+fuses=<file>` to
preload bits and `+fuse_weak=<n>` to make one fuse fail to blow.

For timing, tell OpenSTA about the oscillators' clocks, for example
`create_clock -name dco -period 20 [get_pins u_dco/CLK]`.

## The memory (sub10_7nm_sram)

`sub10_7nm_sram_1rw1r_512x32` is a 512 word by 32 bit memory with one read and write port
and one read port, 50.0 × 18.5 µm, with LEF, GDS, a Verilog model and Liberty in each
corner. Every kind of access is simulated on the extracted array in each corner, among
them both ports on one row and a read with 3 sigma of mismatch.

| | tt | ss | ff |
| --- | --- | --- | --- |
| Minimum clock period | 272.6 ps | 359.6 ps | 224.2 ps |
| Leakage | 2.7 µW | 11.1 µW | 1.0 µW |
| Energy of a read / a write | 162 / 217 fJ | 124 / 169 fJ | 225 / 293 fJ |

`make sram` runs it. It uses the memory generator of
[ptm22-pdk](https://github.com/greenpdx/ptm22-pdk), set to this node, so that repository
must sit beside this one.

## Design rules

`libs.tech/klayout/sub10_7nm.drc` is a KLayout deck written from `assumptions.yaml`
(`pdk/drc.py`). It holds the rules this kit's own numbers set: each metal's and via's
width and space, the gate's length and pitch, and the thick-oxide rules (a thick gate
only inside the marker, the marker's reach past its active area and its distance from
core transistors). Every layout in the kit is clean: 57 cells, the thick-oxide
transistors, the macros and the memory. Eight deliberately wrong layouts are each caught
by the rule they break and by no other.

```
klayout -b -r pdk_7nm/libs.tech/klayout/sub10_7nm.drc -rd input=top.gds -rd report=top.lyrdb
```

## Using it

The finished PDK is in `pdk_7nm/`, in the open_pdks layout:

| Path | What |
| --- | --- |
| `libs.ref/sub10_7nm_sc/lib/sub10_7nm_<corner>.lib` | Liberty timing and power, one file a corner |
| `libs.ref/sub10_7nm_sc/techlef/sub10_7nm_sc__nom.tlef` | tech LEF: site, 7 metals, vias, R and C |
| `libs.ref/sub10_7nm_sc/lef/sub10_7nm_sc.lef` | the cells' LEF abstracts |
| `libs.ref/sub10_7nm_sc/gds/sub10_7nm_sc.gds` | the cells' layouts |
| `libs.ref/sub10_7nm_sc/spice/sub10_7nm_sc.spice` | the cells as transistor netlists with RC |
| `libs.ref/sub10_7nm_sc/cells.json` | each cell's pins, kind and function |
| `libs.ref/sub10_7nm_macros/{lef,gds,verilog,lib}/` | the macros' views, and `macros.json` with their sizes and cells |
| `libs.ref/sub10_7nm_sram/{lef,gds,verilog,lib}/` | the memory macro's views, Liberty in each corner |
| `libs.ref/sub10_7nm_io/gds/sub10_7nm_io.gds` | the thick-oxide transistors' layouts |
| `libs.tech/ngspice/bsimcmg_7nm.lib`, `_ss.lib`, `_ff.lib` | the transistor models, `nfet_7` and `pfet_7`, one file a corner |
| `libs.tech/ngspice/bsimcmg_7nm_io.lib`, `_io_ss.lib`, `_io_ff.lib` | the thick-oxide models, `nfet_io_7` and `pfet_io_7` |
| `libs.tech/klayout/sub10_7nm.drc` | the design rule deck |
| `libs.tech/klayout/sub10_7nm.map` | LEF/DEF layers to GDS |
| `libs.tech/klayout/sub10_7nm.lyp`, `.lyt` | KLayout's layer properties and technology |
| `libs.tech/magic/sub10_7nm.tech`, `.magicrc`, `.tcl` | Magic's tech file and setup, for a design's extraction for LVS |
| `libs.tech/netgen/sub10_7nm_setup.tcl` | Netgen's setup, for a design's LVS |
| `libs.tech/librelane/` | LibreLane's PDK config, the cell library's config and tracks, `meta.json`, the flow's steps this PDK leaves out, and `defaults.json`, design settings sized for these cells (the hold margin, the clock tree's sink groups) |
| `libs.tech/openrcx/sub10_7nm.rules` | OpenRCX's rules: capacitance of each metal over, under and between the others, for a routed design's extraction and final timing; `stack.json`, the metals they are made from |
| `libs.tech/creda/sub10_7nm.stack` | a 3D layer stack for viewers |

To synthesize and time a design:

```
yosys -p "read_verilog top.v; synth -top top; \
  dfflibmap -liberty sub10_7nm_tt_0p65v_25c.lib; \
  abc -liberty sub10_7nm_tt_0p65v_25c.lib; \
  hilomap -singleton -hicell TIEHI_X1 HI -locell TIELO_X1 LO; write_verilog top_7nm.v"
```

Then read the Liberty and `top_7nm.v` into OpenSTA. `pdk/check_sta.py` does both steps for
the two example designs.

To simulate cells in ngspice, you need BSIM-CMG compiled to OSDI. `models/get_bsimcmg.sh`
downloads the source and compiles it with OpenVAF-reloaded. Then load the model file and the
cell netlists:

```
.include pdk_7nm/libs.tech/ngspice/bsimcmg_7nm.lib
.include pdk_7nm/libs.ref/sub10_7nm_sc/spice/sub10_7nm_sc.spice
```

## How it is made

`make NODE=7nm all` runs every stage:

| Stage | Command | Makes |
| --- | --- | --- |
| 1 | `make physics` | NEGF current and charge for NMOS and PMOS over the whole bias grid (`physics/`) |
| 2 | `make parasitics` | 2-D field solve for gate fringe and wire capacitance; source and drain resistance (`parasitics/`) |
| 3 | `make models` | BSIM-CMG fitted to the NEGF data and to its temperature dependence, a file for each corner; the thick-oxide transistor (`models/`) |
| 4 | `make cells` | layouts, LEF, netlists with RC and `cells.json` (`cells/`) |
| 5 | `make char` | Liberty from lctime in each corner, with leakage from ngspice (`char/`) |
| 6 | `make checks` | every cell against its function, the flip-flop's behaviour, FO4 Liberty vs ngspice, the corners against each other, the delay cells |
| 6 | `make macros` | the macros simulated in every corner, their views, and the views' checks (`macros/`) |
| 7 | `make pdk drc demo` | `pdk_7nm/`, the rule deck run on every layout, then Yosys and OpenSTA on a 32-bit counter and a small demo |
| 8 | `make rcx` | OpenRCX's rules: its calibration patterns, a 2-D field solve of each (`pdk/rcx_reference.py`), the rules, and a check that OpenRCX extracts the patterns as solved (needs OpenROAD; not part of `make all`) |

The device and model stages take a few minutes. Timing the library takes hours, mostly
for the flip-flops.

## The tools it needs

- **Python 3** with numpy, scipy, PyYAML and KLayout's Python module.
- **ngspice** with OSDI support, and **OpenVAF-reloaded** to compile BSIM-CMG.
- **librecell's lctime** for the timing.
- **Yosys** and **OpenSTA** for the synthesis and timing check.

## Limits

- **Corners are assumed spreads**, not a fab's: three of them, no Monte Carlo files.
- **The latch has no timing.** lctime cannot time a latch, so LATCH_X1 has its function and
  leakage in the libraries and no delay tables.
- **The memory's cold leakage is extrapolated.** At -40 °C ngspice needs a resistor to ground
  at every node to start, and those leak more than the transistors. Each part is measured
  with two resistor values and the line through them taken to none.
- **Ideal transport:** the NEGF is ballistic, with no scattering, so drive currents are an
  upper bound. Series resistance is added in the cell netlists.
- **No routing wires** in the speed numbers above. Long wires will slow real designs.
- **The rule deck is short.** A foundry's deck has hundreds of rules that come from its
  process (density, antenna, line ends, colouring). None can be derived for a process no
  fab makes, and none is made up here.
- **No LVS.** The cells' layouts are abstract: active, gate and M1 shapes with no contacts
  and no vias, so no netlist can be extracted from them. Each cell's pins are checked
  between netlist and layout instead.
- **The macros have no layouts.** Their sizes are their cells' area at half fill, and for
  the thick-oxide parts an estimate from the devices' footprints. Their LEF and GDS are
  outlines with pins.
- **A fuse blowing is not simulated.** BSIM-CMG has no electromigration. That 3×10⁸ A/cm²
  opens the neck is taken from published fuses; the circuits around the fuse are simulated.
- **The reset's logic is not simulated below its level.** ngspice cannot run a ring of
  these cells on a supply that rises from 0 V. The detector is simulated over the whole
  ramp, and the hold logic at full supply on the detector's output.
- **Jitter is thermal noise only**, from each ring's own transistors. Supply noise and
  flicker noise are left out, so the random number rings' entropy is a lower bound for a
  quiet supply and says nothing of an attacker who moves it.
- **The 1.8 V transistor is set to targets**, not fitted to physics or to silicon.
- **Crossing layers as plates:** OpenRCX's rules take the layer over or under a wire as a solid
  plate, so capacitance to crossing wires is an upper bound, and one set of rules serves every
  corner. A wire beside one of another layer, and a lone wire, come out up to half low in
  OpenRCX's own check.
- **Not timed:**
  - the latch, because lctime does not characterize latches;
  - the clock gate;
  - DFFR's reset arcs (RESET_B to Q, recovery, removal).

## License

Apache License 2.0: see [LICENSE](LICENSE). BSIM-CMG is not in this repository.
`models/get_bsimcmg.sh` downloads it under its own license (ECL-2.0, University of
California).

## Sources

- BSIM-CMG, BSIM Group, University of California, Berkeley.
- S. Datta, *Quantum Transport: Atom to Transistor*, Cambridge University Press, 2005 (NEGF).
- librecell (lctime), OpenSTA, Yosys, ngspice, OpenVAF-reloaded.
