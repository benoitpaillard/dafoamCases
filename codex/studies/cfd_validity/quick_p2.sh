#!/usr/bin/env bash
# +2 refinement, ±100 m domain, 8-10 deg (inside the image). $1 = snappy|mantle.
# Cap raised to 16000 (recorded in each meta.json); residual stop policy unchanged.
STUDY_LIB_ONLY=1 source /root_study/study/run_study.sh
if [[ "$1" == mantle ]]; then mesh_m m_d100_p2 100 2 || { say "mesh m_d100_p2 failed"; exit 1; }; fi
bash /root_study/study/quick_polar.sh "/root_study/study/list_p2_$1.txt"
