#!/usr/bin/env python3
"""Flow-model switch: incompressible ``DASimpleFoam`` (default) or compressible ``DARhoSimpleFoam``.

``FLOW_MODEL=incompressible|compressible`` selects the model (user decision,
December 2026: the production chain is incompressible; the compressible model
stays reproducible). The model-specific case files live in
``flow_models/<model>/`` and are authoritative:

* ``prepare`` materializes them into the case root (``0.orig/``, ``constant/``,
  ``system/fvSchemes``, ``system/fvSolution``, the ``application`` entry of
  ``system/controlDict``) and deletes the other model's exclusive files. It never
  touches ``0/`` or any checkpoint: solution fields of the other model must be
  regenerated from ``0.orig`` or restored from a checkpoint of the same model.
* ``verify`` checks that a case (including its current ``0/`` fields) matches a
  model without changing anything; ``runScript.py`` refuses to start otherwise.
  DASimpleFoam silently solves an energy equation whenever ``0/T`` is readable,
  so a stale ``T`` is an error, not a warning.

Unit facts (DAFoam v5.1 sources in the solver image): in incompressible mode
``DATurbulenceModel::rho()`` returns one and ``p`` is kinematic, so the force
function (``p*Sf + Sf & devRhoReff``) and the wall-shear softplus function
(``n & devRhoReff``) are kinematic (m^4/s^2 and m^2/s^2). Coefficients are
therefore scaled by ``1/(0.5*U0^2*A)`` and the Pa-valued separation reference
is divided by ``RHO0``. Stdlib only: the workflow calls it outside MPI.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL = "incompressible"
TEMPLATE_DIR = "flow_models"

# Operating point shared by both models (runScript.py keeps the same values).
U0 = 50.0
P0 = 101325.0
T0 = 288.15
R_AIR = 287.0
MU = 1.7894e-5
RHO0 = P0 / (R_AIR * T0)
NU = MU / RHO0

KINEMATIC_P_DIMENSIONS = (0, 2, -2, 0, 0, 0, 0)
STATIC_P_DIMENSIONS = (1, -1, -2, 0, 0, 0, 0)

MODELS = {
    "compressible": {
        "solver": "DARhoSimpleFoam",
        "density_factor": RHO0,
        "p_dimensions": STATIC_P_DIMENSIONS,
        "p_reference": P0,
        "property_file": "constant/thermophysicalProperties",
        "seed_fields": ("U", "p", "T", "nuTilda", "nut", "alphat"),
        "laplacian_div": "div(((rho*nuEff)*dev2(T(grad(U)))))",
    },
    "incompressible": {
        "solver": "DASimpleFoam",
        "density_factor": 1.0,
        "p_dimensions": KINEMATIC_P_DIMENSIONS,
        "p_reference": 0.0,
        "property_file": "constant/transportProperties",
        "seed_fields": ("U", "p", "nuTilda", "nut"),
        "laplacian_div": "div((nuEff*dev2(T(grad(U)))))",
    },
}
# Every file that differs between the models; a file absent from a model's
# template directory is removed from the case when that model is prepared.
MODEL_FILES = (
    "0.orig/p",
    "0.orig/T",
    "0.orig/alphat",
    "constant/thermophysicalProperties",
    "constant/transportProperties",
    "system/fvSchemes",
    "system/fvSolution",
)
THERMAL_FIELDS = ("T", "alphat")
PRECONDITIONER_DIV = "div(pc)"
CONTROL_DICT = "system/controlDict"
RECORD = "logs/flow_model.json"


class FlowModelError(ValueError):
    """The case does not match the selected flow model."""


def selected(environ=None):
    environ = os.environ if environ is None else environ
    name = (environ.get("FLOW_MODEL") or DEFAULT_MODEL).strip().lower()
    if name not in MODELS:
        raise FlowModelError(f"FLOW_MODEL must be one of {sorted(MODELS)}; got {name!r}")
    return name


def coefficients(model):
    """Solver-side scalings for ``model`` (see the module docstring for the units)."""
    spec = MODELS[model]
    density = spec["density_factor"]
    return {
        "model": model,
        "solver": spec["solver"],
        # Density included in DAFoam's force/wall-shear integrals.
        "density_factor": density,
        "dynamic_pressure": 0.5 * density * U0**2,
        # Pa -> solver units for a wall-shear reference.
        "tau_to_solver": density / RHO0,
        "p_reference": spec["p_reference"],
        "p_normalization": P0 if model == "compressible" else 0.5 * U0**2,
    }


# -- file helpers ----------------------------------------------------------

def _read(path):
    path = Path(path)
    data = path.read_bytes()
    if path.suffix == ".gz":
        data = gzip.decompress(data)
    return data


def _field_path(directory, name):
    directory = Path(directory)
    for candidate in (directory / name, directory / f"{name}.gz"):
        if candidate.is_file():
            return candidate
    return None


def field_dimensions(path):
    """Dimension set of an OpenFOAM field file (the header is ASCII even for binary data)."""
    try:
        head = _read(path)[:4096].decode("latin-1")
    except (OSError, EOFError):  # unreadable or not really gzip: unknown, never guessed
        return None
    match = re.search(r"^\s*dimensions\s*\[([^\]]*)\]", head, re.MULTILINE)
    if not match:
        return None
    try:
        values = tuple(int(round(float(item))) for item in match.group(1).split())
    except ValueError:
        return None
    return values + (0,) * (7 - len(values)) if len(values) in (5, 7) else None


def fields_model(directory):
    """Model a field directory belongs to: p dimensions first, else thermal fields, else ``None``."""
    directory = Path(directory)
    if not directory.is_dir():
        return None
    p_path = _field_path(directory, "p")
    if p_path is not None:
        dims = field_dimensions(p_path)
        for name, spec in MODELS.items():
            if dims == spec["p_dimensions"]:
                return name
    if any(_field_path(directory, name) for name in THERMAL_FIELDS):
        return "compressible"
    if p_path is not None:
        return "incompressible"
    return None


def seed_fields(model):
    return MODELS[model]["seed_fields"]


def _template_root(case, template_root=None):
    for candidate in (template_root, Path(case) / TEMPLATE_DIR, ROOT / TEMPLATE_DIR):
        if candidate is not None and (Path(candidate) / DEFAULT_MODEL).is_dir():
            return Path(candidate)
    raise FlowModelError(f"No {TEMPLATE_DIR}/ template directory for case {case}")


def _sha(path):
    path = Path(path)
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


_APPLICATION = re.compile(r"^(\s*application\s+)([^;\s]+)(\s*;)", re.MULTILINE)


# -- prepare / verify --------------------------------------------------------

def prepare(case, model, template_root=None):
    """Materialize ``model``'s files into ``case``; returns the changed paths. Never touches ``0/``."""
    case = Path(case)
    templates = _template_root(case, template_root) / model
    changed = []
    for relative in MODEL_FILES:
        source, target = templates / relative, case / relative
        if source.is_file():
            if not target.is_file() or target.read_bytes() != source.read_bytes():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
                changed.append(relative)
        elif target.exists():
            target.unlink()
            changed.append(relative + " (removed)")
    control = case / CONTROL_DICT
    if control.is_file():
        text = control.read_text()
        updated = _APPLICATION.sub(lambda m: m.group(1) + MODELS[model]["solver"] + m.group(3), text, count=1)
        if updated != text:
            control.write_text(updated)
            changed.append(CONTROL_DICT + " (application)")
    return changed


