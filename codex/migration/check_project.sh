#!/usr/bin/env bash
set -euo pipefail
case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$case_dir"
python3 -m py_compile runScript.py cad/*.py post/*.py post/topology/*.py mesh/structured/*.py mesh/mantle/*.py migration/*.py migration/topology/*.py tasks/*.py
for script in ./*.sh legacy/*.sh mesh/*.sh mesh/structured/*.sh docker/*/*.sh migration/*.sh tasks/*.sh; do
    bash -n "$script"
done
for test in post/test_*.py; do
    PYTHONPATH="$case_dir:$case_dir/post${PYTHONPATH:+:$PYTHONPATH}" python3 "$test"
done
if [[ -f handoff/manifest.json ]]; then
    python3 post/restore_handoff.py
fi
echo "Static checks, all lightweight regression scripts, and bundle verification passed."
