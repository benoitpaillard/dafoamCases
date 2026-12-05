#!/usr/bin/env bash
# jony1 host: native incompressible polar for the mesh choice (true 2-D, SIMPLE p0.3/U0.7/nuTilda0.7), one 6-rank stream.
R=/home/jony/dafoamRuns/codex_cfd_validity_20261202T150820Z
log=$R/logs/jony1_conv.log
say() { echo "$(date -u +%FT%TZ) $*" >> "$log"; }
run() { NP=6 bash $R/study/launch_conv.sh "$1" quick_iter.sh; while docker ps --format '{{.Names}}' | grep -q "^codex-cfd-validity-conv-$1\$"; do sleep 30; done; say "done $1"; }
say "native polar start"
for c in np_m2_a10 np_s2_a10 np_m2_a12 np_s2_a12 np_m1_a10 np_m1_a12 np_m2_a11 np_s2_a11 np_m1_a11 \
         np_m2_a13 np_s2_a13 np_m1_a13 np_m2_a9 np_s2_a9 np_m1_a9; do run $c; done
say "=== native polar done"
