#!/usr/bin/env python3
"""Decode pyOptSparse design variables using the scaler of their own run."""

from __future__ import annotations

import filecmp
import json
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[1]

# These defaults mirror runScript.py and are only a fallback for legacy
# histories that predate optimizer_settings.json.  New histories always use
# the settings archived alongside the SQLite history.
DEFAULT_DV_PHYSICAL_SCALE = {
    "patchV": np.array([0.20, 0.20]),
    "flapRotation": np.array([0.20]),
    "flapTranslation": np.array([100.0, 100.0]),
    "mainShape": np.full(14, 20.0),
    "flapShape": np.full(10, 30.0),
}

_SETTING_NAMES = {
    "patchV": "aoa",
    "flapRotation": "flap_rotation",
    "flapTranslation": "flap_translation",
    "mainShape": "main_shape",
    "flapShape": "flap_shape",
}


def _matching_archived_cycle(history: Path, root: Path):
    """Find a cycle archive when *history* is the live/root history copy."""
    pointer = root / "logs" / "staged_run_dir"
    try:
        run_root = root / pointer.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    for cycle in sorted(run_root.glob("[0-9][0-9]_joint"), reverse=True):
        archived = cycle / "OptView.hst"
        try:
            if archived.is_file() and filecmp.cmp(history, archived, shallow=False):
                return cycle
        except OSError:
            continue
    return None


def optimizer_settings_path(history, root=ROOT):
    """Return the settings file belonging to a history, if one is available."""
    history = Path(history).resolve()
    root = Path(root).resolve()
    direct = history.parent / "optimizer_settings.json"
    if direct.is_file():
        return direct

    # During a live solve OptView.hst and optimizer_settings.json both reside
    # at case root/logs.  Once complete, prefer the immutable cycle archive.
    try:
        root_history = (root / "OptView.hst").resolve()
    except OSError:
        root_history = root / "OptView.hst"
    if history == root_history:
        cycle = _matching_archived_cycle(history, root)
        if cycle is not None and (cycle / "optimizer_settings.json").is_file():
            return cycle / "optimizer_settings.json"
        live = root / "logs" / "optimizer_settings.json"
        if live.is_file():
            return live
    return None


def design_variable_scales(history, root=ROOT):
    """Return OpenMDAO/pyOptSparse scalers for the specified history."""
    scales = {name: values.copy() for name, values in DEFAULT_DV_PHYSICAL_SCALE.items()}
    settings_path = optimizer_settings_path(history, root=root)
    if settings_path is None:
        return scales
    try:
        settings = json.loads(settings_path.read_text(encoding="utf-8"))
        configured = settings["design_variable_scalers"]
        for design_name, setting_name in _SETTING_NAMES.items():
            value = float(configured[setting_name])
            if not np.isfinite(value) or value <= 0.0:
                raise ValueError(f"invalid scaler {setting_name}={value}")
            scales[design_name].fill(value)
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
        raise RuntimeError(f"Cannot decode design-variable scalers from {settings_path}: {error}") from error
    return scales


def optimizer_to_physical(record, name, scales):
    """Convert one possibly scalar-subset xuser entry to engineering units."""
    template = np.asarray(scales[name], dtype=float)
    if name not in record.get("xuser", {}):
        return np.zeros_like(template)
    scaled = np.asarray(record["xuser"][name], dtype=float)
    scale = template
    if scaled.size != scale.size:
        # Staged histories may contain only AOA rather than [velocity, AOA].
        scale = np.full(scaled.shape, float(np.ravel(scale)[-1]))
    return scaled / scale
