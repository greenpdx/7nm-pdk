#!/bin/sh
# Download BSIM-CMG 111 (ECL-2.0, University of California) from the OpenVAF test suite
# and compile it to OSDI for ngspice. The source is not kept in this repository.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
src="$here/vendor/bsimcmg"
url=https://raw.githubusercontent.com/OpenVAF/OpenVAF-Reloaded/mob/integration_tests/BSIMCMG
mkdir -p "$src" "$here/osdi"
for f in LICENSE.txt NOTICE.txt bsimcmg.va bsimcmg_body.include bsimcmg_checking.include \
         bsimcmg_initialization.include bsimcmg_macros.include bsimcmg_noise.include \
         bsimcmg_parameters.include bsimcmg_variables.include common_defs.include; do
    [ -s "$src/$f" ] || curl -sSfL -o "$src/$f" "$url/$f"
done
"${OPENVAF:-openvaf-r}" "$src/bsimcmg.va" -o "$here/osdi/bsimcmg.osdi"
echo "built $here/osdi/bsimcmg.osdi"
