#!/usr/bin/env bash
# Host side of the refinement-study mesh check (docs/MIGRATION.md section 11).
# Run only in a fresh source snapshot on a solver host, normally detached by
# migration/refinement_mesh_check.sh. It restores the October 5 geometry
# (handoff latest_snappy, byte-checked against the seed candidate's CAD/FFD),
# then runs `./launch.sh mesh` once per MESH_REFINEMENT_LEVEL_OFFSET inside
# the exact solver image: blockMesh, snappyHexMesh, extrudeMesh, checkMesh.
# No primal, adjoint or optimizer runs. Evidence goes to logs/refinement_meshes/.
#
#   bash migration/refinement_mesh_host.sh <seed case_state dir> [offsets...]
set -euo pipefail
case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$case_dir"
seed_state="${1:?seed case_state directory (its parent holds the seed cad/ and FFD/)}"
shift
offsets=("$@")
(( ${#offsets[@]} )) || offsets=(-1 0 1)
out=logs/refinement_meshes
mkdir -p "$out"
status() {  # state, message
    python3 - "$out/status.json" "$1" "$2" <<'PY'
import json, sys
from datetime import datetime, timezone
path, state, message = sys.argv[1:]
try:
    record = json.load(open(path))
except (OSError, ValueError):
    record = {"started_at": datetime.now(timezone.utc).isoformat()}
record.update(state=state, message=message, updated_at=datetime.now(timezone.utc).isoformat())
open(path, "w").write(json.dumps(record, indent=2) + "\n")
PY
}
trap 'status failed "exit $? at line $LINENO"' ERR
status running "restoring the seed geometry"

export DAFOAM_IMAGE="${DAFOAM_IMAGE:?exact solver image tag}"
export DAFOAM_CONTAINER_NAME=dafoam-two-element-refinement-mesh
export DAFOAM_MEMORY_LIMIT=8g DAFOAM_MEMORY_SWAP_LIMIT=8g DAFOAM_SHM_SIZE=1g
export N_PROCS=1 AUTO_DASHBOARD=0 MESH_BACKEND=snappy MESH_GEOMETRY_MODE=preserve
expected="$(python3 -c 'import json; print(json.load(open("handoff/environment.json"))["image"]["Id"])')"
actual="$(docker image inspect --format '{{.Id}}' "$DAFOAM_IMAGE")"
[[ "$actual" == "$expected" ]] || { echo "Not the exact handoff image: $actual" >&2; exit 3; }

python3 post/restore_handoff.py --checkpoint latest_snappy --restore > "$out/restore.json"
seed_candidate="$(dirname "$seed_state")"
geometry_check() {  # label -> appends a byte comparison of root CAD/FFD with the seed candidate
    python3 - "$seed_candidate" "$1" "$out/geometry_checks.jsonl" <<'PY'
import hashlib, json, sys
from pathlib import Path
seed, label, log = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
names = ("cad/main.dat", "cad/flap.dat", "cad/geometry.json", "FFD/twoElementFFD.xyz")
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
files = {n: {"root": sha(Path(n)), "seed": sha(seed / n)} for n in names}
ok = all(v["root"] and v["root"] == v["seed"] for v in files.values())
open(log, "a").write(json.dumps({"stage": label, "identical_to_seed": ok, "seed_candidate": str(seed),
                                 "files": files}) + "\n")
raise SystemExit(0 if ok else 1)
PY
}
geometry_check restored || { echo "Restored CAD/FFD differ from the seed candidate." >&2; exit 4; }

for offset in "${offsets[@]}"; do
    case "$offset" in -1) name=m1 ;; 0) name=0 ;; 1|+1) name=p1 ;; *) echo "Bad offset $offset" >&2; exit 2 ;; esac
    status running "meshing offset $offset"
    level_dir="$out/offset_$name"
    rm -rf "$level_dir"
    mkdir -p "$level_dir"
    start="$(date +%s.%N)"
    MESH_REFINEMENT_LEVEL_OFFSET="$offset" ./launch.sh mesh > "$level_dir/launch.log" 2>&1
    container_id="$(<logs/container.id)"
    exit_code="$(docker wait "$container_id")"
    end="$(date +%s.%N)"
    docker logs "$container_id" > "$level_dir/container.log" 2>&1 || true
    docker rm "$container_id" >/dev/null
    for item in logs/mesh.log logs/mesh_refinement.json logs/cad.log logs/pipeline.log; do
        [[ ! -f "$item" ]] || cp "$item" "$level_dir/"
    done
    [[ ! -d logs/mesh_refinement ]] || cp -a logs/mesh_refinement "$level_dir/effective_dict"
    [[ ! -d constant/polyMesh ]] || cp -a constant/polyMesh "$level_dir/polyMesh"
    geometry_ok=true
    geometry_check "after_offset_$name" || geometry_ok=false
    python3 - "$level_dir/run.json" "$offset" "$exit_code" "$start" "$end" "$container_id" "$geometry_ok" <<'PY'
import json, sys
path, offset, code, start, end, cid, geometry_ok = sys.argv[1:]
json.dump({"offset": int(offset), "container_exit_code": int(code), "wall_seconds": float(end) - float(start),
           "container_id": cid, "geometry_identical_to_seed_after_meshing": geometry_ok == "true",
           "command": f"MESH_REFINEMENT_LEVEL_OFFSET={offset} MESH_GEOMETRY_MODE=preserve N_PROCS=1 ./launch.sh mesh",
           "solves_run": False}, open(path, "w"), indent=2)
PY
    [[ "$geometry_ok" == true ]] || { echo "CAD/FFD changed while meshing offset $offset." >&2; exit 4; }
done
tar -C logs -czf logs/refinement_meshes_evidence.tar.gz refinement_meshes
sha256sum logs/refinement_meshes_evidence.tar.gz > logs/refinement_meshes_evidence.tar.gz.sha256
trap - ERR
status finished "meshes generated for offsets ${offsets[*]}; no solve was run"
