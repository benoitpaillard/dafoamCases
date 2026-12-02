#!/usr/bin/env python3
"""Read-only inventory of the loaded solver image, without exporting secrets."""

from __future__ import annotations

import importlib.metadata
import json
import os
import platform
import subprocess
import sys
from pathlib import Path


def command(arguments):
    try:
        result = subprocess.run(arguments, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"error": str(error)}
    return {"exit_code": result.returncode, "stdout": result.stdout.strip(),
            "stderr": result.stderr.strip()}


def inventory():
    root = Path(os.environ.get("DAFOAM_ROOT_PATH", "/home/dafoamuser/dafoam"))
    repos = {}
    if (root / "repos").is_dir():
        for repo in sorted((root / "repos").iterdir()):
            if not (repo / ".git").exists():
                continue
            repos[repo.name] = {
                "commit": command(["git", "-C", str(repo), "rev-parse", "HEAD"]),
                "dirty_files": command(["git", "-C", str(repo), "status", "--short"]),
            }
    return {
        "python": sys.version,
        "platform": platform.platform(),
        "machine": platform.machine(),
        "openfoam_version": os.environ.get("WM_PROJECT_VERSION"),
        "packages": dict(sorted((d.metadata["Name"], d.version)
                                for d in importlib.metadata.distributions()
                                if d.metadata.get("Name"))),
        "repositories": repos,
        "commands": {
            "gmsh": command(["gmsh", "-version"]),
            "mpi": command(["mpirun", "--version"]),
            "gmsh_debian_package": command(["dpkg-query", "-W", "gmsh"]),
        },
    }


if __name__ == "__main__":
    print(json.dumps(inventory(), indent=2))
