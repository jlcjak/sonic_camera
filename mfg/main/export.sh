#!/usr/bin/env bash
# Regenerate SonicCam-64 main-board fabrication outputs from the canonical KiCad files.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
B="$ROOT/boards/main/soniccam_main"
O="$ROOT/mfg/main"
G="$O/gerbers"
kicad-cli version
rm -rf "$G"; mkdir -p "$G" "$O/review"

# Checks (fail on violations)
kicad-cli sch erc --output "$O/soniccam_main-erc.rpt" --format report --units mm --severity-warning --severity-error --exit-code-violations "$B.kicad_sch"
kicad-cli sch erc --output "$O/erc.json" --format json --units mm --severity-warning --severity-error "$B.kicad_sch"
kicad-cli pcb drc --output "$O/soniccam_main-drc.rpt" --format report --units mm --severity-error --refill-zones --schematic-parity --exit-code-violations "$B.kicad_pcb"
kicad-cli pcb drc --output "$O/drc.json" --format json --units mm --severity-warning --severity-error --refill-zones --schematic-parity "$B.kicad_pcb"

# Fabrication
LAYERS=F.Cu,In1.Cu,In2.Cu,B.Cu,F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts,F.Fab,B.Fab
kicad-cli pcb export gerbers --output "$G" --layers "$LAYERS" --subtract-soldermask --precision 5 \
  --crossout-DNP-footprints-on-fab-layers --sketch-DNP-footprints-on-fab-layers "$B.kicad_pcb"
kicad-cli pcb export drill --output "$G/" --format excellon --drill-origin absolute --excellon-units mm \
  --excellon-zeros-format decimal --excellon-separate-th --generate-map --map-format gerberx2 "$B.kicad_pcb"
(cd "$G" && rm -f "$O/soniccam_main_gerbers.zip" && zip -q -X "$O/soniccam_main_gerbers.zip" *)

# Assembly
kicad-cli pcb export pos --output "$O/positions_raw.csv" --format csv --units mm --side both --exclude-dnp "$B.kicad_pcb"
python3 - "$O/positions_raw.csv" "$O/soniccam_main_cpl.csv" <<'PY'
import csv, re, sys
with open(sys.argv[1], newline="") as src, open(sys.argv[2], "w", newline="") as dst:
    w = csv.writer(dst); w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
    for r in csv.DictReader(src):
        if re.fullmatch(r"(H|TP)\d+", r["Ref"]):  # mounting holes and test pads are not placed
            continue
        w.writerow([r["Ref"], r["PosX"], r["PosY"], "T" if r["Side"].strip().lower() in ("top", "front") else "B", r["Rot"]])
PY
kicad-cli sch export bom --output "$O/soniccam_main_bom.csv" \
  --fields 'Value,Reference,Footprint,MPN,Manufacturer,LCSC,${QUANTITY}' \
  --labels 'Comment,Designator,Footprint,MPN,Manufacturer,LCSC Part #,Qty' \
  --group-by 'Value,Footprint,MPN' --ref-range-delimiter '-' --exclude-dnp "$B.kicad_sch"

# Documentation / review
kicad-cli sch export pdf --output "$O/soniccam_main_schematic.pdf" "$B.kicad_sch"
kicad-cli pcb export pdf --output "$O/soniccam_main_pcb_layout.pdf" --mode-single \
  --layers F.Cu,In1.Cu,In2.Cu,B.Cu,F.Silkscreen,F.Fab,Edge.Cuts --common-layers Edge.Cuts \
  --include-border-title --drill-shape-opt 2 "$B.kicad_pcb" || \
kicad-cli pcb export pdf --output "$O/soniccam_main_pcb_layout.pdf" \
  --layers F.Cu,In1.Cu,In2.Cu,B.Cu,F.Silkscreen,F.Fab,Edge.Cuts --include-border-title "$B.kicad_pcb"
kicad-cli sch export netlist --format kicadxml --output "$O/review/netlist.xml" "$B.kicad_sch"
sed -i "s#<source>$ROOT/#<source>#" "$O/review/netlist.xml"   # keep paths repo-relative
kicad-cli pcb export step --output "$O/soniccam_main.step" --force --subst-models --no-dnp "$B.kicad_pcb"
echo EXPORT_OK