def _check_fields(directory, model, label):
    problems = []
    directory = Path(directory)
    if not directory.is_dir():
        return problems
    spec = MODELS[model]
    p_path = _field_path(directory, "p")
    if p_path is None:
        problems.append(f"{label}/p is missing")
    else:
        dims = field_dimensions(p_path)
        if dims != spec["p_dimensions"]:
            problems.append(f"{label}/p has dimensions {dims}, {model} needs {spec['p_dimensions']}")
    for name in THERMAL_FIELDS:
        present = _field_path(directory, name) is not None
        if model == "incompressible" and present:
            problems.append(f"{label}/{name} exists: DASimpleFoam would solve an energy equation")
        if model == "compressible" and not present:
            problems.append(f"{label}/{name} is missing for DARhoSimpleFoam")
    return problems


def _transport_nu(path):
    match = re.search(r"^\s*nu\s+(?:\[[^\]]*\]\s*)?([-+0-9.eE]+)\s*;", Path(path).read_text(), re.MULTILINE)
    return float(match.group(1)) if match else None


def verify(case, model, fields=True):
    """List every mismatch between ``case`` and ``model`` (empty: consistent). Read-only."""
    case = Path(case)
    spec = MODELS[model]
    other = next(name for name in MODELS if name != model)
    problems = []
    if not (case / spec["property_file"]).is_file():
        problems.append(f"{spec['property_file']} is missing")
    if (case / MODELS[other]["property_file"]).is_file():
        problems.append(f"{MODELS[other]['property_file']} belongs to the {other} model")
    if model == "incompressible" and (case / spec["property_file"]).is_file():
        nu = _transport_nu(case / spec["property_file"])
        if nu is None or abs(nu / NU - 1.0) > 1.0e-3:
            problems.append(f"transportProperties nu={nu} differs from mu/rho0={NU:.5g}")
    schemes = case / "system/fvSchemes"
    schemes_text = schemes.read_text() if schemes.is_file() else ""
    # div(pc): first-order scheme of the adjoint preconditioner (DAResidual*::calcPCMatWithFvMatrix,
    # DASpalartAllmarasFv3); its absence only fails at the first adjoint, after the primal.
    for key in (spec["laplacian_div"], PRECONDITIONER_DIV):
        if key not in schemes_text:
            problems.append(f"system/fvSchemes lacks {key}")
    problems += _check_fields(case / "0.orig", model, "0.orig")
    if fields:
        problems += _check_fields(case / "0", model, "0")
        processors = sorted(case.glob("processor[0-9]*"))
        if processors:
            problems += _check_fields(processors[0] / "0", model, f"{processors[0].name}/0")
    return problems


