# 7nm-pdk: an open 7 nm nanosheet PDK, from quantum transport to timing

A free 7 nm process for learning, comparing designs and testing open-source tools. Nothing in
it comes from a foundry. The transistors start from the physics: a quantum-transport (NEGF)
simulation of a gate-all-around nanosheet gives their currents. A BSIM-CMG model is fitted to
those currents, and from that model come 54 standard cells, their layouts and their timing,
ready for Yosys and OpenSTA.

**It cannot be manufactured.** It is a predictive process, made to show what 7 nm logic can do.

## What you get

- **54 standard cells:** the same set as its 22 nm sibling,
  [ptm22-pdk](https://github.com/greenpdx/ptm22-pdk), with layouts (GDS), LEF abstracts and
  transistor netlists that include wire and contact R and C.
- **Liberty timing and power** at 0.65 V, 25 °C: 7×7 delay tables, setup and hold for the
  flip-flops, and leakage per input state.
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
- **Corner:** tt at 25 °C.

## The cells (sub10_7nm_sc)

| Kind | Cells |
| --- | --- |
| Inverters, buffers | INV 1/2/4/8, BUF 1/2/4/8, CLKBUF 1/4 |
| One stage | NAND2 1/2, NAND3, NAND4, NOR2 1/2, NOR3, NOR4, AOI21, AOI22, AOI211, AOI221, AOI222, OAI21, OAI22, OAI211 |
| Two stages | AND2 1/2, AND3, AND4, OR2 1/2, OR3, OR4, XOR2, XNOR2, MUX2, MUX4 |
| Arithmetic | HA (half adder), FA (full adder) |
| Sequential | LATCH, DFF (flip-flop), DFFR (flip-flop with RESET_B), ICG (clock gate) |
| Ties | TIEHI, TIELO |
| Physical | TAP, FILL 1/2/4/8, DECAP 4/8, ANTENNA |

Cells are named `<CELL>_X<drive>`, for example `NAND2_X1`.

## Using it

The finished PDK is in `pdk_7nm/`, in the open_pdks layout:

| Path | What |
| --- | --- |
| `libs.ref/sub10_7nm_sc/lib/sub10_7nm_tt_0p65v_25c.lib` | Liberty timing and power |
| `libs.ref/sub10_7nm_sc/techlef/sub10_7nm_sc__nom.tlef` | tech LEF: site, 7 metals, vias, R and C |
| `libs.ref/sub10_7nm_sc/lef/sub10_7nm_sc.lef` | the cells' LEF abstracts |
| `libs.ref/sub10_7nm_sc/gds/sub10_7nm_sc.gds` | the cells' layouts |
| `libs.ref/sub10_7nm_sc/spice/sub10_7nm_sc.spice` | the cells as transistor netlists with RC |
| `libs.ref/sub10_7nm_sc/cells.json` | each cell's pins, kind and function |
| `libs.tech/ngspice/bsimcmg_7nm.lib` | the transistor models, `nfet_7` and `pfet_7` |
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
| 3 | `make models` | BSIM-CMG fitted to the NEGF data (`models/`) |
| 4 | `make cells` | layouts, LEF, netlists with RC and `cells.json` (`cells/`) |
| 5 | `make char` | Liberty from lctime, with leakage from ngspice (`char/`) |
| 6 | `make checks` | every cell against its function, the flip-flop's behaviour, and FO4 Liberty vs ngspice |
| 7 | `make pdk demo` | `pdk_7nm/`, then Yosys and OpenSTA on a 32-bit counter and a small demo |
| 8 | `make rcx` | OpenRCX's rules: its calibration patterns, a 2-D field solve of each (`pdk/rcx_reference.py`), the rules, and a check that OpenRCX extracts the patterns as solved (needs OpenROAD; not part of `make all`) |

The device and model stages take a few minutes. Timing the library takes hours, mostly
for the flip-flops.

## The tools it needs

- **Python 3** with numpy, scipy, PyYAML and KLayout's Python module.
- **ngspice** with OSDI support, and **OpenVAF-reloaded** to compile BSIM-CMG.
- **librecell's lctime** for the timing.
- **Yosys** and **OpenSTA** for the synthesis and timing check.

## Limits

- **One corner:** tt at 25 °C. There are no ss or ff corners yet.
- **Ideal transport:** the NEGF is ballistic, with no scattering, so drive currents are an
  upper bound. Series resistance is added in the cell netlists.
- **No routing wires** in the speed numbers above. Long wires will slow real designs.
- **No DRC or LVS decks** yet. The layouts are drawn from the rules, but are not checked by a
  rule deck.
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
