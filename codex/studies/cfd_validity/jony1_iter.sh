#!/usr/bin/env bash
# jony1 host: iteration-count experiments, two 6-rank streams.
R=/home/jony/dafoamRuns/codex_cfd_validity_20261202T150820Z
log=$R/logs/jony1_conv.log
say() { echo "$(date -u +%FT%TZ) $*" >> "$log"; }
run() { NP=6 bash $R/study/launch_conv.sh "$1" quick_iter.sh; while docker ps --format '{{.Names}}' | grep -q "^codex-cfd-validity-conv-$1\$"; do sleep 30; done; say "done $1"; }
say "iteration experiments start"
( run e_c; run e_warm9; run e_d25 ) & ( run e_b9; run e_csw; run e_d100 ) & wait
say "=== iteration experiments done"
