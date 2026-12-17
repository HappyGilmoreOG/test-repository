#!/bin/sh
# Rebuild the merged PXRF + PET11210 project.  usage: tools/build_merged.sh <PET_PXRF.L5X> <work dir>
set -e
PXRF="$1"; W="$2"; D="$(dirname "$0")/.."
mkdir -p "$W"
python3 -I "$D/tools/prosoft_map.py" "$PXRF" "$D/studio5000/PET11210_Address_Descriptors_From_Printout.csv" "$D/integration/PXRF_ProSoft_Modicon_Map.csv"
python3 -I "$D/tools/link.py" "$PXRF" "$D/integration/PXRF_ProSoft_Modicon_Map.csv" "$D/studio5000/PET11210_Address_Descriptors_From_Printout.csv" "$D/integration/PXRF_Link_BestMatch.csv"
python3 -I "$D/tools/merge.py" "$PXRF" "$D/studio5000/PET11210.L5X" "$D/integration/PXRF_Link_BestMatch.csv" "$W/1_merged.L5X" "$D/integration/Modicon_Link_Review.csv"
python3 -I "$D/tools/prune.py" "$W/1_merged.L5X" safe "$W/2_pruned.L5X" "$D/integration/PET11210_Removed_Unused_Rungs.csv"
python3 -I "$D/tools/direct.py" "$W/2_pruned.L5X" "$D/integration/PET_PXRF_with_PET11210.L5X" "$D/integration/PXRF_Direct_Changes.csv"
