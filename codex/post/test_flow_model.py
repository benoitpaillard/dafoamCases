#!/usr/bin/env python3
"""Flow-model switch: templates, preparation, verification and runScript wiring."""

from __future__ import annotations

import gzip
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import flow_model as fm

ROOT = Path(__file__).resolve().parents[1]
SHARED = ("0.orig/U", "0.orig/nut", "0.orig/nuTilda", "constant/turbulenceProperties", "system/controlDict")


def make_case(root):
    root = Path(root)
    shutil.copytree(ROOT / fm.TEMPLATE_DIR, root / fm.TEMPLATE_DIR)
    for relative in SHARED:
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / relative, root / relative)
    return root


def write_field(directory, name, dims, gz=False):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    text = (f"FoamFile {{ version 2.0; format binary; class volScalarField; object {name}; }}\n"
            f"dimensions [{' '.join(str(v) for v in dims)}];\ninternalField uniform 0;\n")
    if gz:
        (directory / f"{name}.gz").write_bytes(gzip.compress(text.encode(), mtime=0))
    else:
        (directory / name).write_text(text)


class SelectionTests(unittest.TestCase):
    def test_default_is_incompressible(self):
        self.assertEqual(fm.selected({}), "incompressible")
        self.assertEqual(fm.selected({"FLOW_MODEL": " Compressible "}), "compressible")
        with self.assertRaises(fm.FlowModelError):
            fm.selected({"FLOW_MODEL": "rhoCentral"})

    def test_reynolds_number_is_shared(self):
        self.assertAlmostEqual(fm.RHO0, 1.2252256827617731, places=12)
        self.assertAlmostEqual(fm.NU, 1.4605e-5, delta=1e-9)

    def test_scalings(self):
        inc, comp = fm.coefficients("incompressible"), fm.coefficients("compressible")
        self.assertEqual(inc["solver"], "DASimpleFoam")
        self.assertEqual(comp["solver"], "DARhoSimpleFoam")
        # kinematic force: CL = F/(0.5 U0^2 A); compressible keeps rho0
        self.assertEqual(inc["dynamic_pressure"], 0.5 * 50.0**2)
        self.assertAlmostEqual(comp["dynamic_pressure"], 0.5 * fm.RHO0 * 50.0**2)
        # wall-shear reference: Pa in compressible, Pa/rho0 in incompressible
        self.assertEqual(comp["tau_to_solver"], 1.0)
        self.assertAlmostEqual(inc["tau_to_solver"] * fm.RHO0, 1.0)
        self.assertEqual(inc["p_reference"], 0.0)
        self.assertEqual(comp["p_reference"], fm.P0)
        self.assertEqual(inc["p_normalization"], 1250.0)
        self.assertEqual(comp["p_normalization"], fm.P0)


class TemplateTests(unittest.TestCase):
    def test_root_case_is_the_default_model(self):
        self.assertEqual(fm.verify(ROOT, "incompressible", fields=False), [])
        for relative in fm.MODEL_FILES:
            template = ROOT / fm.TEMPLATE_DIR / "incompressible" / relative
            target = ROOT / relative
            self.assertEqual(template.is_file(), target.is_file(), relative)
            if template.is_file():
                self.assertEqual(template.read_bytes(), target.read_bytes(), relative)
        self.assertIn("application DASimpleFoam;", (ROOT / "system/controlDict").read_text())

    def test_incompressible_dictionaries(self):
        base = ROOT / fm.TEMPLATE_DIR / "incompressible"
        schemes = (base / "system/fvSchemes").read_text()
        self.assertIn("div((nuEff*dev2(T(grad(U))))) Gauss linear;", schemes)
        # the adjoint preconditioner needs div(pc) in both models (smoke test, December 2026)
        self.assertIn("div(pc) bounded Gauss upwind;", schemes)
        self.assertNotIn("rho", schemes)
        solution = (base / "system/fvSolution").read_text()
        self.assertRegex(solution, r"fields \{ p 0\.3; \}")
        self.assertRegex(solution, r"\n\s*U 0\.7;")
        self.assertRegex(solution, r'"\(nuTilda\|k\|epsilon\|omega\)" 0\.7;')
        self.assertEqual(fm.field_dimensions(base / "0.orig/p"), fm.KINEMATIC_P_DIMENSIONS)
        self.assertFalse((base / "0.orig/T").exists() or (base / "0.orig/alphat").exists())
        transport = (base / "constant/transportProperties").read_text()
        self.assertRegex(transport, r"\nPr 0\.72;")  # DATurbulenceModel reads Pr unconditionally

    def test_compressible_dictionaries_keep_the_production_values(self):
        base = ROOT / fm.TEMPLATE_DIR / "compressible"
        solution = (base / "system/fvSolution").read_text()
        self.assertIn('fields { "(p|p_rgh|rho)" 0.15; }', solution)
        self.assertRegex(solution, r"\n\s*U 0\.40;")
        self.assertIn("div(((rho*nuEff)*dev2(T(grad(U))))) Gauss linear;", (base / "system/fvSchemes").read_text())
        self.assertEqual(fm.field_dimensions(base / "0.orig/p"), fm.STATIC_P_DIMENSIONS)
        self.assertTrue((base / "0.orig/T").is_file() and (base / "0.orig/alphat").is_file())


class PrepareVerifyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.case = make_case(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_round_trip_between_models(self):
        for model, other in (("compressible", "incompressible"), ("incompressible", "compressible"),
                             ("compressible", "incompressible")):
            changed = fm.prepare(self.case, model)
            self.assertTrue(changed)
            self.assertEqual(fm.verify(self.case, model), [])
            self.assertTrue(fm.verify(self.case, other))
            self.assertEqual(fm.prepare(self.case, model), [])  # idempotent
            control = (self.case / "system/controlDict").read_text()
            self.assertIn(f"application {fm.MODELS[model]['solver']};", control)
            record = fm.provenance(self.case, model)
            self.assertTrue(record["templates_match"])
            self.assertEqual(record["solver"], fm.MODELS[model]["solver"])
        self.assertFalse((self.case / "constant/transportProperties").exists())
        self.assertTrue((self.case / "0.orig/T").is_file())

    def test_prepare_never_touches_solution_fields(self):
        fm.prepare(self.case, "compressible")
        shutil.copytree(self.case / "0.orig", self.case / "0")
        before = {p.name: p.read_bytes() for p in (self.case / "0").iterdir()}
        fm.prepare(self.case, "incompressible")
        after = {p.name: p.read_bytes() for p in (self.case / "0").iterdir()}
        self.assertEqual(before, after)
        problems = fm.verify(self.case, "incompressible")
        self.assertTrue(any("0/T exists" in item for item in problems), problems)
        self.assertTrue(any(item.startswith("0/p has dimensions") for item in problems), problems)
        with self.assertRaises(fm.FlowModelError):
            fm.require(self.case, "incompressible")
        self.assertEqual(fm.verify(self.case, "incompressible", fields=False), [])

    def test_stale_decomposed_fields_are_detected(self):
        fm.prepare(self.case, "incompressible")
        write_field(self.case / "0", "p", fm.KINEMATIC_P_DIMENSIONS, gz=True)
        self.assertEqual(fm.verify(self.case, "incompressible"), [])
        write_field(self.case / "processor0/0", "p", fm.KINEMATIC_P_DIMENSIONS)
        write_field(self.case / "processor0/0", "T", (0, 0, 0, 1, 0, 0, 0))
        problems = fm.verify(self.case, "incompressible")
        self.assertEqual(len(problems), 1)
        self.assertIn("processor0/0/T", problems[0])

    def test_local_edits_are_recorded_not_hidden(self):
        fm.prepare(self.case, "incompressible")
        solution = self.case / "system/fvSolution"
        solution.write_text(solution.read_text().replace("U 0.7;", "U 0.6;"))
        record = fm.provenance(self.case, "incompressible")
        self.assertFalse(record["templates_match"])
        self.assertEqual(record["modified_from_template"], ["system/fvSolution"])
        self.assertIn("system/fvSolution", fm.prepare(self.case, "incompressible"))

    def test_wrong_viscosity_and_schemes_are_rejected(self):
        fm.prepare(self.case, "incompressible")
        transport = self.case / "constant/transportProperties"
        transport.write_text(transport.read_text().replace("nu 1.4605e-5;", "nu 1.5e-5;"))
        schemes = self.case / "system/fvSchemes"
        schemes.write_text(schemes.read_text().replace("div((nuEff*dev2(T(grad(U)))))", "div(x)")
                           .replace("div(pc)", "div(y)"))
        problems = fm.verify(self.case, "incompressible", fields=False)
        self.assertEqual(len(problems), 3, problems)

    def test_cli_prepare_and_verify(self):
        self.assertEqual(fm.main(["prepare", "--case", str(self.case), "--model", "compressible"]), 0)
        self.assertEqual(fm.main(["verify", "--case", str(self.case), "--model", "compressible"]), 0)
        self.assertEqual(fm.main(["verify", "--case", str(self.case), "--model", "incompressible"]), 3)


class FieldModelTests(unittest.TestCase):
    def test_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            write_field(tmp / "inc", "p", fm.KINEMATIC_P_DIMENSIONS, gz=True)
            write_field(tmp / "comp", "p", fm.STATIC_P_DIMENSIONS)
            (tmp / "thermal").mkdir()
            (tmp / "thermal/T.gz").write_bytes(b"not gzip")
            (tmp / "thermal/p.gz").write_bytes(b"not gzip")
            self.assertEqual(fm.fields_model(tmp / "inc"), "incompressible")
            self.assertEqual(fm.fields_model(tmp / "comp"), "compressible")
            self.assertEqual(fm.fields_model(tmp / "thermal"), "compressible")
            self.assertIsNone(fm.fields_model(tmp / "absent"))
            self.assertEqual(fm.seed_fields("incompressible"), ("U", "p", "nuTilda", "nut"))


class IdentityTests(unittest.TestCase):
    """Least-invasive identity hooks: model-aware seed fields and property file."""

    def test_seed_fields_and_flow_files_follow_the_model(self):
        from topology import identity as ident

        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state"
            for name in ("U", "nuTilda", "nut"):
                write_field(state / "0", name, (0, 0, 0, 0, 0, 0, 0))
            write_field(state / "0", "p", fm.KINEMATIC_P_DIMENSIONS, gz=True)
            self.assertEqual(ident.state_identity(state)["missing_fields"], [])
            write_field(state / "0", "p", fm.STATIC_P_DIMENSIONS, gz=True)
            self.assertEqual(ident.state_identity(state)["missing_fields"], ["T", "alphat"])

            case = make_case(Path(tmp) / "case")
            for relative in ident.FLOW_FILES:
                (case / relative).parent.mkdir(parents=True, exist_ok=True)
                if not (case / relative).exists():
                    shutil.copy(ROOT / relative, case / relative)
            for model, present in (("compressible", "constant/thermophysicalProperties"),
                                   ("incompressible", "constant/transportProperties")):
                fm.prepare(case, model)
                flow = ident.flow_identity(case)
                self.assertEqual(flow["unknown"], [])
                self.assertIn(present, flow["files"])
                self.assertEqual(len([k for k in flow["files"] if k in ident.FLOW_PROPERTY_FILES]), 1)


class RunScriptWiringTests(unittest.TestCase):
    """runScript.py imports MPI/DAFoam, so its wiring is checked on the source text."""

    source = (ROOT / "runScript.py").read_text()

    def test_operating_point_matches(self):
        for name, value in (("U0", fm.U0), ("P0", fm.P0), ("T0", fm.T0)):
            match = re.search(rf"^{name} = ([0-9.e+-]+)$", self.source, re.MULTILINE)
            self.assertIsNotNone(match, name)
            self.assertEqual(float(match.group(1)), value)

    def test_no_hard_wired_compressible_settings(self):
        self.assertNotIn('"DARhoSimpleFoam"', self.source)
        self.assertNotIn("0.5 * RHO0 * U0**2", self.source)
        self.assertEqual(self.source.count('"scale": FORCE_COEFFICIENT_SCALE'), 2)
        self.assertIn('"tauRef": SEPARATION_TAU_REF_SOLVER', self.source)
        self.assertIn('"solverName": FLOW_COEFFICIENTS["solver"]', self.source)
        self.assertIn('"p": FLOW_COEFFICIENTS["p_normalization"]', self.source)
        self.assertIn("flow_model.verify(", self.source)


if __name__ == "__main__":
    unittest.main()
