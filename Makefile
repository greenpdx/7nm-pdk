# sub10 predictive PDK: one node end to end.  make NODE=7nm all
NODE ?= 7nm
TEMP ?= 25
CORNERS ?= tt ss ff
CORNER_TEMPS ?= -40 100
PY ?= python3
JOBS ?= 12
OPENROAD ?= openroad

.PHONY: all tools physics parasitics models cells sizing char checks macros sram sram-native pdk drc rcx demo clean

all: physics parasitics models cells char checks macros pdk drc demo

tools:                       ## BSIM-CMG source (downloaded, ECL-2.0) compiled to OSDI
	models/get_bsimcmg.sh

physics:                     ## Stage 1: NEGF I-V and C-V, cached in physics/cache
	$(PY) -m physics.run_iv $(NODE) $(TEMP) --jobs $(JOBS)
	for t in $(CORNER_TEMPS); do $(PY) -m physics.run_iv $(NODE) $$t --jobs $(JOBS) --gate-from $(TEMP) || exit 1; done

parasitics:                  ## Stage 2: field solver, series resistance, wire capacitance
	$(PY) -m parasitics.extract $(NODE)

models: tools                ## Stage 3: BSIM-CMG fit to the NEGF data, then its temperature dependence; a file for each corner; the 1.8 V thick-oxide transistor
	$(PY) -m models.fit_bsimcmg $(NODE) $(TEMP)
	$(PY) -m models.fit_temperature $(NODE) $(CORNER_TEMPS)
	$(PY) -m models.io_device $(NODE)

sizing:                      ## Stage 4: NAND4 NMOS width for a balanced stack
	$(PY) -m cells.size_nand4 $(NODE)

cells:                       ## Stage 4: the library's layouts, LEF, netlists with RC, cells.json
	$(PY) -m cells.layout $(NODE)
	$(PY) -m cells.netlist $(NODE)

char:                        ## Stage 5: Liberty with lctime, every cell, in each corner
	for c in $(CORNERS); do OMP_NUM_THREADS=1 $(PY) -m char.characterize $(NODE) --corner $$c --jobs $(JOBS) || exit 1; done

checks:                      ## every cell's function; Liberty FO4 against ngspice; flip-flop function; the corners against each other; the delay cells
	$(PY) -m char.check_cells $(NODE)
	for c in $(CORNERS); do $(PY) -m char.check_dff $(NODE) $$c || exit 1; done
	for l in char/liberty/sub10_$(NODE)_*.lib; do $(PY) -m char.check_fo4 $$l $(NODE) || exit 1; done
	$(PY) -m char.check_corners $(NODE)
	OMP_NUM_THREADS=1 $(PY) -m char.check_delay $(NODE)

macros:                      ## Stage 6: the oscillators, the reset and the fuse array simulated; their LEF, GDS, Verilog, Liberty
	OMP_NUM_THREADS=1 MACRO_JOBS=$(JOBS) $(PY) -m macros.ring
	OMP_NUM_THREADS=1 MACRO_JOBS=$(JOBS) $(PY) -m macros.por
	OMP_NUM_THREADS=1 MACRO_JOBS=$(JOBS) $(PY) -m macros.fuse
	$(PY) -m macros.views
	$(PY) -m macros.check_views

sram:                        ## the memory macro in each corner: every access, timing and power, then LEF, GDS, Verilog, Liberty (needs ptm22-pdk beside this folder, or PTM22_PDK; hours; not part of all)
	for c in $(CORNERS); do SRAM_CORNER=$$c OMP_NUM_THREADS=1 $(PY) -m sram.dual cases JOBS=$(JOBS) || exit 1; \
	  SRAM_CORNER=$$c OMP_NUM_THREADS=1 $(PY) -m sram.dual char JOBS=$(JOBS) || exit 1; done
	$(PY) -m sram.views

sram-native:                 ## the memory drawn on this node from scratch: the cell array and the periphery's blocks checked, the 512 x 32 placed, routed and checked (rules, layout against netlist, layouts broken on purpose, supply drop), an extracted macro simulated and every access, timing and power from the extracted wires in each corner, then its views beside the scaled macro's (needs ptm22-pdk; many hours; not part of all)
	$(PY) -m sram.check 8 8 pairs
	$(PY) -m sram.periphery
	OMP_NUM_THREADS=1 $(PY) -m sram.macro
	OMP_NUM_THREADS=1 $(PY) -m sram.native wires
	for c in $(CORNERS); do SRAM_CORNER=$$c OMP_NUM_THREADS=1 $(PY) -m sram.check_array || exit 1; \
	  SRAM_CORNER=$$c OMP_NUM_THREADS=1 $(PY) -m sram.check_macro || exit 1; \
	  SRAM_CORNER=$$c OMP_NUM_THREADS=1 $(PY) -m sram.native cases JOBS=$(JOBS) || exit 1; \
	  SRAM_CORNER=$$c OMP_NUM_THREADS=1 $(PY) -m sram.native char JOBS=$(JOBS) || exit 1; done
	$(PY) -m sram.views_native

pdk:                         ## Stage 7: pdk_$(NODE)/ with tech LEF, LEF, GDS, Liberty, SPICE, models
	$(PY) -m pdk.package $(NODE)

drc:                         ## the design rules as a KLayout deck, run on every layout and on wrong ones it must reject
	$(PY) -m pdk.drc $(NODE)

rcx:                         ## OpenRCX's rules: its patterns, the field solver's reference, the rules, a check
	$(OPENROAD) -exit pdk/rcx/patterns.tcl
	$(PY) pdk/rcx_reference.py pdk_$(NODE)/libs.tech/openrcx/stack.json build/rcx/patterns.def build/rcx/reference.spef --jobs $(JOBS)
	$(OPENROAD) -exit pdk/rcx/rules.tcl
	$(OPENROAD) -exit pdk/rcx/check.tcl
	$(PY) pdk/check_rcx.py

demo: pdk                    ## Stage 7: Yosys maps a 32-bit counter (and ptm22's demo); OpenSTA: area, Fmax
	$(PY) -m pdk.check_sta $(NODE)

clean:
	rm -rf char/build models/osdi models/vendor
