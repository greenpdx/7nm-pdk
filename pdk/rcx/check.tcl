# The patterns extracted with the rules, to set beside the reference
# (pdk/check_rcx.py). From the repository's top folder:
#   openroad -exit pdk/rcx/check.tcl
read_lef pdk_7nm/libs.ref/sub10_7nm_sc/techlef/sub10_7nm_sc__nom.tlef
read_def build/rcx/patterns.def
define_process_corner -ext_model_index 0 X
extract_parasitics -ext_model_file pdk_7nm/libs.tech/openrcx/sub10_7nm.rules -cc_model 12 -max_res 0 -context_depth 10 -coupling_threshold 0.1
write_spef build/rcx/extracted.spef
