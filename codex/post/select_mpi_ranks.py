#!/usr/bin/env python3
"""Select the fastest successful DAFoam MPI benchmark."""

import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("benchmark_dir", type=Path)
    args = parser.parse_args()

    results = []
    for path in sorted(args.benchmark_dir.glob("ranks_*.json")):
        try:
            result = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if result.get("total_seconds", 0.0) > 0.0:
            results.append(result)
    if not results:
        raise RuntimeError(f"No successful MPI benchmarks in {args.benchmark_dir}")

    results.sort(key=lambda item: item["mpi_ranks"])
    best = min(results, key=lambda item: item["total_seconds"])
    summary = {
        "selection_metric": "primal_plus_complete_response_jacobian_wall_seconds",
        "best_mpi_ranks": best["mpi_ranks"],
        "best_total_seconds": best["total_seconds"],
        "results": results,
    }
    (args.benchmark_dir / "summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    (args.benchmark_dir / "optimal_mpi_ranks").write_text(
        f"{best['mpi_ranks']}\n", encoding="utf-8"
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
