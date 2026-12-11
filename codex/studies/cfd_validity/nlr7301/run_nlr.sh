#!/usr/bin/env bash
# Inside the image (study root /root_study): NLR7301 scheme validation (user decision 2026-12-07 "NLR7301").
# Meshes (Mantle +1 and +2 family, ring +-100 m), then the case queue, NLR_PARALLEL cases of N_PROCS ranks.
#   +1: alpha 6, 10, 12, 13.1, 14.1, 15.1 x luv/lust/cubic (cap 20000)
#   +2: alpha 6, 10, 13.1, 14.1 x luv/lust (cap 30000)
# Measured (data/polar.csv): CL 2.41 @6.0, 2.88 @10.1, 3.07 @12.1, 3.15 @13.1, 3.19 @14.1, 2.03 @15.1 (stall).
S=/root_study/study/nlr7301
# User resource limit, 2026-12-08: two concurrent cases, eight ranks each.
export N_PROCS=8
NLR_PARALLEL=2
bash "$S/quick_nlr_mesh.sh" || exit 1
{
  for s in luv lust cubic; do for a in 6 10 12 13.1 14.1 15.1; do echo "nlr_m_d100_p1 $a $s 20000"; done; done
  for s in luv lust; do for a in 6 10 13.1 14.1; do echo "nlr_m_d100_p2_g0.20 $a $s 30000"; done; done
} | xargs -P "$NLR_PARALLEL" -L1 bash -c 'END=$4 bash '"$S"'/quick_nlr.sh "$1" "$2" "$3"' _
echo "NLR queue finished $(date -u +%FT%TZ)" >> /root_study/logs/driver.log
