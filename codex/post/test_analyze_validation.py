#!/usr/bin/env python3
"""Regression tests for mapped-branch versus cold-start validation policy."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
import contextlib
import io
import os

from primal_stopping import GUARD_PREFIX, PrimalStoppingBoundary, stopping_settings
from test_primal_stopping import (
    COORDS, PROBE, SEED, ScriptedSolver, SolverCapture, make_boundary, native_scenario, stop_text,
    warm_state,
)


SCRIPT = Path(__file__).with_name("analyze_validation.py")


class AnalyzeValidationTests(unittest.TestCase):
    def test_end_time_marker_follows_the_recorded_cap(self):
        from analyze_validation import reached_end_time
        text = "\nTime = 4000\n"
        self.assertTrue(reached_end_time(text, 4000))
        self.assertFalse(reached_end_time(text, 8000))
        self.assertTrue(reached_end_time("\nTime = 8000\n", 8000))

    def test_native_cl_stop_replaces_residual_gate_with_explicit_basis(self):
        _, policy = stopping_settings("run_model", {"PRIMAL_MODE": "strict"}, 4000)
        report = self.run_analysis({}, {"CL": 3.4, "stall_probe_enabled": True, "primal_stopping": policy},
                                   strict_log_text=native_scenario() + native_scenario(3.3))
        self.assertTrue(report["validated"])
        self.assertEqual(report["strict_residual"]["convergence_basis"], "cl_only")
        self.assertEqual(report["cl_only_convergence"]["checks"]["continuity"]["status"], "failed")

    def test_mixed_residual_and_cl_stops_are_explicit(self):
        _, policy = stopping_settings("run_model", {"PRIMAL_MODE": "strict"}, 4000)
        report = self.run_analysis({}, {"CL": 3.4, "stall_probe_enabled": True, "primal_stopping": policy},
                                   strict_log_text=native_scenario(residual=True) + native_scenario(3.3))
        self.assertTrue(report["validated"])
        self.assertEqual(report["strict_residual"]["convergence_basis"], "mixed_residual_cl")
        self.assertEqual(report["strict_residual"]["scenario_convergence_bases"], ["residual", "cl_only"])
        self.assertEqual(report["cl_only_convergence"]["checks"]["residual"]["status"], "not_converged")

    def test_native_stop_requires_all_scenarios_and_guard_success(self):
        _, policy = stopping_settings("run_model", {"PRIMAL_MODE": "strict"}, 4000)
        for text in (native_scenario(), native_scenario() + native_scenario(iteration=4000, accepted=False)):
            report = self.run_analysis({}, {"CL": 3.4, "stall_probe_enabled": True, "primal_stopping": policy},
                                       strict_log_text=text, extra_args=("--allow-force-stable-strict",))
            self.assertFalse(report["validated"])

    def test_residual_stops_remain_valid_with_cl_stopping_enabled(self):
        _, policy = stopping_settings("run_model", {"PRIMAL_MODE": "strict"}, 4000)
        report = self.run_analysis({}, {"CL": 3.4, "stall_probe_enabled": True, "primal_stopping": policy},
                                   strict_log_text=native_scenario(residual=True) + native_scenario(3.3, residual=True))
        self.assertTrue(report["validated"])
        self.assertEqual(report["strict_residual"]["convergence_basis"], "residual")
        self.assertEqual(report["strict_residual"]["scenario_convergence_bases"], ["residual", "residual"])

    def test_posthoc_fallback_cannot_override_native_iteration_cap(self):
        from primal_stopping import GUARD_PREFIX
        _, policy = stopping_settings("run_model", {"PRIMAL_MODE": "strict"}, 4000)
        text = (self.stable_scenario(3.4) + GUARD_PREFIX + '{"accepted": false}\n' +
                self.stable_scenario(3.3) + GUARD_PREFIX + '{"accepted": false}\n')
        report = self.run_analysis({}, {"CL": 3.4, "stall_probe_enabled": True, "primal_stopping": policy},
                                   strict_log_text=text, extra_args=("--allow-force-stable-strict",))
        self.assertTrue(report["strict_residual"]["force_stability"]["satisfied"])
        self.assertFalse(report["validated"])

    @staticmethod
    def boundary_log(policy, sequence, **boundary_args):
        """Log of the real boundary driving a scripted solver: native text,
        continuation lines, then the runtime guard record, scenario by scenario."""
        output = io.StringIO()
        records = []

        def reporter(record):
            records.append(record)
            print(GUARD_PREFIX + json.dumps(record, allow_nan=False), flush=True)

        class PrintingSolver(ScriptedSolver):
            def solvePrimal(self):
                status = super().solvePrimal()
                print(self.last_text, end="")
                for value in ("CL: %.11f final: %.11f" % (self.cl, self.cl),):
                    print(value)
                return status

        script = [step for _, steps in sequence for step in steps]
        solver = PrintingSolver(script)
        # A certified warm high-lift seed; the probe scenario owns the lower angle.
        boundary = PrimalStoppingBoundary(solver, policy, reporter, seed_state=warm_state(SEED),
                                          owner_resolver=lambda: solver.owner,
                                          capture=lambda: SolverCapture(solver), **boundary_args)
        with tempfile.TemporaryDirectory() as temporary:
            old = os.getcwd()
            os.chdir(temporary)
            try:
                with contextlib.redirect_stdout(output):
                    for angle, _ in sequence:
                        solver.owner = "high_lift" if angle == SEED else "stall_probe"
                        boundary.setSolverInput("aero_vol_coords", "volCoord", len(COORDS), COORDS,
                                                [0] * len(COORDS))
                        boundary.setSolverInput("patchV", "patchVelocity", 2, [50.0, angle], [0, 0])
                        boundary.solvePrimal()
            finally:
                os.chdir(old)
        return output.getvalue(), records

    def strict_policy(self):
        return stopping_settings("run_model", {"PRIMAL_MODE": "strict"}, 4000)[1]

    def validate_boundary_log(self, text, policy):
        return self.run_analysis({}, {"CL": 3.4, "stall_probe_enabled": True, "primal_stopping": policy},
                                 strict_log_text=text)

    def test_october_5_residual_primary_is_accepted_with_recorded_criteria(self):
        policy = self.strict_policy()
        text, records = self.boundary_log(policy, [
            (SEED, [(1245, 3.39469314901, stop_text(1245))]),
            (PROBE, [(2786, 3.36565790257, stop_text(2786))])])
        report = self.validate_boundary_log(text, policy)
        strict = report["strict_residual"]
        self.assertTrue(report["validated"])
        self.assertEqual(strict["convergence_basis"], "residual")
        self.assertEqual(strict["scenario_terminating_criteria"], ["residual", "residual"])
        self.assertEqual(strict["scenario_convergence_bases"], ["residual", "residual"])
        self.assertEqual(strict["scenario_criterion_violations"], [[], []])
        self.assertEqual([x["status"] for x in (c["continuity"] for c in strict["scenario_co_requirements"])],
                         ["not_required", "not_required"])
        self.assertEqual(strict["scenario_angle_change"][1]["rule_applied"], "residual_required")

    def test_cl_stop_then_continued_probe_gives_mixed_basis_across_merged_invocations(self):
        policy = self.strict_policy()
        text, records = self.boundary_log(policy, [
            (SEED, [(101, 3.39472, stop_text(101, "cl"))]),
            (PROBE, [(289, 3.3397, stop_text(289, "cl")), (1500, 3.36566, stop_text(1500, "residual"))])])
        report = self.validate_boundary_log(text, policy)
        strict = report["strict_residual"]
        self.assertEqual([r["invocations"] for r in records], [1, 2])
        self.assertEqual(len(report["cl_only_convergence"]["scenarios"]), 2)
        self.assertTrue(report["validated"])
        self.assertEqual(strict["convergence_basis"], "mixed_residual_cl")
        self.assertEqual(strict["scenario_terminating_criteria"], ["cl", "residual"])
        self.assertEqual(strict["scenario_convergence_bases"], ["cl_only", "residual"])
        self.assertEqual(report["cl_only_convergence"]["terminating_criteria"], ["cl", "residual"])

    def test_boundary_rejection_of_an_iteration_cap_or_endless_probe_fails_validation(self):
        policy = self.strict_policy()
        text, _ = self.boundary_log(policy, [
            (SEED, [(1245, 3.3947, stop_text(1245))]),
            (PROBE, [(4000, 3.34, stop_text(4000, "cap"))])])
        report = self.validate_boundary_log(text, policy)
        self.assertFalse(report["validated"])
        self.assertEqual(report["strict_residual"]["scenario_terminating_criteria"], ["residual", "iteration_cap"])
        self.assertIsNone(report["strict_residual"]["convergence_basis"])
        endless = [(300 + i, 3.34, stop_text(300 + i, "cl")) for i in range(60)]
        text, records = self.boundary_log(policy, [
            (SEED, [(1245, 3.3947, stop_text(1245))]), (PROBE, endless)])
        self.assertFalse(self.validate_boundary_log(text, policy)["validated"])
        self.assertEqual(records[-1]["rejection_reason"], "transition_requires_residual")

    def test_october_7_probe_stop_recorded_as_accepted_cl_is_rejected_by_the_report(self):
        """Defense in depth: even a record that accepted the pilot's probe stop fails."""
        policy = self.strict_policy()
        pilot = stop_text(289, "cl", std=9.31510427546e-05, slope=7.41729762782e-07)
        record = {"accepted": True, "criterion": "cl", "iteration": 289, "basis": "cl_only",
                  "angle_change": {"rule_applied": "residual_required"},
                  "co_requirements": {"satisfied": True}}
        text = (native_scenario(iteration=101) .replace(GUARD_PREFIX + '{"accepted": true}',
                GUARD_PREFIX + json.dumps({"accepted": True, "criterion": "cl",
                                           "angle_change": {"rule_applied": "cl_allowed"},
                                           "co_requirements": {"satisfied": True}}))
                + "Starting time loop\n" + pilot.split("Starting time loop\n", 1)[1]
                + "CL: 3.33972858387 final: 3.33972858387\n" + GUARD_PREFIX + json.dumps(record) + "\n")
        report = self.validate_boundary_log(text, policy)
        self.assertFalse(report["validated"])
        self.assertIn("cl_stop_on_angle_change_solve",
                      report["strict_residual"]["scenario_criterion_violations"][1])

    def test_failed_co_requirement_in_a_guard_record_rejects_the_scenario(self):
        policy = self.strict_policy()
        failing = {"accepted": True, "criterion": "cl", "angle_change": {"rule_applied": "cl_allowed"},
                   "co_requirements": {"continuity": {"status": "failed"}, "satisfied": False}}
        text = native_scenario(accepted=True).replace(
            GUARD_PREFIX + '{"accepted": true}', GUARD_PREFIX + json.dumps(failing))
        text += native_scenario(3.3, residual=True, criterion="residual")
        report = self.validate_boundary_log(text, policy)
        self.assertFalse(report["validated"])
        self.assertEqual(report["strict_residual"]["scenario_criterion_violations"][0], ["co_requirement_failed"])

    def test_historical_pilot_report_keeps_its_interpretation(self):
        policy = self.strict_policy()
        for key in ("angle_change_rule", "angle_input_name", "angle_input_index", "angle_tolerance_deg",
                    "seed_angle_deg", "seed_angle_source", "max_invocations", "co_requirements"):
            policy.pop(key)
        policy.update(schema_version=1, slope_tolerance_per_iteration=1e-6)
        text = (native_scenario().replace("1e-8 satisfied the prescribed tolerance 1e-7",
                                          "7e-7 satisfied the prescribed tolerance 1e-6")
                + native_scenario(3.34, iteration=289).replace(
                    "1e-8 satisfied the prescribed tolerance 1e-7", "7e-7 satisfied the prescribed tolerance 1e-6"))
        report = self.validate_boundary_log(text, policy)
        self.assertTrue(report["validated"])
        self.assertEqual(report["strict_residual"]["convergence_basis"], "cl_only")
        self.assertEqual(report["strict_residual"]["scenario_convergence_bases"], ["cl_only", "cl_only"])
        self.assertEqual(report["strict_residual"]["scenario_criterion_violations"], [[], []])

    def run_analysis(self, cold, strict, strict_log_text=None, extra_args=()):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            cold_log = root / "cold.log"
            cold_json = root / "cold.json"
            strict_log = root / "strict.log"
            strict_json = root / "strict.json"
            output = root / "validation.json"
            cold_log.write_text(
                "CL: 2.0 final: 2.0 std: 0.0 slope: 0.0\nFunctions max std\n",
                encoding="utf-8",
            )
            strict_log.write_text(
                strict_log_text
                if strict_log_text is not None
                else "Minimal residual 1e-08 satisfied\n",
                encoding="utf-8",
            )
            cold_json.write_text(json.dumps(cold), encoding="utf-8")
            strict_json.write_text(json.dumps(strict), encoding="utf-8")
            subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--cold-log",
                    str(cold_log),
                    "--cold-result",
                    str(cold_json),
                    "--strict-log",
                    str(strict_log),
                    "--strict-result",
                    str(strict_json),
                    "--iteration",
                    "1",
                    "--optimizer-cl",
                    "4.1",
                    "--output",
                    str(output),
                    *extra_args,
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            return json.loads(output.read_text(encoding="utf-8"))

    @staticmethod
    def stable_scenario(start):
        lines = ["Starting time loop"]
        for index in range(8):
            value = start + index * 1.0e-5
            lines.extend(
                [
                    f"Time = {3300 + index * 100}",
                    "U0 initRes: 2e-7 finalRes: 1e-8 nIters: 2",
                    "U1 initRes: 2e-7 finalRes: 1e-8 nIters: 2",
                    "he initRes: 4e-7 finalRes: 2e-8 nIters: 2",
                    "p initRes: 3e-7 finalRes: 2e-8 nIters: 2",
                    "Time step continuity errors : sum local = 1e-7",
                    "nuTilda initRes: 2e-6 finalRes: 2e-7 nIters: 2",
                    f"CL: {value} final: {value}",
                ]
            )
        return "\n".join(lines) + "\n"

    def test_unbounded_alternative_cold_branch_does_not_veto_strict_branch(self):
        report = self.run_analysis(
            {
                "CL": 2.0,
                "CD": 1.0,
                "main_separation": 0.9,
                "flap_separation": 0.8,
                "main_separation_limit": 0.3,
                "flap_separation_limit": 0.3,
            },
            {
                "CL": 4.0,
                "CD": 0.4,
                "main_separation": 0.01,
                "flap_separation": 0.05,
                "main_separation_limit": 0.3,
                "flap_separation_limit": 0.3,
                "lift_slope_margin": 0.02,
                "lift_slope_margin_limit": 0.0,
            },
        )
        self.assertTrue(report["validated"])
        self.assertFalse(report["cold_strict_cl_consistent"])
        self.assertTrue(report["separation_satisfied"])

    def test_strict_branch_physical_gate_remains_authoritative(self):
        report = self.run_analysis(
            {"CL": 4.0, "CD": 0.4},
            {
                "CL": 4.1,
                "CD": 0.45,
                "main_separation": 0.4,
                "flap_separation": 0.05,
                "main_separation_limit": 0.3,
                "flap_separation_limit": 0.3,
                "lift_slope_margin": 0.02,
                "lift_slope_margin_limit": 0.0,
            },
        )
        self.assertFalse(report["validated"])
        self.assertFalse(report["separation_satisfied"])

    def test_monitored_skewness_gates_the_strict_state(self):
        strict = {"CL": 4.1, "CD": 0.45, "lift_slope_margin": 0.02, "lift_slope_margin_limit": 0.0,
                  "mesh_skewness": 1.0086, "mesh_skewness_limit": 7.5,
                  "mesh_nonortho": 39.98, "mesh_nonortho_limit": 74.0}
        report = self.run_analysis({"CL": 4.0, "CD": 0.4}, strict)
        self.assertTrue(report["validated"])
        self.assertTrue(report["mesh_quality_checks"]["mesh_skewness"]["available"])
        report = self.run_analysis({"CL": 4.0, "CD": 0.4}, {**strict, "mesh_skewness": 7.6})
        self.assertFalse(report["validated"])
        self.assertFalse(report["mesh_quality_satisfied"])

    def test_results_without_mesh_quality_fields_remain_analyzable(self):
        report = self.run_analysis({"CL": 4.0, "CD": 0.4},
                                   {"CL": 4.1, "CD": 0.45, "lift_slope_margin": 0.02, "lift_slope_margin_limit": 0.0})
        self.assertTrue(report["validated"])
        self.assertFalse(report["mesh_quality_checks"]["mesh_skewness"]["available"])

    def test_two_scenario_force_stability_can_replace_narrow_residual_marker(self):
        log = self.stable_scenario(4.0) + self.stable_scenario(3.98)
        report = self.run_analysis(
            {"CL": 2.0, "CD": 1.0},
            {
                "CL": 4.00007,
                "CD": 0.4,
                "main_separation": 0.01,
                "flap_separation": 0.05,
                "main_separation_limit": 0.3,
                "flap_separation_limit": 0.3,
                "lift_slope_margin": 0.02,
                "lift_slope_margin_limit": 0.0,
            },
            strict_log_text=log,
            extra_args=("--allow-force-stable-strict",),
        )
        self.assertTrue(report["validated"])
        self.assertEqual(report["strict_residual"]["convergence_basis"], "force_stability")

    def test_force_stability_requires_both_scenarios(self):
        unstable = self.stable_scenario(4.0).replace(
            "CL: 4.00007 final: 4.00007", "CL: 4.1 final: 4.1"
        )
        report = self.run_analysis(
            {"CL": 2.0, "CD": 1.0},
            {"CL": 4.0, "CD": 0.4},
            strict_log_text=unstable + self.stable_scenario(3.98),
            extra_args=("--allow-force-stable-strict",),
        )
        self.assertFalse(report["validated"])

    def test_cl_only_convergence_is_separate_from_full_validation(self):
        log = (self.stable_scenario(4.0) + self.stable_scenario(3.98)).replace(
            "sum local = 1e-7", "sum local = 0.1").replace("U0 initRes: 2e-7", "U0 initRes: 0.1")
        report = self.run_analysis({"CL": 2.0}, {"CL": 4.0, "stall_probe_enabled": True}, strict_log_text=log,
                                   extra_args=("--cl-diagnostic-method", "legacy_printed_tail"))
        self.assertTrue(report["cl_only_convergence"]["converged"])
        self.assertEqual(report["cl_only_convergence"]["diagnostic_method"], "legacy_printed_tail")
        self.assertFalse(report["validated"])
        self.assertEqual(report["cl_only_convergence"]["checks"]["continuity"]["status"], "failed")
        self.assertIn("CL-only converged", report["cl_only_convergence"]["summary"])

    def test_default_report_is_cadence_independent_and_labels_sparse_history_inconclusive(self):
        # Eight printed samples 100 iterations apart cannot resolve a 500-iteration window at the declared
        # spacing: the default method says so instead of calling it converged. Validation is unchanged.
        log = (self.stable_scenario(4.0) + self.stable_scenario(3.98)).replace(
            "sum local = 1e-7", "sum local = 0.1")
        report = self.run_analysis({"CL": 2.0}, {"CL": 4.0, "stall_probe_enabled": True}, strict_log_text=log)
        cl_only = report["cl_only_convergence"]
        self.assertEqual(cl_only["diagnostic_method"], "iteration_window_v2")
        self.assertEqual(cl_only["label"], "inconclusive")
        self.assertFalse(cl_only["converged"])
        self.assertIn("CL-only inconclusive", cl_only["summary"])
        self.assertIn("sampled:sample_spacing_exceeds_resolution", cl_only["scenarios"][0]["cl_window"]["reasons"])
        self.assertEqual(cl_only["legacy_comparison"]["converged"], True)


if __name__ == "__main__":
    unittest.main()
