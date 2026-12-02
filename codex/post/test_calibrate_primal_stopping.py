"""Replay of native CL stopping rules on synthetic and saved trajectories."""

import contextlib
import io
import math
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import numpy as np

from calibrate_primal_stopping import (
    DEFAULT_CONTROL, DEFAULT_OCT5, DEFAULT_PILOT, FLOORS, Solve, SolveSpec, cross_check_pilot,
    evaluate, load_solves, main, named_rules, native_statistics, phase_stress, replay,
    round_half_away, statistics_series,
)

C_INF = 3.4
T = np.arange(1, 4001)


def solve(cl, angle_change=False, rows=None, residual_stop=None, key="x", role=None, predecessor=None):
    cl = np.asarray(cl, dtype=float)
    stop = residual_stop or len(cl)
    role = role or ("probe" if angle_change else "high_lift")
    spec = SolveSpec(key, key, "high_lift", angle_change, role, predecessor, key)
    return Solve(spec, np.arange(1, stop + 1), cl[:stop], (rows or [{} for _ in cl])[:stop], stop, "synthetic")


def rule(name="native_default"):
    return {r.name: r for r in named_rules()}[name]


def monotone():
    return C_INF + 0.03 * np.exp(-T / 80)


def undershoot_recover():
    """Fast drop, a nearly flat undershoot plateau, then a slow recovery (October 7 probe shape)."""
    fall = 1 / (1 + np.exp(-(T - 80) / 15))
    recover = 1 / (1 + np.exp(-(T - 700) / 60))
    return C_INF + 0.034 * np.exp(-T / 30) - 0.026 * fall * (1 - recover)


def slow_drift():
    return C_INF - 3e-3 * np.exp(-T / 1500)


class NativeStatistics(unittest.TestCase):
    def test_round_matches_std_round(self):
        self.assertEqual([round_half_away(v) for v in (0.5, 1.5, 2.5, 2.4, -2.5)], [1, 2, 3, 2, -3])

    def test_vectorized_matches_direct_loop(self):
        rng = np.random.default_rng(3)
        cl = undershoot_recover()[:900] + 1e-5 * rng.standard_normal(900)
        for fraction in (0.25, 0.5):
            std, slope = statistics_series(cl, fraction)
            for t in (1, 2, 3, 10, 11, 101, 289, 642, 900):
                ref = native_statistics(cl, t, fraction)
                self.assertTrue(math.isclose(std[t - 1], ref[0], rel_tol=1e-7, abs_tol=1e-13), (t, std[t - 1], ref))
                self.assertTrue(math.isclose(slope[t - 1], ref[1], rel_tol=1e-7, abs_tol=1e-15), (t, slope[t - 1], ref))

    def test_window_is_trailing_fraction_of_elapsed_iterations(self):
        cl = np.r_[np.full(75, 1.0), np.full(25, 2.0)]
        std, slope = native_statistics(cl, 100, 0.25)  # window = iterations 76..100, constant
        self.assertAlmostEqual(std, 0.0)
        self.assertAlmostEqual(slope, 0.0)
        self.assertGreater(native_statistics(cl, 100, 0.5)[0], 0.1)

    def test_linear_slope_is_relative_per_iteration(self):
        cl = 2.0 + 1e-4 * np.arange(400)
        _, slope = native_statistics(cl, 400, 0.25)
        mean = cl[300:].mean()
        self.assertAlmostEqual(slope, 1e-4 / mean, places=12)


