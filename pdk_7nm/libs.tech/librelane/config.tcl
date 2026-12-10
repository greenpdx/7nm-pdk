# sub10 7nm: a predictive nanosheet process, which no fab makes. Made by pdk/package.py.
set ::env(PROCESS) 7
set ::env(DEF_UNITS_PER_MICRON) 4000
if { ![info exist ::env(STD_CELL_LIBRARY)] } { set ::env(STD_CELL_LIBRARY) sub10_7nm_sc }
if { ![info exist ::env(STD_CELL_LIBRARY_OPT)] } { set ::env(STD_CELL_LIBRARY_OPT) sub10_7nm_sc }
set ::env(VDD_PIN) "VDD"
set ::env(GND_PIN) "VSS"
set ::env(VDD_PIN_VOLTAGE) "0.65"
set ::env(GND_PIN_VOLTAGE) "0.00"
set ::env(SCL_POWER_PINS) "VDD"
set ::env(SCL_GROUND_PINS) "VSS"
set ::env(TECH_LEFS) "nom_* $::env(PDK_ROOT)/$::env(PDK)/libs.ref/$::env(STD_CELL_LIBRARY)/techlef/$::env(STD_CELL_LIBRARY)__nom.tlef"
set ::env(CELL_LEFS) [glob "$::env(PDK_ROOT)/$::env(PDK)/libs.ref/$::env(STD_CELL_LIBRARY)/lef/*.lef"]
set ::env(CELL_GDS) [glob "$::env(PDK_ROOT)/$::env(PDK)/libs.ref/$::env(STD_CELL_LIBRARY)/gds/*.gds"]
set ::env(CELL_SPICE_MODELS) [glob "$::env(PDK_ROOT)/$::env(PDK)/libs.ref/$::env(STD_CELL_LIBRARY)/spice/*.spice"]
set ::env(LIB) [dict create "*_ff_0p715v_n40c" "$::env(PDK_ROOT)/$::env(PDK)/libs.ref/$::env(STD_CELL_LIBRARY)/lib/sub10_7nm_ff_0p715v_n40c.lib" "*_ss_0p585v_100c" "$::env(PDK_ROOT)/$::env(PDK)/libs.ref/$::env(STD_CELL_LIBRARY)/lib/sub10_7nm_ss_0p585v_100c.lib" "*_tt_0p65v_25c" "$::env(PDK_ROOT)/$::env(PDK)/libs.ref/$::env(STD_CELL_LIBRARY)/lib/sub10_7nm_tt_0p65v_25c.lib"]
set ::env(STA_CORNERS) "nom_ff_0p715v_n40c nom_ss_0p585v_100c nom_tt_0p65v_25c"
set ::env(DEFAULT_CORNER) "nom_tt_0p65v_25c"
set ::env(TIMING_VIOLATION_CORNERS) "*"
set ::env(MAX_FANOUT_CONSTRAINT) 10
set ::env(CLOCK_UNCERTAINTY_CONSTRAINT) 0.004
set ::env(CLOCK_TRANSITION_CONSTRAINT) 0.02
set ::env(TIME_DERATING_CONSTRAINT) 5
set ::env(IO_DELAY_CONSTRAINT) 20
# Signoff: KLayout's stream-out; Magic's extraction for Netgen's LVS; OpenRCX's
# extraction of the wires for the final timing. No DRC deck yet.
set ::env(RCX_RULESETS) "nom_* $::env(PDK_ROOT)/$::env(PDK)/libs.tech/openrcx/sub10_7nm.rules"
set ::env(PRIMARY_GDSII_STREAMOUT_TOOL) "klayout"
set ::env(KLAYOUT_TECH) "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/klayout/sub10_7nm.lyt"
set ::env(KLAYOUT_PROPERTIES) "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/klayout/sub10_7nm.lyp"
set ::env(KLAYOUT_DEF_LAYER_MAP) "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/klayout/sub10_7nm.map"
set ::env(MAGICRC) "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/magic/sub10_7nm.magicrc"
set ::env(MAGIC_TECH) "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/magic/sub10_7nm.tech"
set ::env(MAGIC_PDK_SETUP) "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/magic/sub10_7nm.tcl"
set ::env(NETGEN_SETUP) "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/netgen/sub10_7nm_setup.tcl"
set ::env(TRACKS_INFO_FILE) "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/librelane/$::env(STD_CELL_LIBRARY)/tracks.info"
# Power: M1 rails, M4 straps up, M5 across.
set ::env(FP_PDN_RAIL_LAYER) M1
set ::env(FP_PDN_VERTICAL_LAYER) M4
set ::env(FP_PDN_HORIZONTAL_LAYER) M5
set ::env(FP_PDN_RAIL_OFFSET) 0
set ::env(FP_PDN_RAIL_WIDTH) 0.0135
set ::env(FP_PDN_VWIDTH) 0.108
set ::env(FP_PDN_HWIDTH) 0.108
set ::env(FP_PDN_VSPACING) 0.108
set ::env(FP_PDN_HSPACING) 0.108
set ::env(FP_PDN_VOFFSET) 1
set ::env(FP_PDN_VPITCH) 5.4
set ::env(FP_PDN_HOFFSET) 1
set ::env(FP_PDN_HPITCH) 5.4
set ::env(FP_PDN_CORE_RING_VWIDTH) 0.108
set ::env(FP_PDN_CORE_RING_HWIDTH) 0.108
set ::env(FP_PDN_CORE_RING_VSPACING) 0.108
set ::env(FP_PDN_CORE_RING_HSPACING) 0.108
set ::env(FP_PDN_CORE_RING_VOFFSET) 0.5
set ::env(FP_PDN_CORE_RING_HOFFSET) 0.5
set ::env(MACRO_BLOCKAGES_LAYER) "M1 M2 M3 M4"
# Routing: M2 up (M1 is the cells'), pins on M2 and M3, the clock from M4 (a
# quarter of M2's resistance and a seventh of M3's), and timed as such before routing.
set ::env(FP_IO_HLAYER) "M3"
set ::env(FP_IO_VLAYER) "M2"
set ::env(RT_MIN_LAYER) "M2"
set ::env(RT_MAX_LAYER) "M7"
set ::env(RT_CLOCK_MIN_LAYER) "M4"
set ::env(CLOCK_WIRE_RC_LAYERS) "M4 M5"
set ::env(SIGNAL_WIRE_RC_LAYERS) "M2 M3"
set ::env(GRT_LAYER_ADJUSTMENTS) "0.99,0,0,0,0,0,0"
set ::env(FP_TAPCELL_DIST) 5
set ::env(HEURISTIC_ANTENNA_THRESHOLD) 90
source "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/librelane/$::env(STD_CELL_LIBRARY)/config.tcl"
