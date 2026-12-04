#!/usr/bin/env bash
# jony1 host: wait for the exact image, then run the Mantle +1 convergence study in phases
# (12 physical cores): hot (12 ranks) -> v0+v3 (6+6) -> v1+v2 (6+6).
R=/home/jony/dafoamRuns/codex_cfd_validity_20261202T150820Z
img=dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh
log=$R/logs/jony1_conv.log
say() { echo "$(date -u +%FT%TZ) $*" >> "$log"; }
until docker image inspect $img >/dev/null 2>&1; do sleep 60; done
say "image present: $(docker image inspect $img --format '{{.Id}}' | cut -c8-19)"
phase() {  # NP variant...
    local np=$1; shift
    for v in "$@"; do rm -rf "$R/cases/conv_m_d100_p1_a8_$v"; NP=$np bash $R/study/launch_conv.sh "$v" quick_conv.sh; done
    say "started $* (NP=$np)"
    while docker ps --format '{{.Names}}' | grep -q '^codex-cfd-validity-conv-'; do sleep 60; done
    say "finished $*"
}
phase 12 hot
phase 6 v0 v3
phase 6 v1 v2
say "=== all done"