class SyntheticTrajectories(unittest.TestCase):
    def test_monotone_convergence_stops_early_and_accurately(self):
        record = replay(rule(), solve(monotone()))
        self.assertEqual(record["stop_reason"], "cl")
        self.assertLess(record["stop_iteration"], 1000)
        self.assertLess(record["abs_CL_error"], 2e-4)
        tight = replay(replace(rule(), slope_tol=1e-7), solve(monotone()))
        self.assertGreater(tight["stop_iteration"], record["stop_iteration"])
        self.assertLess(tight["abs_CL_error"], 1e-4)

    def test_undershoot_recover_fires_falsely_at_turning_point(self):
        cl = undershoot_recover()
        record = replay(rule(), solve(cl, angle_change=True))
        self.assertEqual(record["stop_reason"], "cl")
        self.assertLess(record["stop_iteration"], 500)
        self.assertGreater(record["abs_CL_error"], 1e-2)  # stopped on the plateau, far below CL_inf

    def test_residual_on_angle_change_protects_transitions_only(self):
        a = rule("a_residual_on_angle_change")
        probe = replay(a, solve(undershoot_recover(), angle_change=True))
        self.assertEqual((probe["stop_reason"], probe["CL_error"], probe["iterations_saved"]), ("residual", 0.0, 0))
        warm = replay(a, solve(monotone(), angle_change=False))
        self.assertEqual(warm["stop_reason"], "cl")
        self.assertGreater(warm["iterations_saved"], 0)

    def test_phase_stress_exposes_turning_point_sensitivity(self):
        cl = undershoot_recover()
        stressed = phase_stress(replace(rule(), slope_tol=1e-7), solve(cl, angle_change=True))
        self.assertGreater(stressed["abs_CL_error"], 1e-3)
        self.assertEqual(phase_stress(rule("a_residual_on_angle_change"),
                                      solve(cl, angle_change=True))["abs_CL_error"], 0.0)

    def test_slow_drift_is_only_reduced_by_a_tighter_slope(self):
        cl = slow_drift()
        default = replay(rule(), solve(cl))
        self.assertEqual(default["stop_iteration"], 101)  # first eligible iteration
        self.assertGreater(default["abs_CL_error"], 1e-3)
        tight = replay(replace(rule(), slope_tol=1e-7), solve(cl))
        self.assertLess(tight["abs_CL_error"], default["abs_CL_error"])
        self.assertGreater(tight["abs_CL_error"], 1e-5)  # still not residual-level accuracy
        self.assertEqual(replay(rule("residual_only"), solve(cl))["CL_error"], 0.0)

    def test_minimum_and_end_time_guard(self):
        cl = np.full(400, C_INF)
        record = replay(replace(rule(), transition_min_iterations=250), solve(cl, angle_change=True))
        self.assertEqual(record["stop_iteration"], 251)
        capped = replay(replace(rule(), end_time=150, min_iterations=200), solve(cl))
        self.assertEqual(capped["stop_reason"], "residual")

    def test_floors_integrated_versus_guard(self):
        cl = monotone()
        rows = [{"continuity": 1e-4 * math.exp(-t / 400), "p_initRes": 1e-5, "U_initRes": 1e-6} for t in T]
        plain = replay(rule(), solve(cl, rows=rows))
        floors = replay(rule("b_floors"), solve(cl, rows=rows))
        first_ok = next(i + 1 for i, r in enumerate(rows) if r["continuity"] <= FLOORS["continuity"])
        self.assertEqual(floors["stop_reason"], "cl_with_floors")
        self.assertGreaterEqual(floors["stop_iteration"], first_ok)
        self.assertGreater(floors["stop_iteration"], plain["stop_iteration"])
        guard = replay(rule("b_floors_guard"), solve(cl, rows=rows))
        self.assertTrue(guard["rejected"])
        self.assertEqual(guard["stop_iteration"], plain["stop_iteration"])
        missing = replay(rule("b_floors"), solve(cl))  # no residual evidence never satisfies a floor
        self.assertEqual(missing["stop_reason"], "residual")

    def test_chain_exactness_and_margin(self):
        high = solve(monotone(), key="strict_high_lift")
        probe = solve(undershoot_recover() - 0.03, angle_change=True, key="strict_stall_probe",
                      predecessor="strict_high_lift")
        names = ("primary_recapture", "adjoint_high_lift", "adjoint_stall_probe")
        preds = ("strict_stall_probe", "primary_recapture", "adjoint_high_lift")
        roles = ("recapture", "high_lift", "probe")
        others = {n: solve(monotone() if r != "probe" else undershoot_recover() - 0.03,
                           angle_change=(r != "high_lift"), key=n, role=r, predecessor=p)
                  for n, p, r in zip(names, preds, roles)}
        solves = {"strict_high_lift": high, "strict_stall_probe": probe, **others}
        result = evaluate(rule("d_a+c"), solves, stress=False)
        self.assertTrue(result["solves"]["strict_high_lift"]["replay_exact"])
        self.assertFalse(result["solves"]["strict_stall_probe"]["replay_exact"])
        margin = result["margins"]["strict"]
        self.assertAlmostEqual(margin["margin_error"], result["solves"]["strict_high_lift"]["CL_error"])
        self.assertEqual(result["angle_change_iterations_saved"], 0)
        self.assertTrue(result["passes_task_requirements"])
        bad = evaluate(rule(), solves, stress=False)
        self.assertFalse(bad["passes_task_requirements"])


@unittest.skipUnless((DEFAULT_CONTROL / "history/strict_block_1.csv").is_file(), "control evidence absent")
class SavedEvidence(unittest.TestCase):
    def test_replay_reproduces_pilot_native_stop_exactly(self):
        solves = load_solves(DEFAULT_CONTROL)
        self.assertEqual({k: s.residual_stop for k, s in solves.items()},
                         {"strict_high_lift": 1245, "strict_stall_probe": 2786, "primary_recapture": 3767,
                          "adjoint_high_lift": 1358, "adjoint_stall_probe": 2786})
        check = cross_check_pilot(solves, DEFAULT_PILOT)
        self.assertTrue(check["high_lift_stop"]["exact_match"], check["high_lift_stop"])
        self.assertEqual(check["stall_probe"]["replay_stop_iteration"], 289)
        for row in check["printed_statistics"]:
            if row["scenario"] == "high_lift":
                self.assertTrue(math.isclose(row["replay_std"], row["pilot_std"], rel_tol=1e-6))

    def test_named_rules_on_control(self):
        solves = load_solves(DEFAULT_CONTROL)
        native = evaluate(rule(), solves, stress=False)
        self.assertEqual(native["solves"]["strict_stall_probe"]["stop_iteration"], 289)
        self.assertGreater(abs(native["solves"]["strict_stall_probe"]["CL_error"]), 0.02)
        recommended = evaluate(rule("d_a+c"), solves, stress=False)
        self.assertTrue(recommended["passes_with_safety_factor"])
        self.assertEqual(recommended["solves"]["primary_recapture"]["stop_reason"], "residual")

    @unittest.skipUnless(DEFAULT_OCT5.is_dir() and DEFAULT_PILOT.is_dir(), "comparison evidence absent")
    def test_cli_named_rules_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["--skip-grid", "--no-plot", "--output-dir", tmp]), 0)
            text = (Path(tmp) / "calibration_table.md").read_text()
            self.assertIn("Recommendation: `d_a+c`", text)
            self.assertIn("ONE geometry", text)


if __name__ == "__main__":
    unittest.main()
