#!/bin/bash
# usage: ./lift.sh [run.log]  -- (seed from a run's log,) lift the XBE to C
set -eo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
XBE="$ROOT/game/default.xbe"
# Code sections besides .text: the statically linked XDK libraries.
SECTIONS=XMV,D3DX,DSOUND,XNET,XONLINE,WMADEC,XACTENG,XGRPH,D3D,XPP,DOLBY
# Loops that wait on hardware: their back edges yield (RECOMP_SPIN_WAIT) and
# call stg_spin_wait_hook (recomp_manual.c).
#   0x0038D026  D3D's interrupt DPC: acks PCRTC, waits for PMC_INTR_0 bit 24
#   0x00386C68  D3D fence wait (sub_00386B30), 0x00386AE0 its latch wait
#   0x002FFAA2  DirectSound AC97 channel reset (sub_002FFA6A)
#   0x00386FCA  D3D's write-back flush (sub_00386FA0): sets PFB 0x100410 bit
#               16 and waits for it to clear; the hook clears it at once
SPIN="--spin-wait 0x0038D026 --spin-wait 0x00386C68 --spin-wait 0x00386AE0 --spin-wait 0x002FFAA2 --spin-wait 0x00386FCA"
cd "$ROOT/../xboxrecomp"
AJ=tools/disasm/output/default_analysis.json
mkdir -p tools/disasm/output
[ -f $AJ ] || py -3 -m tools.xbe_parser "$XBE" --json $AJ --quiet
if [ -n "$1" ]; then
  py -3 -m tools.seed_from_log "$ROOT/$1" "$XBE" --functions tools/disasm/output/functions.json --seeds "$ROOT/seeds/seed_functions.json" --analysis-json $AJ
fi
py -3 -m tools.disasm "$XBE" --analysis-json $AJ --text-only --extra-sections $SECTIONS --seed-functions "$ROOT/seeds/seed_functions.json" | tail -5
py -3 -m tools.func_id "$XBE" | tail -3
py -3 -m tools.abi_analysis "$XBE" | tail -3
py -3 -m tools.recomp "$XBE" --all --split 250 --back-edge-yield --cxx-eh --entry-stubs $SPIN --gen-dir "$ROOT/src/recomp/gen" --exclude-manual "$ROOT/src/recomp_manual.c" 2>&1 | tail -8
# Registers in locals per function (tools/recomp/reg_locals.py): about 17 %
# less game-thread work per frame. STG_REG_LOCALS=0 keeps the plain output.
if [ "${STG_REG_LOCALS:-1}" != 0 ]; then
  cp templates/runtime/recomp_types.h "$ROOT/src/recomp/gen/recomp_types.h"
  py -3 tools/recomp/reg_locals.py "$ROOT/src/recomp/gen"
fi
