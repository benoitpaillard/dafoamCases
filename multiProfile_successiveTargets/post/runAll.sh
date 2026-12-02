#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

ROOT=".."
CL_MIN="2.5"
CL_MAX="4.0"
BIN_WIDTH="0.05"
INCLUDES=()

usage() {
    cat <<'EOF'
Usage: ./runAll.sh [options]

Options:
  -i, --include FOLDER  Include only this folder below ROOT (repeatable).
  -r, --root FOLDER     Root folder to scan (default: ..).
      --cl-min VALUE    Minimum CL, inclusive (default: 2.5).
      --cl-max VALUE    Maximum CL, exclusive (default: 4.0).
      --bin-width VALUE CL bin width (default: 0.05).
  -h, --help            Show this help.

Examples:
  ./runAll.sh --include ratios032026
  ./runAll.sh -i oldRatios -i rearNaca0009
  ./runAll.sh --root /path/to/case --include ratio1.0
EOF
}

while (($#)); do
    case "$1" in
        -i|--include)
            [[ $# -ge 2 ]] || { echo "Missing folder after $1" >&2; exit 2; }
            INCLUDES+=("$2")
            shift 2
            ;;
        -r|--root)
            [[ $# -ge 2 ]] || { echo "Missing folder after $1" >&2; exit 2; }
            ROOT="$2"
            shift 2
            ;;
        --cl-min)
            [[ $# -ge 2 ]] || { echo "Missing value after $1" >&2; exit 2; }
            CL_MIN="$2"
            shift 2
            ;;
        --cl-max)
            [[ $# -ge 2 ]] || { echo "Missing value after $1" >&2; exit 2; }
            CL_MAX="$2"
            shift 2
            ;;
        --bin-width)
            [[ $# -ge 2 ]] || { echo "Missing value after $1" >&2; exit 2; }
            BIN_WIDTH="$2"
            shift 2
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

COLLECT_ARGS=("$ROOT" "combined_CL_CD.csv")
for folder in "${INCLUDES[@]}"; do
    COLLECT_ARGS+=(--include "$folder")
done

python3 collect_logs.py "${COLLECT_ARGS[@]}"
python3 best_by_bin.py combined_CL_CD.csv best_by_CL_bin.csv "$CL_MIN" "$CL_MAX" "$BIN_WIDTH"
python3 best_by_ratio.py combined_CL_CD.csv best_by_ratio_and_CL_bin.csv "$CL_MIN" "$CL_MAX" "$BIN_WIDTH"
MPLBACKEND="${MPLBACKEND:-Agg}" python3 plot_cd_finesse_by_ratio.py best_by_ratio_and_CL_bin.csv cd.png finesse.png
