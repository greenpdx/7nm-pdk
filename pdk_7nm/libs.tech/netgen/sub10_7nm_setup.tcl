# sub10_7nm's Netgen setup, for LVS. Made by pdk/package.py. The cells' netlists carry
# their transistors as subcircuits (BSIM-CMG through OSDI) with extracted R and C; a
# design is compared cell by cell, its cells black boxes.
permute default
property default
property parallel none
set cells1 [cells list -all -circuit1]
set cells2 [cells list -all -circuit2]

# Fills, the tap and decaps only join the rails: not compared.
foreach c {1 2} {
    foreach cell [set cells$c] {
        if {[regexp {^(FILL|TAP|DECAP)_X[0-9]+$} $cell]} {
            ignore class "-circuit$c $cell"
        }
    }
}

# A cell black-boxed in LVS: its pins matched by name.
if {[model blackbox]} {
    foreach cell $cells1 {
        if {[model "-circuit1 $cell"] == "blackbox" && [lsearch $cells2 $cell] >= 0} {
            equate pins "-circuit1 $cell" "-circuit2 $cell"
        }
    }
}
