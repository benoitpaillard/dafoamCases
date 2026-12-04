#!/usr/bin/env bash
# Push a source snapshot + Oct 5 seed to jony3 and start the study detached in
# the exact solver image. Returns immediately. Usage: ./launch_jony3.sh
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
codex="$(cd "$here/../.." && pwd)"
host="${STUDY_HOST:-jony3}"
image="dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh"
image_id="9ad739b9ae4c"
np="${N_PROCS:-16}"
mem="${STUDY_MEMORY:-32g}"
ts="$(date -u +%Y%m%dT%H%M%SZ)"
root="/home/jony/dafoamRuns/codex_cfd_validity_$ts"
name="codex-cfd-validity-$ts"
seed="$codex/handoff_20261009/restart/snappy_control_20261005/candidate"

# Preflight on the host: image, disk, no other study container.
ssh "$host" bash -s <<EOF
set -e
docker image inspect $image --format '{{.Id}}' | grep -q $image_id || { echo "image missing or different"; exit 3; }
free=\$(df -Pk ~ | awk 'NR==2{print int(\$4/1048576)}')
echo "free disk: \${free} GiB"; (( free >= 20 )) || { echo "less than 20 GiB free"; exit 3; }
free -g | sed -n 2p
if docker ps --format '{{.Names}}' | grep -q '^codex-cfd-validity-'; then echo "a study container is already running"; exit 4; fi
mkdir -p $root/src $root/seed $root/study $root/logs
EOF

# Verify the Oct 5 bundle before shipping it.
python3 - "$codex/handoff_20261009/manifest.json" "$codex" <<'PY'
import hashlib, json, sys
from pathlib import Path
m = json.load(open(sys.argv[1])); base = Path(sys.argv[2]) / "handoff_20261009"
files = m.get("files") or m.get("entries") or []
bad = 0
for f in files:
    p = base / f["path"]
    if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest() != f["sha256"]:
        bad += 1; print("BAD", f["path"])
print(f"bundle files checked: {len(files)}, bad: {bad}")
sys.exit(1 if bad or not files else 0)
PY

rsync -a --delete \
    --exclude 'logs/' --exclude 'handoff/' --exclude 'handoff_20261009/' --exclude '.venv/' \
    --exclude '__pycache__/' --exclude 'processor*/' --exclude 'postProcessing/' --exclude 'stages/' \
    --exclude 'checkpoints/' --exclude 'studies/mesh_study/runs/' --exclude 'studies/cfd_validity/' \
    --exclude 'dRdWColoring_*' --exclude '*.tar*' \
    "$codex/" "$host:$root/src/"
rsync -a "$seed/cad" "$seed/FFD" "$seed/case_state" "$host:$root/seed/"
rsync -a "$here/cfdv.py" "$here/run_study.sh" "$host:$root/study/"
git -C "$codex" rev-parse HEAD > "$here/.last_launch_commit" 2>/dev/null || true
git -C "$codex" status --porcelain -- . | ssh "$host" "cat > $root/logs/source_git_status.txt"
ssh "$host" "echo $(git -C "$codex" rev-parse HEAD) > $root/logs/source_commit.txt"

cid=$(ssh "$host" bash -s <<EOF
set -e
gid=\$(docker run --rm $image getent group dafoamuser | awk -F: '{print \$3}')
docker run -d --name $name \
    --memory $mem --memory-swap $mem --shm-size 8g \
    --user \$(id -u):\$(id -g) --group-add \$gid \
    --env HOME=/home/dafoamuser --env MPLCONFIGDIR=/tmp/matplotlib \
    --env OMP_NUM_THREADS=1 --env OPENBLAS_NUM_THREADS=1 --env MKL_NUM_THREADS=1 --env MALLOC_ARENA_MAX=2 \
    --env N_PROCS=$np --env STUDY_ROOT=/root_study \
    --volume $root:/root_study --workdir /root_study \
    --entrypoint bash $image -c 'bash /root_study/study/run_study.sh > /root_study/logs/container.out 2>&1'
EOF
)
record="$here/launch_record.json"
cat > "$record" <<EOF
{
  "launched_utc": "$ts",
  "host": "$host",
  "root": "$root",
  "container": "$name",
  "container_id": "$cid",
  "image": "$image",
  "image_id_prefix": "$image_id",
  "n_procs": $np,
  "memory_cap": "$mem",
  "source_commit": "$(git -C "$codex" rev-parse HEAD)",
  "seed": "handoff_20261009/restart/snappy_control_20261005/candidate"
}
EOF
echo "launched $name on $host"; cat "$record"
echo "status: $here/status.sh"
