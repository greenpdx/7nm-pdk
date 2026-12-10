# sub10_7nm_sc's LibreLane config. Made by pdk/package.py.
set ::env(PLACE_SITE) "site_7nm"
set ::env(WELLTAP_CELL) "TAP_X1"
set ::env(ENDCAP_CELL) "FILL_X2"
set ::env(FILL_CELLS) "FILL_X1 FILL_X2 FILL_X4 FILL_X8"
set ::env(DECAP_CELLS) "DECAP_X4 DECAP_X8"
set ::env(DIODE_CELL) "ANTENNA_X1/A"
set ::env(SYNTH_DRIVING_CELL) "INV_X2/Y"
set ::env(SYNTH_BUFFER_CELL) "BUF_X1/A/X"
set ::env(SYNTH_TIEHI_CELL) "TIEHI_X1/HI"
set ::env(SYNTH_TIELO_CELL) "TIELO_X1/LO"
set ::env(OUTPUT_CAP_LOAD) 2
set ::env(MAX_TRANSITION_CONSTRAINT) 0.1
set ::env(MAX_CAPACITANCE_CONSTRAINT) 0.02
set ::env(CTS_ROOT_BUFFER) "CLKBUF_X4"
set ::env(CTS_CLK_BUFFERS) "CLKBUF_X4"
set ::env(CELL_PAD_EXCLUDE) "TAP_* DECAP_* FILL_*"
set ::env(GPL_CELL_PADDING) 0
set ::env(DPL_CELL_PADDING) 0
set ::env(SYNTH_EXCLUDED_CELL_FILE) "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/librelane/sub10_7nm_sc/synth_exclude.cells"
set ::env(PNR_EXCLUDED_CELL_FILE) "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/librelane/sub10_7nm_sc/pnr_exclude.cells"
