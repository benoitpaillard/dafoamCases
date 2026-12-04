#!/usr/bin/env bash
# Same controls as run_study.sh, for Mantle meshes; then the corrected unsteady runs.
# Runs INSIDE the image with the study root at /root_study.
STUDY_LIB_ONLY=1 source /root_study/study/run_study.sh
say "=== Mantle controls start (NP=$NP cap=$CAP)"
make_seedcase

# Phase 0b - the server-side Mantle mesh equals the mesh compared earlier (mesh_study).
mesh_m m_orig_o0 orig 0 && {
    $CFDV samemesh "$ROOT/meshes/m_orig_o0/constant/polyMesh" "$ROOT/meshes/mantle_orig/constant/polyMesh" \
        > "$ROOT/logs/m_orig_o0_vs_mesh_study.json" 2>&1
    say "m_orig_o0 vs mesh_study mantle: $(cat "$ROOT/logs/m_orig_o0_vs_mesh_study.json")"
    dafoam m_dom_orig domain m_orig_o0 "$AOA_REF" 6 0 1
}
# Phase 1 - domain: same Mantle mesh inside a graded ring out to +-L.
for L in 25 50 100 200; do
    mesh_m "m_d${L}_o0" "$L" 0 && dafoam "m_dom_d${L}" domain "m_d${L}_o0" "$AOA_REF" "$L" 0 1
done
# Phase 2 - refinement offsets -1/+1 (all near-body sizes x2 / /2).
for off in -1 1; do
    tag=$([[ $off -lt 0 ]] && echo m1 || echo p1)
    mesh_m "m_orig_${tag}" orig "$off" && dafoam "m_ref_orig_${tag}" refinement "m_orig_${tag}" "$AOA_REF" orig "$off" 1
    mesh_m "m_d100_${tag}" 100 "$off" && dafoam "m_ref_d100_${tag}" refinement "m_d100_${tag}" "$AOA_REF" 100 "$off" 1
done
# Phase 3 - polar.
for a in 11 13 17 19; do
    dafoam "m_pol_orig_a${a}" polar m_orig_o0 "$a" orig 0 0
    [[ -f "$ROOT/meshes/m_d100_o0/.ok" ]] && dafoam "m_pol_d100_a${a}" polar m_d100_o0 "$a" 100 0 0
done
# Phase 4 - native: boundary condition, 100 m domain, then unsteady (snappy rerun first, then Mantle).
native_steady m_nat_orig_io m_orig_o0 "$AOA_REF" orig 0 inletOutlet
native_steady m_nat_orig_fs m_orig_o0 "$AOA_REF" orig 0 freestream
[[ -f "$ROOT/meshes/m_d100_o0/.ok" ]] && native_steady m_nat_d100_io m_d100_o0 "$AOA_REF" 100 0 inletOutlet
mu=m_d100_p1; [[ -f "$ROOT/meshes/$mu/.ok" ]] || mu=m_d100_o0
muoff=$([[ $mu == m_d100_p1 ]] && echo 1 || echo 0)
native_steady "m_nat_${mu#m_}_io" "$mu" "$AOA_REF" 100 "$muoff" inletOutlet
native_unsteady uns_d100_p1 nat_d100_p1_io "$AOA_REF" 0.4
native_unsteady "m_uns_${mu#m_}" "m_nat_${mu#m_}_io" "$AOA_REF" 0.4
summarize
status done mantle finished
say "=== Mantle controls finished"
