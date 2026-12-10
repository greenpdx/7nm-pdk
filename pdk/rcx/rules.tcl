# OpenRCX's rules from the patterns and what the field solver says of them
# (pdk/rcx_reference.py). From the repository's top folder:
#   openroad -exit pdk/rcx/rules.tcl
read_lef pdk_7nm/libs.ref/sub10_7nm_sc/techlef/sub10_7nm_sc__nom.tlef
read_def build/rcx/patterns.def
bench_read_spef build/rcx/reference.spef
# write_rules puts its file, a log and a scratch file where it runs, and
# takes the file's name as relative to there.
cd build/rcx
write_rules -file sub10_7nm.rules
file mkdir ../../pdk_7nm/libs.tech/openrcx
file copy -force sub10_7nm.rules ../../pdk_7nm/libs.tech/openrcx/sub10_7nm.rules
