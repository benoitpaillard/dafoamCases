#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$case_dir"

python3 -m py_compile runScript.py post/*.py cad/*.py
for script in ./*.sh mesh/*.sh docker/*/*.sh; do
    bash -n "$script"
done
python3 post/test_validation_policy.py

if [[ "${VALIDATE_MPHYS_SETUP:-0}" == "1" ]]; then
    python runScript.py -task setup_only
fi

echo "workflow static and validation-policy checks passed"
