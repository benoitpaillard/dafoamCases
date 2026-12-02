#!/usr/bin/env python3
"""Regression cases for CL-only convergence and honest diagnostic status."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from analyze_cl_convergence import (METHOD_LEGACY, V2_DEFAULTS, analyze_cl_convergence as analyze_v2_default,
                                    attach_adjoint_status, record_adjoint_check)
from primal_stopping import POLICY_PREFIX, stopping_settings
from test_primal_stopping import native_scenario


def analyze_cl_convergence(log_text, **kwargs):
    """The October 5 printed-tail definition, named explicitly (historical reports stay legacy)."""
    return analyze_v2_default(log_text, method=METHOD_LEGACY, **kwargs)


def scenario(values=None, quality=False):
    values = values if values is not None else [3.4 + i * 1e-5 for i in range(8)]
    lines = ["Starting time loop"]
    for i, value in enumerate(values):
        lines += [f"Time = {100 * (i + 1)}", f"CL: {value} final: {value}"]
        if quality:
            lines += ["p initRes: 0.01 finalRes: 0.001 nIters: 5",
                      "Time step continuity errors : sum local = 0.2"]
    return "\n".join(lines) + "\n"


class LegacyPrintedTailTests(unittest.TestCase):
    """Semantics of the schema-1 report, unchanged and explicitly labeled legacy."""

    def test_native_dense_history_can_converge_before_eight_printed_samples(self):
        _, policy = stopping_settings("run_model", {"PRIMAL_MODE": "strict"}, 4000)
        report = analyze_cl_convergence(POLICY_PREFIX + json.dumps(policy) + "\n" + native_scenario())
        self.assertTrue(report["converged"])
        self.assertEqual((report["diagnostic_method"], report["schema_version"], report["legacy"]),
                         (METHOD_LEGACY, 1, True))
        self.assertFalse(report["scenarios"][0]["printed_CL_tail_stable"])
        self.assertEqual(report["scenarios"][0]["native_CL_stopping"]["method"], "native_cl_std_slope")
        self.assertEqual(report["checks"]["continuity"]["status"], "failed")

    def test_native_primary_stop_cannot_hide_an_unconverged_probe(self):
        _, policy = stopping_settings("run_model", {"PRIMAL_MODE": "strict"}, 4000)
        text = POLICY_PREFIX + json.dumps(policy) + "\n" + native_scenario() + native_scenario(iteration=4000, accepted=False)
        self.assertFalse(analyze_cl_convergence(text, required_scenarios=2)["converged"])

    def test_cl_can_converge_with_bad_quality_and_no_adjoint(self):
        log = scenario(quality=True) + "Primal solution failed!\n"
        report = analyze_cl_convergence(log)
        self.assertTrue(report["converged"])
        self.assertEqual(report["convergence_basis"], "cl_only")
        self.assertEqual(report["checks"]["residual"]["status"], "not_converged")
        self.assertEqual(report["checks"]["continuity"]["status"], "failed")
        self.assertEqual(report["checks"]["adjoint"]["status"], "not_checked")
        self.assertIn("CL-only converged", report["summary"])
        self.assertTrue(all(not report["checks"][key]["required"] for key in ("residual", "continuity", "adjoint")))

    def test_missing_checks_are_explicit(self):
        report = analyze_cl_convergence(scenario())
        self.assertTrue(report["converged"])
        self.assertEqual(report["checks"]["residual"]["status"], "not_checked")
        self.assertEqual(report["checks"]["continuity"]["status"], "not_checked")

    def test_nonfinite_quality_diagnostics_do_not_hide_behind_earlier_values(self):
        for value in ("nan", "inf", "bad"):
            log = scenario() + ("Minimal residual 1e-8 satisfied\n"
                                "Time step continuity errors : sum local = 1e-8, global = 0\n"
                                f"Minimal residual {value} satisfied\n"
                                f"Time step continuity errors : sum local = {value}, global = 0\n")
            report = analyze_cl_convergence(log)
            self.assertTrue(report["converged"])
            self.assertEqual(report["checks"]["residual"]["status"], "not_converged")
            self.assertEqual(report["checks"]["continuity"]["status"], "failed")
            json.dumps(report, allow_nan=False)

    def test_continuity_value_with_comma_is_parsed(self):
        report = analyze_cl_convergence(scenario() + "Time step continuity errors : sum local = 1e-8, global = 0\n")
        self.assertEqual(report["checks"]["continuity"]["status"], "passed")

    def test_drifting_cl_is_not_converged(self):
        report = analyze_cl_convergence(scenario([3.4 + i * .02 for i in range(8)]))
        self.assertFalse(report["converged"])

    def test_probe_instability_is_not_hidden_by_primary(self):
        report = analyze_cl_convergence(scenario() + scenario([3.3 + i * .02 for i in range(8)]), required_scenarios=2)
        self.assertFalse(report["converged"])

    def test_missing_or_short_scenario_is_not_ignored(self):
        self.assertFalse(analyze_cl_convergence(scenario(), required_scenarios=2)["converged"])
        self.assertFalse(analyze_cl_convergence(scenario() + scenario([3.3]), required_scenarios=2)["converged"])

    def test_nonfinite_cl_rejected_without_invalid_json(self):
        for value in ("nan", "inf", "bad", "1e309"):
            report = analyze_cl_convergence(scenario([3.4] * 7 + [value]))
            self.assertFalse(report["converged"])
            json.dumps(report, allow_nan=False)

    def test_overflow_in_statistics_is_rejected(self):
        for window in (3, 8):
            report = analyze_cl_convergence(scenario([1e308] * window), window=window)
            self.assertFalse(report["converged"])
            json.dumps(report, allow_nan=False)

    def test_failed_adjoint_does_not_veto_cl_convergence(self):
        report = analyze_cl_convergence(scenario())
        record_adjoint_check(report, "failed")
        self.assertTrue(report["converged"])
        self.assertIn("adjoint: failed", report["summary"])

    def test_skipped_adjoint_is_not_marked_successful(self):
        report = {"restartable": True, "cl_only_convergence": analyze_cl_convergence(scenario())}
        attach_adjoint_status(report, required=False, exit_status=0)
        self.assertIsNone(report["adjoint_succeeded"])
        self.assertFalse(report["adjoint_restart_verified"])
        self.assertEqual(report["adjoint_status"], "not_run")

    def test_completed_adjoint_status_is_recorded(self):
        report = {"restartable": True, "cl_only_convergence": analyze_cl_convergence(scenario())}
        attach_adjoint_status(report, required=True, exit_status=0)
        self.assertTrue(report["adjoint_restart_verified"])
        self.assertEqual(report["cl_only_convergence"]["checks"]["adjoint"]["status"], "passed")

    def test_invalid_tolerances_rejected(self):
        for value in (0, -1, float("nan")):
            with self.assertRaises(ValueError):
                analyze_cl_convergence(scenario(), range_limit=value)

    def test_cli_writes_cl_only_label_and_unperformed_checks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "run.log").write_text(scenario(quality=True))
            result = subprocess.run([sys.executable, str(Path(__file__).with_name("analyze_cl_convergence.py")),
                                     "--log", str(root / "run.log"), "--output", str(root / "status.json"), "--adjoint-not-run",
                                     "--method", METHOD_LEGACY],
                                    check=True, text=True, capture_output=True)
            self.assertIn("CL-only converged", result.stdout)
            self.assertIn("adjoint: not_run", result.stdout)
            self.assertTrue(json.loads((root / "status.json").read_text())["converged"])

    def test_cli_reports_provided_adjoint_log(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "run.log").write_text(scenario())
            (root / "adjoint.log").write_text("PetscConvergedReason: 2\nResidual tolerance satisfied, solution finished!\n")
            subprocess.run([sys.executable, str(Path(__file__).with_name("analyze_cl_convergence.py")),
                            "--log", str(root / "run.log"), "--output", str(root / "status.json"),
                            "--adjoint-log", str(root / "adjoint.log"), "--method", METHOD_LEGACY],
                           check=True, capture_output=True)
            self.assertEqual(json.loads((root / "status.json").read_text())["checks"]["adjoint"]["status"], "passed")

    def test_cli_adjoint_failure_after_success_marker_is_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "run.log").write_text(scenario())
            (root / "adjoint.log").write_text("PetscConvergedReason: 2\nResidual tolerance satisfied, solution finished!\nPrimal solution failed!\n")
            subprocess.run([sys.executable, str(Path(__file__).with_name("analyze_cl_convergence.py")),
                            "--log", str(root / "run.log"), "--output", str(root / "status.json"),
                            "--adjoint-log", str(root / "adjoint.log"), "--method", METHOD_LEGACY],
                           check=True, capture_output=True)
            report = json.loads((root / "status.json").read_text())
            self.assertTrue(report["converged"])
            self.assertEqual(report["checks"]["adjoint"]["status"], "failed")

    def test_cli_adjoint_success_after_recovered_preparation_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "run.log").write_text(scenario())
            (root / "adjoint.log").write_text("FOAM FATAL ERROR: already decomposed\nPetscConvergedReason: 2\nResidual tolerance satisfied, solution finished!\n")
            subprocess.run([sys.executable, str(Path(__file__).with_name("analyze_cl_convergence.py")),
                            "--log", str(root / "run.log"), "--output", str(root / "status.json"),
                            "--adjoint-log", str(root / "adjoint.log"), "--method", METHOD_LEGACY],
                           check=True, capture_output=True)
            self.assertEqual(json.loads((root / "status.json").read_text())["checks"]["adjoint"]["status"], "passed")



# -- iteration-window (v2) method --------------------------------------------------------------------

import hashlib  # noqa: E402

import cl_reporting_replay as replay  # noqa: E402
from analyze_cl_convergence import (METHOD_V2, native_window, sampled_window,  # noqa: E402
                                    window_statistics)
from primal_log import solve_groups  # noqa: E402
from primal_stopping import CONTINUE_PREFIX, GUARD_PREFIX  # noqa: E402

FIXTURE_DIR = replay.FIXTURES
DENSE_CASES = ("oct7_residual_control", "t01_confirmation", "p3mm_mapped", "m3mm_capped")


def v2(log_text, **kwargs):
    return analyze_v2_default(log_text, **kwargs)


def dense_log(values, *, interval=1, policy=None, std=None, slope=None, extra="", cd=None):
    """One invocation: iteration i prints values[i-1]; the solver prints 1, every interval and the last."""
    lines = [POLICY_PREFIX + json.dumps(policy)] if policy else []
    lines += ["Starting time loop", ""]
    last = len(values)
    for i, value in enumerate(values, 1):
        if i == 1 or i == last or i % interval == 0:
            lines += [f"Time = {i}", f"CL: {value} final: {value}"]
            if cd is not None:
                lines.append(f"CD: {cd(i)} final: {cd(i)}")
    tail = f"CL: {values[-1]} final: {values[-1]}"
    if std is not None:
        tail += f" std: {std} slope: {slope}"
    lines += [f"Time = {last}", tail, "End", extra]
    return "\n".join(lines) + "\n"


def case_sets(case):
    sets = {}
    for index, solve in enumerate(case["solves"]):
        sets.setdefault(solve["file"], []).append(index)
    return sets


def labels(report):
    return [scenario["label"] for scenario in report["scenarios"]]


class WindowStatisticsTests(unittest.TestCase):
    def test_uniform_trend_gives_exact_relative_slope_per_iteration(self):
        x = list(range(0, 501, 10))
        y = [3.4 + 2e-7 * t for t in x]
        stats = window_statistics(x, y)
        self.assertAlmostEqual(stats["relative_slope_per_iteration"], 2e-7 / stats["mean_CL"], places=15)
        self.assertAlmostEqual(stats["relative_range"], (y[-1] - y[0]) / stats["mean_CL"], places=15)

    def test_slope_per_iteration_does_not_depend_on_spacing(self):
        y = lambda t: 3.4 + 1e-7 * t + 1e-5 * ((t // 25) % 2)
        dense = window_statistics(list(range(501)), [y(t) for t in range(501)])
        sparse = window_statistics(list(range(0, 501, 25)), [y(t) for t in range(0, 501, 25)])
        self.assertAlmostEqual(dense["relative_slope_per_iteration"], sparse["relative_slope_per_iteration"], delta=5e-9)

    def test_trapezoid_weights_count_iterations_not_samples(self):
        # Ten samples crowded at the start of a long window must not outvote the one sample that spans the rest.
        x = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 500]
        y = [3.4] * 10 + [3.4 + 1e-3]
        uneven = window_statistics(x, y)["mean_CL"]
        plain = sum(y) / len(y)
        self.assertGreater(uneven, plain)

    def test_nonfinite_and_degenerate_windows_return_none(self):
        self.assertIsNone(window_statistics([0.0], [3.4]))
        self.assertIsNone(window_statistics([0.0, 1.0], [0.0, 0.0]))
        self.assertIsNone(window_statistics(list(range(500)), [1e308] * 500), "sums overflow")
        self.assertIsNone(window_statistics([0.0, 1.0, 2.0], [3.4, float("nan"), 3.4]))


class SampledWindowTests(unittest.TestCase):
    KW = dict(min_samples=8, std_limit=1e-4, slope_limit=1e-7, range_limit=5e-4)

    def points(self, last, interval, f=lambda t: 3.4):
        return [(float(t), f(t)) for t in range(1, last + 1) if t == 1 or t == last or t % interval == 0]

    def test_resolved_flat_window_converges_and_reports_margins(self):
        evidence = sampled_window(self.points(1000, 10), 500, **self.KW)
        self.assertTrue(evidence["resolved"])
        self.assertEqual(evidence["label"], "converged")
        self.assertEqual(set(evidence["margins"]), {"relative_std", "relative_slope_per_iteration"})
        self.assertIn("range_margin_not_decisive", evidence)
        self.assertLessEqual(evidence["max_sample_gap"], evidence["max_gap_allowed"])

    def test_slow_drift_that_a_short_printed_tail_hides_is_caught_by_the_declared_window(self):
        drifting = [3.4 + 4e-7 * t for t in range(1, 2001)]   # 1.2e-7 per iteration relative: above the 1e-7 limit
        window = sampled_window([(float(t), v) for t, v in enumerate(drifting, 1)], 500, **self.KW)
        self.assertEqual(window["label"], "not_converged")
        self.assertGreater(window["margins"]["relative_slope_per_iteration"], 1.0)
        legacy = analyze_v2_default(dense_log(drifting), method=METHOD_LEGACY)
        self.assertTrue(legacy["converged"], "eight consecutive iterations cannot see this drift")

    def test_sparse_spacing_is_inconclusive_and_says_why(self):
        evidence = sampled_window(self.points(2000, 100), 500, **self.KW)
        self.assertFalse(evidence["resolved"])
        self.assertEqual(evidence["label"], "inconclusive")
        self.assertIn("sample_spacing_exceeds_resolution", evidence["reasons"])
        self.assertAlmostEqual(evidence["max_gap_allowed"], 500 / 7)

    def test_sparse_sampling_never_proves_a_verdict_but_reports_the_observed_range(self):
        wave = lambda t: 3.4 + (3e-3 if (t // 100) % 2 else 0)
        evidence = sampled_window(self.points(2000, 100, wave), 500, **self.KW)
        self.assertFalse(evidence["resolved"])
        self.assertEqual(evidence["label"], "inconclusive")
        self.assertTrue(evidence["observed_range_exceeds_limit"])

    def test_the_extreme_statistic_range_cannot_decide(self):
        # A 6-iteration excursion of 5.9e-4 (relative) inside a 500-iteration window: the range exceeds its
        # reference limit while the standard deviation (6.4e-5) is well inside the 1e-4 limit.
        spike = lambda t: 3.4 + (2e-3 if 700 <= t < 706 else 0)
        evidence = sampled_window(self.points(1000, 1, spike), 500, **self.KW)
        self.assertGreater(evidence["relative_range"], 5e-4)
        self.assertEqual(evidence["label"], "converged")
        self.assertGreater(evidence["range_margin_not_decisive"], 1.0)

    def test_history_shorter_than_window_is_never_a_verdict(self):
        step = lambda t: 3.4 + (3e-3 if t < 150 else 0)  # settles inside a 300 iteration solve
        evidence = sampled_window(self.points(300, 1, step), 500, **self.KW)
        self.assertEqual(evidence["label"], "inconclusive")
        self.assertIn("history_shorter_than_window", evidence["reasons"])
        self.assertTrue(evidence["observed_range_exceeds_limit"], "reported, not decisive")

    def test_nonfinite_cl_in_window_is_not_converged(self):
        points = self.points(1000, 10)
        points[-3] = (points[-3][0], float("nan"))
        self.assertEqual(sampled_window(points, 500, **self.KW)["label"], "not_converged")

    def test_no_positions_is_inconclusive(self):
        self.assertEqual(sampled_window([(float("nan"), 3.4)], 500, **self.KW)["label"], "inconclusive")


class NativeWindowTests(unittest.TestCase):
    KW = dict(window_min=500, std_limit=1e-4, slope_limit=1e-7)

    def row(self, std, slope):
        return (4000.0, 3.4, std, slope, 1)

    def test_resolved_native_statistics_decide(self):
        policy = {"window_fraction": 0.25}
        good = native_window(self.row(2e-5, -3e-8), 4000, policy, **self.KW)
        bad = native_window(self.row(2e-5, 3e-7), 4000, policy, **self.KW)
        self.assertEqual((good["label"], good["window_iterations"]), ("converged", 1000))
        self.assertEqual(bad["label"], "not_converged")
        self.assertGreater(bad["margins"]["relative_slope_per_iteration"], 1)

    def test_native_window_restarts_with_every_invocation(self):
        short = native_window(self.row(2e-5, 1e-8), 101, {"window_fraction": 0.25}, **self.KW)
        self.assertEqual(short["window_iterations"], 25)
        self.assertEqual(short["label"], "inconclusive")
        self.assertIn("native_window_shorter_than_declared_minimum", short["reasons"])

    def test_missing_statistics_or_policy_is_inconclusive(self):
        nan = float("nan")
        self.assertIn("native_statistics_not_printed", native_window(self.row(nan, nan), 4000, {"window_fraction": .25}, **self.KW)["reasons"])
        self.assertIn("native_window_fraction_not_recorded", native_window(self.row(1e-5, 1e-8), 4000, None, **self.KW)["reasons"])


class IterationWindowReportTests(unittest.TestCase):
    def test_frozen_definition_is_not_retuned(self):
        # Changing any of these needs a new DIAGNOSTIC_VERSION and a stated reason (never tune to a lift value).
        self.assertEqual(V2_DEFAULTS["min_window_iterations"], 500)
        self.assertEqual(V2_DEFAULTS["min_samples"], 8)
        self.assertEqual(V2_DEFAULTS["relative_std_limit"], 1e-4)
        self.assertEqual(V2_DEFAULTS["relative_slope_limit_per_iteration"], 1e-7)
        self.assertEqual(V2_DEFAULTS["relative_range_limit"], 5e-4)
        report = v2(dense_log([3.4] * 1000))
        self.assertEqual((report["schema_version"], report["diagnostic_method"], report["diagnostic_version"]),
                         (2, METHOD_V2, "2.0.0"))
        self.assertEqual(report["declared_window"]["min_covered_iterations"], 500)
        self.assertEqual(report["frozen_thresholds"]["relative_slope_per_iteration_max"], 1e-7)
        self.assertEqual(report["frozen_thresholds"]["relative_std_max"], 1e-4)
        self.assertEqual(report["frozen_thresholds"]["relative_range_reference_not_decisive"], 5e-4)
        self.assertIn("iterations", report["declared_window"]["units"])

    def test_same_history_at_resolving_cadences_gives_the_same_label_and_statistics(self):
        values = [3.4 + 1e-5 * ((t // 40) % 2) for t in range(1, 1501)]
        reports = {iv: v2(dense_log(values, interval=iv)) for iv in (1, 5, 10)}
        self.assertEqual({r["label"] for r in reports.values()}, {"converged"})
        stds = [r["scenarios"][0]["cl_window"]["sampled"]["relative_std"] for r in reports.values()]
        self.assertLess(max(stds) / min(stds) - 1, 0.1)

    def test_legacy_label_depends_on_cadence_but_v2_does_not(self):
        # Plateaus of 100 iterations alternating by 2e-3, the last one still running: eight consecutive
        # iterations are flat at interval 1, while eight samples printed every 100 iterations span 700 of them.
        wave = [3.4 + 2e-3 * ((t // 100) % 2) for t in range(1, 1951)]
        legacy = {iv: analyze_v2_default(dense_log(wave, interval=iv), method=METHOD_LEGACY)["converged"]
                  for iv in (1, 100)}
        self.assertEqual(legacy, {1: True, 100: False})
        self.assertEqual({iv: v2(dense_log(wave, interval=iv))["label"] for iv in (1, 10, 100)},
                         {1: "not_converged", 10: "not_converged", 100: "inconclusive"})

    def test_sparse_converged_history_is_inconclusive_and_explicit(self):
        report = v2(dense_log([3.4] * 2000, interval=100))
        self.assertEqual(report["label"], "inconclusive")
        self.assertFalse(report["converged"])
        window = report["scenarios"][0]["cl_window"]
        self.assertIn("sampled:sample_spacing_exceeds_resolution", window["reasons"])
        self.assertFalse(window["sampled"]["resolved"])
        self.assertIn("CL-only inconclusive", report["summary"])
        self.assertTrue(report["legacy_comparison"]["converged"], "the legacy label would have said converged")

    def test_short_solve_is_inconclusive_not_converged(self):
        report = v2(dense_log([3.4] * 104, interval=1))
        self.assertEqual(report["label"], "inconclusive")
        self.assertIn("sampled:history_shorter_than_window", report["scenarios"][0]["cl_window"]["reasons"])

    def test_native_statistics_decide_when_their_window_covers_the_declared_minimum(self):
        policy = {"cl_enabled": True, "window_fraction": 0.25, "std_tolerance": 1e-4, "min_iterations": 100,
                  "slope_tolerance_per_iteration": 1e-7, "end_time": 4000.0}
        flat = dense_log([3.4] * 3000, interval=100, policy=policy, std=1e-5, slope=1e-8)
        drift = dense_log([3.4] * 3000, interval=100, policy=policy, std=1e-5, slope=5e-7)
        self.assertEqual(v2(flat)["label"], "converged", "native window 750 >= 500, stats inside limits")
        self.assertEqual(v2(drift)["label"], "not_converged")
        self.assertEqual(v2(drift)["scenarios"][0]["cl_window"]["native"]["window_iterations"], 750)

    def test_instability_in_either_resolved_method_wins(self):
        policy = {"window_fraction": 0.25}
        report = v2(dense_log([3.4] * 3000, interval=1, policy=policy, std=1e-5, slope=5e-7))
        window = report["scenarios"][0]["cl_window"]
        self.assertEqual((window["sampled"]["label"], window["native"]["label"], window["label"]),
                         ("converged", "not_converged", "not_converged"))

    def test_marginal_and_window_sensitivity_are_reported(self):
        drift = [3.4 + 3e-7 * t for t in range(1, 3001)]       # slope 8.8e-8: inside, 0.88 of the limit
        window = v2(dense_log(drift, interval=1))["scenarios"][0]["cl_window"]
        self.assertEqual(window["label"], "converged")
        self.assertTrue(window["marginal"])
        self.assertEqual(set(window["window_sensitivity"]), {"0.5x", "2x"})

    def test_missing_required_scenario_is_inconclusive(self):
        report = v2(dense_log([3.4] * 1000), required_scenarios=2)
        self.assertEqual(report["label"], "inconclusive")
        self.assertFalse(report["converged"])

    def test_json_is_strict_for_nonfinite_input(self):
        for bad in ("nan", "inf", "1e309"):
            values = [3.4] * 999 + [bad]
            report = v2(dense_log(values))
            self.assertEqual(report["label"], "not_converged")
            json.dumps(report, allow_nan=False)
        json.dumps(v2(dense_log([1e308] * 1000)), allow_nan=False)


class MultiInvocationGroupingTests(unittest.TestCase):
    def invocation(self, values, *, cumulative=None, stop="cl"):
        lines = ["Starting time loop", ""]
        for t, value in enumerate(values, 1):
            lines += [f"Time = {t}", f"CL: {value} final: {value}"]
        marker = ("Functions max std 2e-05 satisfied the prescribed tolerance 0.0001\n"
                  "and their max abs(slope) 5e-08 satisfied the prescribed tolerance 1e-07"
                  if stop == "cl" else "Minimal residual 5e-08 satisfied the prescribed tolerance 1e-07")
        lines += [f"Time = {len(values)}", marker, f"CL: {values[-1]} final: {values[-1]}", "End"]
        if cumulative is not None:
            lines.append(CONTINUE_PREFIX + json.dumps({"invocation": 1, "iteration": float(len(values)),
                                                       "cumulative_iterations": float(cumulative)}))
        return "\n".join(lines) + "\n"

    def test_iterations_are_cumulative_across_invocations(self):
        text = ("Running Primal Solver 001\n" + self.invocation([3.4] * 300, cumulative=300)
                + self.invocation([3.4] * 300, cumulative=600) + self.invocation([3.4] * 300, stop="residual")
                + GUARD_PREFIX + json.dumps({"accepted": True, "criterion": "residual"}) + "\n")
        (group,) = solve_groups(text)
        positions = [s[0] for s in group["samples"]]
        self.assertEqual((len(group["invocations"]), group["offset_source"], group["complete"]),
                         (3, "continuation_records", True))
        self.assertEqual(positions[-1], 900.0)
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(len(set(positions)), len(positions), "the repeated stop row is kept once")
        # The window spans all three invocations: coverage is 900 iterations, not 300.
        report = v2(text)
        self.assertEqual(report["label"], "converged")
        self.assertEqual(report["scenarios"][0]["cl_window"]["invocations"], 3)
        self.assertEqual(report["scenarios"][0]["cl_window"]["iteration_range"], [1.0, 900.0])

    def test_offsets_fall_back_to_segment_lengths_without_cumulative_records(self):
        text = (self.invocation([3.4] * 300, cumulative=None).replace("End\n", "End\n" + CONTINUE_PREFIX + "{}\n")
                + self.invocation([3.4] * 300, stop="residual"))
        (group,) = solve_groups(text)
        self.assertEqual((group["offset_source"], group["samples"][-1][0]), ("segment_last_iterations", 600.0))

    def test_a_new_solve_is_never_absorbed_by_an_open_chain(self):
        # The first solve asked for a continuation that never ran (crash), then solve 002 started.
        text = ("Running Primal Solver 001\n" + self.invocation([3.4] * 300, cumulative=300)
                + "Running Primal Solver 002\n" + self.invocation([3.3] * 700, stop="residual"))
        groups = solve_groups(text)
        self.assertEqual([g["solve_index"] for g in groups], [1, 2])
        self.assertEqual([g["complete"] for g in groups], [False, True])
        report = v2(text, required_scenarios=2)
        self.assertEqual(report["scenarios"][0]["label"], "inconclusive")
        self.assertEqual(report["label"], "inconclusive")
        self.assertEqual(report["scenarios"][1]["label"], "converged")

    def test_two_continued_solves_stay_two_scenarios(self):
        solve = lambda n, cl: ("Running Primal Solver %03d\n" % n + self.invocation([cl] * 300, cumulative=300)
                               + self.invocation([cl] * 400, stop="residual")
                               + GUARD_PREFIX + json.dumps({"accepted": True, "criterion": "residual"}) + "\n")
        report = v2(solve(1, 3.4) + solve(2, 3.3), required_scenarios=2)
        self.assertEqual(len(report["scenarios"]), 2)
        self.assertEqual([s["cl_window"]["invocations"] for s in report["scenarios"]], [2, 2])
        self.assertEqual([s["cl_window"]["solve_index"] for s in report["scenarios"]], [1, 2])

    def test_validation_force_stability_groups_invocations_too(self):
        from analyze_validation import strict_force_stability
        text = ("Running Primal Solver 001\n" + self.invocation([3.4] * 300, cumulative=300)
                + self.invocation([3.4] * 300, stop="residual")
                + "Running Primal Solver 002\n" + self.invocation([3.3] * 300, stop="residual"))
        result = strict_force_stability(text, 3, 5e-4, 1e-4, 1e-6, 1e-5, end_time=4000)
        self.assertEqual(len(result["scenarios"]), 2, "three invocations, two solves")


class SavedHistoryReplayTests(unittest.TestCase):
    """Cadence, transient and independence checks on frozen per-iteration histories."""

    @classmethod
    def setUpClass(cls):
        cls.cases = {name: replay.load_case(name) for name in replay.case_names()}

    def report(self, name, indices, *, interval=1, truncate=None, **kwargs):
        case = self.cases[name]
        log = replay.synthesize_log(case, interval=interval, solves=indices, truncate=truncate)
        return v2(log, required_scenarios=len(indices), **kwargs)

    def test_fixtures_match_their_manifest_and_recorded_sources(self):
        manifest = json.loads((FIXTURE_DIR / "manifest.json").read_text())
        self.assertEqual(set(manifest["cases"]), set(self.cases))
        for name, entry in manifest["cases"].items():
            data = (FIXTURE_DIR / entry["file"]).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), entry["sha256"], name)
            self.assertTrue(entry["sources"], name)
            for source in entry["sources"]:
                self.assertRegex(source["sha256"], r"^[0-9a-f]{64}$")
                path = replay.ROOT / source["path"]
                if path.is_file():  # the raw analysis directories are untracked: verify when present
                    self.assertEqual(replay.sha256(path), source["sha256"], source["path"])

    def test_cadence_independent_labels_on_every_saved_history(self):
        decisive = {"converged": 0, "not_converged": 0}
        for name in DENSE_CASES:
            case = self.cases[name]
            for file_name, indices in case_sets(case).items():
                by_interval = {iv: self.report(name, indices, interval=iv) for iv in (1, 10, 100)}
                for fine, mid, coarse, scenario in zip(*(labels(by_interval[iv]) for iv in (1, 10, 100)),
                                                       range(len(indices))):
                    where = f"{name}/{file_name}[{scenario}]"
                    self.assertEqual(fine, mid, where + ": intervals 1 and 10 both resolve the window")
                    detail = by_interval[100]["scenarios"][scenario]["cl_window"]
                    if coarse != fine:
                        # Sparse printing may lose a verdict, never reverse it, and must say it did.
                        self.assertEqual(coarse, "inconclusive", where)
                        self.assertFalse(detail["sampled"]["resolved"], where)
                        self.assertIn("sampled:sample_spacing_exceeds_resolution", detail["reasons"], where)
                    if fine in decisive:
                        decisive[fine] += 1
        self.assertGreaterEqual(decisive["converged"], 8)
        self.assertGreaterEqual(decisive["not_converged"], 2)

    def test_cadence_independent_labels_on_replayed_transients(self):
        """Control trajectories stopped at the iterations where native rules fired (findings section 18)."""
        verdicts = set()
        for solve, stops in ((1, (289, 1000, 1651, 2000, 2786)), (2, (1000, 2000, 2283, 2312, 3399, 3767))):
            for stop in stops:
                by_interval = {iv: self.report("oct7_residual_control", [solve], interval=iv, truncate=stop)
                               for iv in (1, 10, 100)}
                fine, mid, coarse = (by_interval[iv]["label"] for iv in (1, 10, 100))
                self.assertEqual(fine, mid, (solve, stop))
                self.assertIn(coarse, (fine, "inconclusive"), (solve, stop))
                verdicts.add(fine)
        self.assertEqual(verdicts, {"converged", "not_converged", "inconclusive"})

    def test_legacy_labels_on_the_same_histories_do_depend_on_cadence(self):
        flips = 0
        for name in ("oct7_residual_control",):
            case = self.cases[name]
            for index in range(len(case["solves"])):
                # Replay the first 1651 iterations of each solve as if stopped there.
                states = {iv: analyze_v2_default(replay.synthesize_log(case, interval=iv, solves=[index], truncate=1651),
                                                 method=METHOD_LEGACY)["converged"] for iv in (1, 100)}
                flips += states[1] != states[100]
        self.assertGreaterEqual(flips, 1, "the cadence dependence that motivated v2 is reproduced")

    def test_control_solves_are_cl_only_converged_when_the_window_is_resolved(self):
        report = self.report("oct7_residual_control", [0, 1])
        self.assertEqual(labels(report), ["converged", "converged"])
        self.assertEqual(report["terminating_criteria"], ["residual", "residual"])
        report = self.report("oct7_residual_control", [4, 3])  # solve order is irrelevant to the label
        self.assertTrue(all(s["cl_window"]["sampled"]["resolved"] for s in report["scenarios"]))

    # -- known transients -------------------------------------------------------------------------

    def test_pilot_probe_false_convergence_is_not_called_converged(self):
        pilot = self.report("oct7_pilot", [0, 1])
        legacy = analyze_v2_default(replay.synthesize_log(self.cases["oct7_pilot"], solves=[0, 1]),
                                    method=METHOD_LEGACY, required_scenarios=2)
        self.assertTrue(legacy["converged"], "the historical label called the 289-iteration probe stop converged")
        probe = pilot["scenarios"][1]
        self.assertEqual(probe["label"], "inconclusive")
        self.assertTrue(probe["runtime_stop_accepted"], "runtime acceptance is reported unchanged")
        self.assertEqual(probe["terminating_criterion"], "cl")
        window = probe["cl_window"]
        self.assertEqual(window["iteration_range"], [1.0, 289.0])
        self.assertIn("native:native_window_shorter_than_declared_minimum", window["reasons"])
        self.assertTrue(window["sampled"]["observed_range_exceeds_limit"])
        self.assertFalse(pilot["converged"])

    def test_control_trajectory_replayed_to_the_pilot_stop_stays_inconclusive_at_every_cadence(self):
        for interval in (1, 10, 100):
            report = self.report("oct7_residual_control", [1], interval=interval, truncate=289)
            self.assertEqual(report["label"], "inconclusive", interval)

    def test_pilot_recapture_still_drifting_at_its_native_stop_is_not_converged(self):
        report = self.report("oct7_pilot", [2])
        window = report["scenarios"][0]["cl_window"]
        self.assertEqual(window["native"]["window_iterations"], 578)
        self.assertEqual(report["label"], "not_converged")
        self.assertGreater(window["native"]["margins"]["relative_slope_per_iteration"], 1.0)
        self.assertTrue(analyze_v2_default(replay.synthesize_log(self.cases["oct7_pilot"], solves=[2]),
                                           method=METHOD_LEGACY)["converged"])

    def test_control_recapture_replayed_to_its_pilot_stop_is_not_converged_when_resolved(self):
        for interval in (1, 10):
            for stop in (2283, 2312):
                self.assertEqual(self.report("oct7_residual_control", [2], interval=interval, truncate=stop)["label"],
                                 "not_converged", (interval, stop))
        self.assertEqual(self.report("oct7_residual_control", [2], interval=100, truncate=2312)["label"], "inconclusive")

    def test_residual_converged_recapture_with_remaining_cl_drift_is_not_converged(self):
        report = self.report("p3mm_mapped", [2])
        scenario = report["scenarios"][0]
        self.assertEqual(scenario["terminating_criterion"], "residual")
        self.assertEqual(scenario["residual_status"], "passed")
        self.assertEqual(report["label"], "not_converged", "a passed residual does not rescue the CL label")
        self.assertGreater(scenario["cl_window"]["sampled"]["margins"]["relative_slope_per_iteration"], 1.0)

    def test_capped_solve_reports_its_own_cl_window_without_adopting_the_cap(self):
        report = self.report("m3mm_capped", [0])
        scenario = report["scenarios"][0]
        self.assertEqual((scenario["terminating_criterion"], scenario["runtime_stop_accepted"]), ("iteration_cap", False))
        self.assertEqual(scenario["cl_window"]["sampled"]["label"], "converged")
        self.assertEqual(scenario["cl_window"]["native"]["label"], "not_converged")
        self.assertEqual(report["label"], "not_converged")
        self.assertTrue(scenario["cl_window"]["marginal"])

    def test_capped_cold_start_that_legacy_called_converged_is_not_converged(self):
        case = self.cases["cold_capped_summary"]
        self.assertTrue(case["legacy_report"]["converged"], "saved legacy report")
        report = v2(replay.synthesize_log(case))
        scenario = report["scenarios"][0]
        self.assertEqual(report["label"], "not_converged")
        self.assertEqual(scenario["cl_window"]["native"]["window_iterations"], 1000)
        self.assertGreater(scenario["cl_window"]["native"]["margins"]["relative_std"], 100)
        self.assertEqual(scenario["terminating_criterion"], "iteration_cap")
        self.assertEqual(scenario["cl_window"]["sampled"]["label"], "inconclusive", "one printed row only")

    def test_multi_invocation_solves_use_cumulative_iterations(self):
        group = solve_groups(replay.synthesize_log(self.cases["t01_confirmation"], solves=[0]))[0]
        self.assertEqual((len(group["invocations"]), group["samples"][-1][0]), (12, 1310.0))
        record = self.cases["t01_confirmation"]["solves"][0]["guard"]
        self.assertEqual(record["cumulative_iterations"], 1310.0)

    # -- independence from non-required diagnostics -----------------------------------------------

    def converged_log(self):
        return replay.synthesize_log(self.cases["oct7_residual_control"], solves=[0])

    def test_bad_missing_or_failed_quality_diagnostics_do_not_veto_a_stable_cl(self):
        base = v2(self.converged_log())
        self.assertEqual(base["label"], "converged")
        variants = {
            "bad_residual_and_continuity": self.converged_log().replace(
                "Minimal residual 5e-08 satisfied", "Minimal residual 0.3 satisfied") + "\nTime step continuity errors : sum local = 0.5\n",
            "nonfinite_diagnostics": self.converged_log() + "\nMinimal residual nan satisfied\nTime step continuity errors : sum local = nan\n",
            "primal_failure_marker": self.converged_log() + "Primal solution failed!\n",
            "diagnostics_removed": "\n".join(l for l in self.converged_log().splitlines()
                                            if not l.startswith(("Minimal residual", "Time step continuity", "nuTilda"))),
        }
        for name, log in variants.items():
            report = v2(log)
            self.assertEqual(report["label"], "converged", name)
            self.assertTrue(all(not report["checks"][k]["required"] for k in ("residual", "continuity", "adjoint")), name)
        report = v2(variants["diagnostics_removed"])
        self.assertEqual((report["checks"]["residual"]["status"], report["checks"]["continuity"]["status"]),
                         ("not_checked", "not_checked"))
        for status in ("failed", "not_run", "not_verified"):
            record_adjoint_check(report, status)
            self.assertTrue(report["converged"])
            self.assertIn(f"adjoint: {status}", report["summary"])

    def test_perfect_diagnostics_do_not_rescue_an_unstable_cl(self):
        values = [3.4 + 2e-3 * ((t // 100) % 2) for t in range(1, 1501)]
        log = dense_log(values, extra="Minimal residual 1e-9 satisfied the prescribed tolerance 1e-07\n"
                                      "Time step continuity errors : sum local = 1e-12\np initRes: 1e-9 finalRes: 0 nIters: 1")
        report = v2(log)
        self.assertEqual(report["label"], "not_converged")
        self.assertEqual((report["checks"]["residual"]["status"], report["checks"]["continuity"]["status"]),
                         ("passed", "passed"))

    def test_cd_is_reported_over_the_declared_window_but_never_decides(self):
        values = [3.4] * 1500
        quiet = v2(dense_log(values, cd=lambda i: 0.3))
        wild = v2(dense_log(values, cd=lambda i: 0.3 + 0.2 * ((i // 50) % 2)))
        absent = v2(dense_log(values))
        self.assertEqual([r["label"] for r in (quiet, wild, absent)], ["converged"] * 3)
        self.assertEqual((quiet["checks"]["CD"]["status"], wild["checks"]["CD"]["status"], absent["checks"]["CD"]["status"]),
                         ("reported", "reported", "not_checked"))
        self.assertFalse(wild["checks"]["CD"]["required"])
        drag = wild["scenarios"][0]["cl_window"]["CD"]
        self.assertGreater(drag["relative_std"], 0.1)
        self.assertIsNone(drag["limit"])
        # an unstable CL is not rescued by a flat CD either
        unstable = v2(dense_log([3.4 + 2e-3 * ((i // 100) % 2) for i in range(1, 1501)], cd=lambda i: 0.3))
        self.assertEqual(unstable["label"], "not_converged")

    def test_cd_and_residual_history_are_not_inputs_to_the_label(self):
        noisy = self.converged_log().replace("Time = 1\n", "Time = 1\nCD: 9.0 final: 9.0\np initRes: 5 finalRes: 4 nIters: 9\n")
        self.assertEqual(v2(noisy)["scenarios"][0]["cl_window"]["sampled"]["relative_std"],
                         v2(self.converged_log())["scenarios"][0]["cl_window"]["sampled"]["relative_std"])


class V2CommandLineTests(unittest.TestCase):
    def run_cli(self, text, *args):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "run.log").write_text(text)
            result = subprocess.run([sys.executable, str(Path(__file__).with_name("analyze_cl_convergence.py")),
                                     "--log", str(root / "run.log"), "--output", str(root / "status.json"), *args],
                                    check=True, text=True, capture_output=True)
            return result.stdout, json.loads((root / "status.json").read_text())

    def test_default_is_v2_and_reports_its_declared_window(self):
        out, report = self.run_cli(dense_log([3.4] * 1200), "--adjoint-not-run")
        self.assertEqual((report["schema_version"], report["diagnostic_method"]), (2, METHOD_V2))
        self.assertIn("CL-only converged", out)
        self.assertEqual(report["checks"]["adjoint"]["status"], "not_run")

    def test_sparse_log_is_reported_inconclusive_by_the_cli(self):
        out, report = self.run_cli(dense_log([3.4] * 1200, interval=100))
        self.assertIn("inconclusive", out)
        self.assertEqual(report["label"], "inconclusive")

    def test_declared_window_can_be_changed_explicitly_and_is_recorded(self):
        _, report = self.run_cli(dense_log([3.4] * 1200, interval=100), "--min-window-iterations", "1000",
                                 "--min-samples", "8")
        self.assertEqual(report["declared_window"]["min_covered_iterations"], 1000)
        self.assertAlmostEqual(report["declared_window"]["max_sample_spacing_iterations"], 1000 / 7)

    def test_legacy_method_remains_available_and_labeled(self):
        out, report = self.run_cli(scenario(), "--method", "legacy_printed_tail")
        self.assertEqual((report["schema_version"], report["diagnostic_method"], report["legacy"]), (1, METHOD_LEGACY, True))
        self.assertIn("CL-only converged", out)

    def test_invalid_v2_settings_are_rejected(self):
        for kwargs in ({"min_window_iterations": -5}, {"min_window_iterations": float("nan")},
                       {"min_samples": 2}, {"relative_std_limit": -1e-4}, {"method": "unknown"}):
            with self.assertRaises(ValueError, msg=str(kwargs)):
                v2(dense_log([3.4] * 1000), **kwargs)


if __name__ == "__main__":
    unittest.main()
