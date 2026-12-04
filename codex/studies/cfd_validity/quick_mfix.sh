#!/usr/bin/env bash
# Inside the image. Mantle +2 (d100) with the size gradient raised just enough for the outer edge to reach
# 0.25 m (perfect stitch to the ring). Base grades 0.20/0.22/0.24 -> effective 0.050/0.055/0.060 (family: 0.045).
# The smallest that meshes runs the production list 8/9/10 deg (N_PROCS, cap 16000).
STUDY_LIB_ONLY=1 source /root_study/study/run_study.sh
GS=(${MFIX_GS:-0.20})
for g in "${GS[@]}"; do ( MANTLE_GRADE=$g mesh_m "m_d100_p2_g$g" 100 2 ) & done; wait
for g in "${GS[@]}"; do
    if [[ -f "$ROOT/meshes/m_d100_p2_g$g/.ok" ]]; then
        say "mfix: production with base grade $g"
        for a in 8 9 10; do dafoam "m_pol_d100_p2g${g}_a$a" polar_p2fix "m_d100_p2_g$g" "$a" 100 2 0 </dev/null; done
        say "=== mfix finished (grade $g)"; exit 0
    fi
done
say "=== mfix: no grade meshed"
