#!/usr/bin/env bash
# jony1 host: incompressible checks, two 6-rank streams. A starts now; B starts when the compressible v0 ends.
R=/home/jony/dafoamRuns/codex_cfd_validity_20261202T150820Z
log=$R/logs/jony1_conv.log
say() { echo "$(date -u +%FT%TZ) $*" >> "$log"; }
run() { NP=6 bash $R/study/launch_conv.sh "$1" quick_inc.sh; while docker ps --format '{{.Names}}' | grep -q "^codex-cfd-validity-conv-$1\$"; do sleep 30; done; say "done $1"; }
streamA() { for c in m1_a m1_c s2_c; do run $c; done; }
streamB() { while docker ps --format '{{.Names}}' | grep -q '^codex-cfd-validity-conv-v0$'; do sleep 60; done; say "v0 finished"; for c in m1_b m2_c; do run $c; done; }
say "incompressible checks start"
streamA & streamB & wait
say "=== incompressible checks done"