def require(case, model, fields=True):
    problems = verify(case, model, fields)
    if problems:
        raise FlowModelError(
            f"Case {Path(case).resolve()} does not match FLOW_MODEL={model}:\n  - "
            + "\n  - ".join(problems)
            + f"\nRun `python3 post/flow_model.py prepare --model {model}` for the static files; solution "
            "fields of another model must be regenerated from 0.orig or restored from a checkpoint of this model.")


def provenance(case, model, template_root=None):
    """Record of the active model: solver, scalings, case-file digests and template agreement."""
    case = Path(case)
    try:
        templates = _template_root(case, template_root) / model
    except FlowModelError:
        templates = None
    files, modified = {}, []
    for relative in MODEL_FILES:
        digest = _sha(case / relative)
        if digest is None:
            continue
        files[relative] = digest
        if templates is None or digest != _sha(templates / relative):
            modified.append(relative)
    record = {
        "schema_version": 1,
        **coefficients(model),
        "U0": U0,
        "rho0": RHO0,
        "nu": NU if model == "incompressible" else None,
        "mu": MU,
        "p0_pa": P0 if model == "compressible" else None,
        "T0_k": T0 if model == "compressible" else None,
        "case_files_sha256": files,
        "templates_match": templates is not None and not modified,
        "modified_from_template": modified,
        "fields_model": fields_model(case / "0"),
    }
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("action", choices=("prepare", "verify", "show"))
    parser.add_argument("--case", type=Path, default=Path("."))
    parser.add_argument("--model", default=None, help="default: $FLOW_MODEL or incompressible")
    parser.add_argument("--static-only", action="store_true", help="verify: ignore 0/ and processor fields")
    args = parser.parse_args(argv)
    try:
        model = selected({"FLOW_MODEL": args.model} if args.model else None)
        if args.action == "prepare":
            changed = prepare(args.case, model)
            print(f"FLOW_MODEL={model} ({MODELS[model]['solver']}): "
                  + (", ".join(changed) if changed else "case files already match"))
            require(args.case, model, fields=False)
        elif args.action == "verify":
            require(args.case, model, fields=not args.static_only)
            print(f"FLOW_MODEL={model}: case is consistent")
        else:
            print(json.dumps(provenance(args.case, model), indent=2))
    except FlowModelError as error:
        print(error, file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
