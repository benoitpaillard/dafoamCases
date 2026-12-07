#!/usr/bin/env bash
# Inside the image: Mantle meshes of NLR7301 with the exact codex +1 / +2 family settings
# (mantle_family.py offsets 1 and 2, grade 0.20 at +2, graded ring to +-100 m, stitched), so the
# scheme comparison on this validation case uses the same mesh family as the codex reference.
# The study's mesh_study copy only swaps geometry/ (prepare_geometry.py); boxes, wake and layer
# settings are the codex ones (main TE x=0.944, flap TE x=1.202 lie inside the near/wake boxes).
STUDY_LIB_ONLY=1 source /root_study/study/run_study.sh
ms="$ROOT/mesh_study_nlr7301"
if [[ ! -f "$ms/.ok" ]]; then
    rm -rf "$ms"; cp -a "$ROOT/mesh_study" "$ms"; rm -rf "$ms/runs" "$ms/geometry"
    python3 "$STUDY/nlr7301/prepare_geometry.py" "$ms/geometry" && touch "$ms/.ok"
fi
export MESH_STUDY="$ms"
mesh_m nlr_m_d100_p1 100 1
MANTLE_GRADE=0.20 mesh_m nlr_m_d100_p2_g0.20 100 2
