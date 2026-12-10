# OpenRCX's calibration patterns for the 7 nm node: wires of each metal at a range of
# spacings, over, under and between the other layers. From the repository's
# top folder:  openroad -exit pdk/rcx/patterns.tcl
read_lef pdk_7nm/libs.ref/sub10_7nm_sc/techlef/sub10_7nm_sc__nom.tlef
bench_wires -len 20 -all
file mkdir build/rcx
write_def build/rcx/patterns.def
