#!/bin/bash
# Regenerate schematic -> netlist -> PCB, then run ERC/DRC.
set -e
cd "$(dirname "$0")"
KC=/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli
KP=/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3
mkdir -p build
python3 scripts/gen_sch.py
$KC sch erc --severity-all -o build/erc.rpt tty28.kicad_sch >/dev/null
$KC sch export netlist --format kicadsexpr -o tty28.net tty28.kicad_sch >/dev/null
$KP scripts/gen_pcb.py 2>&1 | grep -v stdpbase
$KC pcb drc --schematic-parity --severity-all -o build/drc.rpt tty28.kicad_pcb >/dev/null || true
grep "ERC messages" build/erc.rpt
grep -E "^\*\* Found" build/drc.rpt
