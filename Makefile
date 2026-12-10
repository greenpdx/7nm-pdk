# sub10 predictive PDK: one node end to end.  make NODE=7nm all
NODE ?= 7nm
TEMP ?= 25
PY ?= python3
JOBS ?= 12
OPENROAD ?= openroad

.PHONY: all tools physics parasitics models cells sizing char checks pdk rcx demo clean

all: physics parasitics models cells char checks pdk demo

tools:                       ## BSIM-CMG source (downloaded, ECL-2.0) compiled to OSDI
	models/get_bsimcmg.sh

physics:                     ## Stage 1: NEGF I-V and C-V, cached in physics/cache
	$(PY) -m physics.run_iv $(NODE) $(TEMP) --jobs $(JOBS)

parasitics:                  ## Stage 2: field solver, series resistance, wire capacitance
	$(PY) -m parasitics.extract $(NODE)

models: tools                ## Stage 3: BSIM-CMG fit to the NEGF data
	$(PY) -m models.fit_bsimcmg $(NODE) $(TEMP)

sizing:                      ## Stage 4: NAND4 NMOS width for a balanced stack
	$(PY) -m cells.size_nand4 $(NODE)

cells:                       ## Stage 4: the library's layouts, LEF, netlists with RC, cells.json
	$(PY) -m cells.layout $(NODE)
	$(PY) -m cells.netlist $(NODE)

char:                        ## Stage 5: Liberty with lctime, every cell
	OMP_NUM_THREADS=1 $(PY) -m char.characterize $(NODE) --temp $(TEMP) --jobs $(JOBS)

checks:                      ## every cell's function; Liberty FO4 against ngspice; flip-flop function
	$(PY) -m char.check_cells $(NODE)
	$(PY) -m char.check_dff $(NODE)
	$(PY) -m char.check_fo4 char/liberty/sub10_$(NODE)_tt_*_$(TEMP)c.lib $(NODE)

pdk:                         ## Stage 7: pdk_$(NODE)/ with tech LEF, LEF, GDS, Liberty, SPICE, models
	$(PY) -m pdk.package $(NODE)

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
