#!/usr/bin/env python3
"""Normalize gmshToFoam patch metadata for the two-element CFD case.

gmshToFoam imports Gmsh physical surfaces as generic ``patch`` entries.  The
DAFoam turbulence boundary conditions require the airfoil surfaces themselves
to be OpenFOAM ``wall`` patches.  Changing these two metadata fields does not
alter mesh points, faces, owners, neighbours, or patch face membership.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path


EXPECTED_TYPES = {
    "inout": "patch",
    "main": "wall",
    "flap": "wall",
    "sym": "symmetry",
}


def patch_pattern(name: str) -> re.Pattern[str]:
    return re.compile(
        rf"(?ms)(^\s*{re.escape(name)}\s*$\s*\{{)(.*?)(^\s*\}})"
    )


def set_patch_type(text: str, name: str, patch_type: str) -> str:
    match = patch_pattern(name).search(text)
    if match is None:
        raise ValueError(f"boundary file is missing required patch {name!r}")
    body = match.group(2)
    type_match = re.search(r"(?m)^(\s*type\s+)[^;\s]+(\s*;)", body)
    if type_match is None:
        raise ValueError(f"patch {name!r} has no type entry")
    body = body[: type_match.start()] + type_match.group(1) + patch_type + type_match.group(2) + body[type_match.end() :]
    physical_match = re.search(
        r"(?m)^(\s*physicalType\s+)[^;\s]+(\s*;)", body
    )
    if physical_match is not None:
        body = (
            body[: physical_match.start()]
            + physical_match.group(1)
            + patch_type
            + physical_match.group(2)
            + body[physical_match.end() :]
        )
    return text[: match.start()] + match.group(1) + body + match.group(3) + text[match.end() :]


def read_patch_type(text: str, name: str) -> str | None:
    match = patch_pattern(name).search(text)
    if match is None:
        return None
    type_match = re.search(r"\btype\s+([^;\s]+)\s*;", match.group(2))
    return type_match.group(1) if type_match else None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("boundary", type=Path)
    args = parser.parse_args()

    text = args.boundary.read_text(encoding="utf-8")
    for name, patch_type in EXPECTED_TYPES.items():
        text = set_patch_type(text, name, patch_type)

    found = {name: read_patch_type(text, name) for name in EXPECTED_TYPES}
    wrong = {
        name: (found[name], expected)
        for name, expected in EXPECTED_TYPES.items()
        if found[name] != expected
    }
    if wrong:
        raise SystemExit(f"failed to normalize OpenFOAM patch types: {wrong}")

    args.boundary.write_text(text, encoding="utf-8")
    for name, patch_type in found.items():
        print(f"{name}: {patch_type}")


if __name__ == "__main__":
    main()
