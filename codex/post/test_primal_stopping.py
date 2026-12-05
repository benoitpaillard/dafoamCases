"""Exercise native stopping configuration, criterion parsing, transition state and budget."""

import contextlib
import copy
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from primal_stopping import (
    CONTINUE_PREFIX, GUARD_PREFIX, NATIVE_CALLS, OBSERVED_CALLS, POLICY_PREFIX, STATE_OBSERVED_CALLS,
    STOPPING_CONTRACT, PrimalStoppingBoundary, StdoutTee, array_digest, assess_transition,
    bind_seed_certificate, combine_rank_digests, control_end_time, evaluate_co_requirements,
    load_seed_state, main as stopping_main, native_cl_stop, parse_stop_statistics, policy_from_log,
    scenario_convergence_basis, scenario_owner_from_stack, seed_state_angle_deg, solve_state,
    state_provenance, stopping_settings,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures/primal_stopping"
SEED = 14.82286084
PROBE = SEED - 1.0
COORDS = [0.0, 0.25, 0.5, 0.75, 1.0, 1.25]
DEFORMED = [0.0, 0.25, 0.5, 0.75, 1.0, 1.2500000001]


def native_scenario(cl=3.4, iteration=500, accepted=True, residual=False, **guard_fields):
    lines = ["Starting time loop", f"Time = {iteration}"]
    if residual:
        lines.append("Minimal residual 1e-8 satisfied the prescribed tolerance 1e-7")
    else:
        lines += ["Functions max std 1e-5 satisfied the prescribed tolerance 1e-4",
                  "and their max abs(slope) 1e-8 satisfied the prescribed tolerance 1e-7"]
    lines += [f"CL: {cl} final: {cl}", "p initRes: 0.01 finalRes: 0.001 nIters: 5",
              "Time step continuity errors : sum local = 0.2",
              GUARD_PREFIX + json.dumps({"accepted": accepted, **guard_fields})]
    return "\n".join(lines) + "\n"


def stop_text(iteration, kind="residual", std=2e-5, slope=4e-8, std_tol="0.0001",
              slope_tol="1e-07", continuity=3.7e-9, field=1e-8):
    """Solver output of one invocation, as the native loop prints it."""
    lines = ["Starting time loop", "", f"Time = {iteration - 1}",
             f"p initRes: {field} finalRes: 1e-9 nIters: 2",
             f"Time step continuity errors : sum local = {continuity}",
             f"Time = {iteration}"]
    if kind == "residual":
        lines += ["Minimal residual 9.95655349231e-08 satisfied the prescribed tolerance 1e-07", ""]
    elif kind == "cl":
        lines += [f"Functions max std {std} satisfied the prescribed tolerance {std_tol}",
                  f"and their max abs(slope) {slope} satisfied the prescribed tolerance {slope_tol}", ""]
    return "\n".join(lines) + "\n"


class ScriptedSolver:
    """Stands in for the Cython solver: each solvePrimal consumes one scripted stop.

    A script entry is (iteration, CL, text) or (iteration, CL, text, status).
    """

    def __init__(self, script=(), iteration=500, cl=3.4, status=0):
        self.script = list(script)
        self.iteration, self.cl, self.status = iteration, cl, status
        self.calls, self.last_text, self.inputs = 0, "", []
        self.iterations = []
        self.fields = [1.0, 2.0, 3.0]
        self.owner = "high_lift"
        self.mutations = []

    def solvePrimal(self):
        self.calls += 1
        if self.script:
            step = self.script.pop(0)
            self.iteration, self.cl, self.last_text = step[:3]
            self.status = step[3] if len(step) > 3 else 0
        self.iterations.append(self.iteration)
        self.fields = [float(self.calls), self.cl, float(self.iteration)]
        return self.status

    def getPrevPrimalSolTime(self):
        return self.iteration

    def getTimeOpFuncVal(self, name):
        assert name == "CL"
        return self.cl

    def setSolverInput(self, name, kind, size, values, seeds):
        self.inputs.append((name, kind, size, list(values)))

    def getOFFields(self, states):
        states[:] = self.fields

    def updateOFFields(self, states):
        self.fields = list(states)

    def updateOFMesh(self, coords):
        self.mutations.append(("updateOFMesh", list(coords)))

    def setPrimalInitialConditions(self):
        self.mutations.append(("setPrimalInitialConditions",))

    def unrelated(self, value):
        return value


NativeSolver = ScriptedSolver


class SolverCapture:
    """Capture double: hands the scripted solver's last output to the boundary."""

    def __init__(self, solver):
        self.solver, self.text = solver, ""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.text = self.solver.last_text
        return False


def coords_digest(coords=COORDS, ranks=1):
    return combine_rank_digests([array_digest(coords)] * ranks)


def warm_state(angle=SEED, owner="high_lift", coords=COORDS, speed=50.0):
    """A content-certified accepted state (what load_seed_state returns on a match)."""
    return solve_state(origin="certified_seed", accepted=True, owner=owner, angle_deg=angle,
                       operating={"patchV": [speed, "angle"]}, coords_digest=coords_digest(coords),
                       criterion="residual")


def make_boundary(solver, policy, records=None, seed=SEED, comm=None, owner="high_lift",
                  seed_state=None, state_reports=None):
    """Boundary over a scripted solver. ``seed`` is the angle of a certified warm
    seed; ``seed=None`` (and no ``seed_state``) gives an uncertified seed."""
    reporter = records.append if records is not None else None
    if seed_state is None and seed is not None:
        seed_state = warm_state(seed, owner)
    solver.owner = owner
    state_reporter = (lambda state, n: state_reports.append((state, n))) if state_reports is not None else None
    return PrimalStoppingBoundary(solver, policy, reporter, comm=comm, seed_state=seed_state,
                                  owner_resolver=lambda: solver.owner, state_reporter=state_reporter,
                                  capture=lambda: SolverCapture(solver))


def solve(boundary, angle, output=None, coords=COORDS, owner=None, speed=50.0):
    """Drive one solve the way pyDAFoam.set_solver_input + mphys do."""
    if owner is not None:
        boundary._wrapped.owner = owner
    if coords is not None:
        boundary.setSolverInput("aero_vol_coords", "volCoord", len(coords), coords, [0.0] * len(coords))
    if angle is not None:
        boundary.setSolverInput("patchV", "patchVelocity", 2, [speed, angle], [0.0, 0.0])
    with contextlib.redirect_stdout(output or io.StringIO()):
        return boundary.solvePrimal()


@contextlib.contextmanager
def in_temporary_directory():
    old = Path.cwd()
    with tempfile.TemporaryDirectory() as temporary:
        os.chdir(temporary)
        try:
            yield Path(temporary)
        finally:
            os.chdir(old)


class FakeComm:
    """Single-process stand-in for a non-root rank: adopts the root's parse."""

    def __init__(self, rank, size, root_stats):
        self.rank, self.size, self.root_stats, self.seen = rank, size, root_stats, []

    def allgather(self, value):
        return [value] * self.size

    def bcast(self, value, root=0):
        if isinstance(value, dict) and "residual_required" in value:
            return value                       # the transition assessment
        self.seen.append(value)
        return self.root_stats()


class ThreadWorld:
    """Real collective semantics for several in-process ranks (one thread each)."""

    def __init__(self, size):
        self.size, self.barrier, self.slots = size, threading.Barrier(size, timeout=20), [None] * size
        self.root = None
        self.calls = [[] for _ in range(size)]

    def comm(self, rank):
        world = self

        class Comm:
            def __init__(self):
                self.rank, self.size = rank, world.size

            def allgather(self, value):
                world.calls[rank].append("allgather")
                world.slots[rank] = copy.deepcopy(value)
                world.barrier.wait()
                result = list(world.slots)
                world.barrier.wait()
                return result

            def bcast(self, value, root=0):
                world.calls[rank].append("bcast")
                if rank == root:
                    world.root = copy.deepcopy(value)
                world.barrier.wait()
                result = copy.deepcopy(world.root)
                world.barrier.wait()
                return result

        return Comm()


class PrimalStoppingTests(unittest.TestCase):
    def policy(self, env=None, task="run_driver"):
        return stopping_settings(task, env or {}, 4000)

    def test_cl_stopping_enabled_for_optimizer_validation_and_primary(self):
        for task in ("run_driver", "run_model", "run_primary", "compute_validation_adjoint"):
            options, policy = self.policy({"PRIMAL_MODE": "strict"}, task)
            self.assertTrue(policy["cl_enabled"])
            self.assertEqual(options["primalFuncStdTol"]["funcNames"], ["CL"])
            self.assertGreaterEqual(options["primalMinIters"], 100)

    def test_cold_minimum_is_preserved(self):
        _, policy = self.policy(task="run_model")
        self.assertTrue(policy["cold_start"])
        self.assertEqual(policy["min_iterations"], 1500)

    def test_residual_opt_out_disables_cl_stopping(self):
        options, policy = self.policy({"PRIMAL_STOP_POLICY": "residual"})
        self.assertFalse(policy["cl_enabled"])
        self.assertEqual(options["primalMinIters"], 25)
        self.assertLess(options["primalFuncStdTol"]["stdTol"], 0)

    def test_legacy_restores_original_cold_and_warm_thresholds(self):
        cold, _ = self.policy({"PRIMAL_STOP_POLICY": "legacy"}, "run_model")
        warm, _ = self.policy({"PRIMAL_STOP_POLICY": "legacy"})
        self.assertEqual(cold["primalFuncStdTol"]["stdTol"], .002)
        self.assertEqual(cold["primalFuncStdTol"]["slopeTol"], 1e-5)
        self.assertEqual(warm["primalMinIters"], 25)
        self.assertLess(warm["primalFuncStdTol"]["stdTol"], 0)

    def test_small_fraction_cannot_create_too_short_a_window(self):
        _, policy = self.policy({"PRIMAL_CL_WINDOW_FRACTION": ".01", "PRIMAL_CL_MIN_ITERS": "1"})
        self.assertEqual(policy["min_iterations"], 800)

    def test_invalid_controls_are_rejected(self):
        for key, value in (("PRIMAL_STOP_POLICY", "bad"), ("PRIMAL_MODE", "bad"),
                           ("PRIMAL_CL_STD_TOL", "nan"), ("PRIMAL_CL_STD_TOL", "0"),
                           ("PRIMAL_CL_SLOPE_TOL", "-1"), ("PRIMAL_CL_WINDOW_FRACTION", "1.1"),
                           ("PRIMAL_CL_MIN_ITERS", "0"), ("PRIMAL_CL_MIN_ITERS", "4000")):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                self.policy({key: value})

    def test_control_dictionary_read_ignores_comments(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "controlDict"
            path.write_text("// endTime 5;\nstartTime 0; deltaT 1; /* endTime 9; */ endTime 4000;")
            self.assertEqual(control_end_time(path), 4000)

    def test_recorded_iteration_cap_rewrites_only_end_time(self):
        from primal_stopping import set_control_end_time
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "controlDict"
            original = Path(__file__).resolve().parents[1].joinpath("system/controlDict").read_text()
            path.write_text(original)
            self.assertEqual(set_control_end_time(path, "8000"), (4000, 8000))
            self.assertEqual(path.read_text(), original.replace("endTime 4000;", "endTime 8000;"))
            for bad in ("999", "20001", "8e3", "-8000", "x", ""):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    set_control_end_time(path, bad)
            self.assertEqual(control_end_time(path), 8000)

    def test_nonstandard_time_scaling_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "controlDict"
            for content in ("startTime 1; deltaT 1; endTime 4000;", "startTime 0; deltaT .5; endTime 4000;",
                            "startTime 0; deltaT 1;", "startTime 0; deltaT 1; endTime 0;"):
                path.write_text(content)
                with self.assertRaises(ValueError):
                    control_end_time(path)

    # -- policy ------------------------------------------------------------------
    def test_production_defaults_follow_the_task_1_4_decision(self):
        options, policy = self.policy()
        self.assertEqual(policy["schema_version"], 3)
        self.assertEqual(policy["std_tolerance"], 1e-4)
        self.assertEqual(policy["slope_tolerance_per_iteration"], 1e-7)
        self.assertEqual(policy["window_fraction"], 0.25)
        self.assertEqual(options["primalMinIters"], 100)
        self.assertEqual(policy["angle_change_rule"], "residual")
        self.assertEqual(policy["transition_rule"], "residual")
        self.assertEqual(policy["co_requirements"]["continuity_max"], None)
        self.assertEqual(self.policy({"PRIMAL_ANGLE_CHANGE_RULE": "none"})[1]["transition_rule"], "none")
        for env in ({"PRIMAL_STOP_POLICY": "residual"}, {"PRIMAL_STOP_POLICY": "legacy"}):
            self.assertEqual(self.policy(env)[1]["angle_change_rule"], "none")
            self.assertEqual(self.policy(env)[1]["transition_rule"], "none")

    def test_policy_declares_the_cumulative_budget(self):
        _, policy = self.policy()
        budget = policy["iteration_budget"]
        self.assertEqual((budget["cumulative_cap"], budget["per_invocation_cap"]), (4000, 4000))
        self.assertEqual(budget["continuation_requires_remaining_above"], 101)
        self.assertFalse(budget["exact_interruption_available"])
        self.assertEqual(budget["max_overshoot"], 3898)
        self.assertFalse(STOPPING_CONTRACT["budget"]["exact_interruption_available"])
        self.assertEqual(STOPPING_CONTRACT["policy_schema_version"], policy["schema_version"])
        json.dumps(policy, allow_nan=False)

    def test_co_requirement_and_rule_controls_are_validated(self):
        _, policy = self.policy({"PRIMAL_CL_CONTINUITY_MAX": "1e-6", "PRIMAL_CL_FIELD_RESIDUAL_MAX": "1e-5"})
        self.assertEqual(policy["co_requirements"]["continuity_max"], 1e-6)
        self.assertEqual(policy["co_requirements"]["field_residual_max"], 1e-5)
        for key, value in (("PRIMAL_CL_CONTINUITY_MAX", "-1"), ("PRIMAL_CL_FIELD_RESIDUAL_MAX", "nan"),
                           ("PRIMAL_ANGLE_CHANGE_RULE", "sometimes")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.policy({key: value})

    def test_seed_angle_comes_from_the_seed_field(self):
        with tempfile.TemporaryDirectory() as temporary:
            case = Path(temporary)
            self.assertEqual(seed_state_angle_deg(case)[0], None)
            (case / "U").write_text("internalField uniform (50 0 0);\n inout { inletValue $internalField; }")
            self.assertAlmostEqual(seed_state_angle_deg(case)[0], 0.0)
            ux, uy = 50 * 0.9665, 50 * 0.2567
            (case / "U").write_text(f"internalField nonuniform List<vector> 2((1 2 0)(3 4 0));\n"
                                    f"inletValue uniform ({ux} {uy} 0);")
            angle, source = seed_state_angle_deg(case)
            self.assertAlmostEqual(angle, 14.87, places=1)
            self.assertIn("inletValue", source)
            (case / "U").write_text("internalField nonuniform List<vector> 1((1 2 0));")
            self.assertEqual(seed_state_angle_deg(case)[0], None)

    # -- criterion parsing from the solver's final statistics -----------------------
    def test_parser_identifies_each_criterion_and_the_cap(self):
        residual = parse_stop_statistics(stop_text(1245), 4000, 1245)
        self.assertEqual((residual["criterion"], residual["iteration"]), ("residual", 1245))
        self.assertEqual(residual["continuity_error"], 3.7e-9)
        cl = parse_stop_statistics(stop_text(289, "cl", std=9.3e-5, slope=-7.4e-7, std_tol="0.0001",
                                             slope_tol="1e-06"), 4000, 289)
        self.assertEqual(cl["criterion"], "cl")
        self.assertAlmostEqual(cl["relative_slope_per_iteration"], 7.4e-7)
        cap = parse_stop_statistics(stop_text(4000, "cap"), 4000, 4000)
        self.assertEqual(cap["criterion"], "iteration_cap")

    def test_parser_never_assumes_convergence(self):
        self.assertIsNone(parse_stop_statistics("", 4000, 500)["criterion"])
        self.assertIsNone(parse_stop_statistics(stop_text(500, "cap"), 4000, 500)["criterion"])
        self.assertIsNone(parse_stop_statistics(stop_text(500, "residual"), 4000, 501)["criterion"])
        self.assertIsNone(parse_stop_statistics(stop_text(500, "cl", std="nan"), 4000, 500)["criterion"])
        self.assertIsNone(parse_stop_statistics(stop_text(500, "cl", std=1e-3), 4000, 500)["criterion"])
        bad = stop_text(500).replace("9.95655349231e-08", "2e-07")
        self.assertIsNone(parse_stop_statistics(bad, 4000, 500)["criterion"])

    def test_criterion_coincident_with_the_cap_is_a_cap_stop(self):
        stats = parse_stop_statistics(stop_text(4000, "residual"), 4000, 4000)
        self.assertEqual(stats["criterion"], "iteration_cap")
        self.assertEqual(stats["coincident_criterion"], "residual")

    def test_last_stop_marker_wins_for_a_multi_invocation_text(self):
        text = stop_text(289, "cl", std_tol="0.0001") + stop_text(1500, "residual")
        self.assertEqual(parse_stop_statistics(text, 4000, 1500)["criterion"], "residual")

    # -- runtime guard: every branch ---------------------------------------------
    def test_residual_stop_is_accepted_and_recorded(self):
        _, policy = self.policy()
        records, solver = [], ScriptedSolver([(1245, 3.3946931, stop_text(1245))])
        boundary = make_boundary(solver, policy, records)
        self.assertEqual(solve(boundary, SEED), 0)
        record = records[0]
        self.assertTrue(record["accepted"])
        self.assertEqual((record["criterion"], record["basis"], record["invocations"]), ("residual", "residual", 1))
        self.assertEqual(record["angle_change"]["rule_applied"], "cl_allowed")
        self.assertEqual(record["transition"]["reasons"], [])
        self.assertTrue(record["solver_convergence"]["residual_converged"])
        self.assertTrue(record["budget"]["eligible"])
        self.assertEqual(boundary.unrelated("value"), "value")
        json.dumps(records, allow_nan=False)

    def test_cl_stop_on_a_same_angle_solve_is_accepted(self):
        _, policy = self.policy()
        records = []
        solver = ScriptedSolver([(101, 3.3947, stop_text(101, "cl"))])
        self.assertEqual(solve(make_boundary(solver, policy, records), SEED), 0)
        self.assertEqual((records[0]["criterion"], records[0]["basis"]), ("cl", "cl_only"))
        self.assertEqual(records[0]["co_requirements"]["continuity"]["status"], "not_required")

    def test_iteration_cap_is_rejected_whatever_the_native_status(self):
        _, policy = self.policy()
        for iteration in (4000, 4000.0):
            records, solver = [], ScriptedSolver([(iteration, 3.4, stop_text(4000, "cap"))])
            self.assertEqual(solve(make_boundary(solver, policy, records), SEED), 1)
            self.assertEqual((records[0]["accepted"], records[0]["criterion"], records[0]["basis"],
                              records[0]["rejection_reason"]),
                             (False, "iteration_cap", "not_converged", "iteration_cap"))
            self.assertFalse(records[0]["solver_convergence"]["converged"])
        records, solver = [], ScriptedSolver([(4000, 3.4, stop_text(4000, "residual"))])
        self.assertEqual(solve(make_boundary(solver, policy, records), SEED), 1)
        self.assertEqual(records[0]["final_statistics"]["coincident_criterion"], "residual")

    def test_stop_without_verifiable_statistics_is_rejected(self):
        _, policy = self.policy()
        for text in ("", stop_text(500, "cap"), stop_text(500, "residual").replace("Time = 500", "Time = 499")):
            records, solver = [], ScriptedSolver([(500, 3.4, text)])
            self.assertEqual(solve(make_boundary(solver, policy, records), SEED), 1)
            self.assertIsNone(records[0]["criterion"])
            self.assertFalse(records[0]["accepted"])
        records = []
        self.assertEqual(solve(PrimalStoppingBoundary(ScriptedSolver(iteration=500), policy, records.append),
                               SEED), 1)
        self.assertEqual(records[0]["rejection_reason"], "no_final_statistics")

    def test_native_tolerances_must_be_the_policy_tolerances(self):
        _, policy = self.policy()
        pilot = stop_text(289, "cl", slope_tol="1e-06")
        records, solver = [], ScriptedSolver([(289, 3.4, pilot)])
        self.assertEqual(solve(make_boundary(solver, policy, records), SEED), 1)
        self.assertEqual(records[0]["rejection_reason"], "statistics_tolerance_mismatch")

    def test_nonfinite_cl_or_iteration_and_premature_exit_are_rejected(self):
        _, policy = self.policy()
        for solver in (ScriptedSolver(cl=float("nan")), ScriptedSolver(iteration=float("inf")),
                       ScriptedSolver([(100, 3.4, stop_text(100, "residual"))])):
            records = []
            self.assertEqual(solve(make_boundary(solver, policy, records), SEED), 1)
            json.dumps(records, allow_nan=False)
            self.assertFalse(records[0]["accepted"])

    def test_existing_native_failure_is_preserved_without_reading_invalid_state(self):
        _, policy = self.policy()
        solver = ScriptedSolver(status=7)
        solver.getPrevPrimalSolTime = lambda: self.fail("Must not query a failed native solve")
        self.assertEqual(solve(make_boundary(solver, policy), SEED), 7)

    # -- angle-change rule (a transition) ---------------------------------------------
    def test_cl_stop_on_an_angle_change_solve_continues_until_residual(self):
        _, policy = self.policy()
        records = []
        solver = ScriptedSolver([(289, 3.3397, stop_text(289, "cl")),
                                 (1500, 3.36566, stop_text(1500, "residual"))])
        with in_temporary_directory() as temporary:
            (temporary / "289").mkdir()
            self.assertEqual(solve(make_boundary(solver, policy, records), PROBE), 0)
            self.assertFalse((temporary / "289").exists())
        record = records[0]
        self.assertEqual(solver.calls, 2)
        self.assertEqual((record["criterion"], record["invocations"], record["cumulative_iterations"]),
                         ("residual", 2, 1789))
        self.assertEqual([x["criterion"] for x in record["invocation_log"]], ["cl", "residual"])
        self.assertEqual(record["angle_change"]["rule_applied"], "residual_required")
        self.assertIn("angle_changed", record["transition"]["reasons"])
        self.assertEqual(record["CL"], 3.36566)
        self.assertEqual((record["budget"]["continuations"], record["budget"]["remaining"]), (1, 2211))

    def test_continuation_is_announced_in_the_log(self):
        _, policy = self.policy()
        solver = ScriptedSolver([(289, 3.3, stop_text(289, "cl")), (900, 3.36, stop_text(900, "residual"))])
        output = io.StringIO()
        with in_temporary_directory():
            solve(make_boundary(solver, policy, []), PROBE, output)
        line = [x for x in output.getvalue().splitlines() if x.startswith(CONTINUE_PREFIX)]
        self.assertEqual(len(line), 1)
        announced = json.loads(line[0][len(CONTINUE_PREFIX):])
        self.assertEqual((announced["iteration"], announced["remaining_budget"]), (289, 3711))

    def test_parallel_continuation_removes_only_the_superseded_processor_directory(self):
        _, policy = self.policy()
        solver = ScriptedSolver([(289, 3.3, stop_text(289, "cl")), (900, 3.36, stop_text(900, "residual"))])
        comm = FakeComm(3, 4, lambda: parse_stop_statistics(solver.last_text, 4000, solver.iteration))
        with in_temporary_directory() as temporary:
            for name in ("processor3/289", "processor3/0", "processor0/289"):
                (temporary / name).mkdir(parents=True)
            boundary = make_boundary(solver, policy, comm=comm,
                                     seed_state=warm_state(SEED) | {"coords_digest": coords_digest(ranks=4)})
            self.assertEqual(solve(boundary, PROBE), 0)
            self.assertFalse((temporary / "processor3/289").exists())
            self.assertTrue((temporary / "processor3/0").exists())
            self.assertTrue((temporary / "processor0/289").exists())

    def test_endless_cl_stops_on_an_angle_change_solve_are_rejected(self):
        _, policy = self.policy()
        records = []
        script = [(300 + i, 3.34, stop_text(300 + i, "cl")) for i in range(60)]
        solver = ScriptedSolver(script)
        with in_temporary_directory():
            self.assertEqual(solve(make_boundary(solver, policy, records), PROBE), 1)
        self.assertEqual(records[0]["rejection_reason"], "transition_requires_residual")
        self.assertEqual(records[0]["criterion"], "cl")
        self.assertFalse(records[0]["accepted"])
        self.assertTrue(records[0]["budget"]["continuation_refused"])
        self.assertLessEqual(solver.calls, policy["max_invocations"])

    def test_residual_stop_on_an_angle_change_solve_is_accepted_directly(self):
        _, policy = self.policy()
        records, solver = [], ScriptedSolver([(2786, 3.3656, stop_text(2786))])
        self.assertEqual(solve(make_boundary(solver, policy, records), PROBE), 0)
        self.assertEqual((solver.calls, records[0]["criterion"]), (1, "residual"))

    def test_rule_none_allows_cl_stops_on_angle_change_solves(self):
        _, policy = self.policy({"PRIMAL_ANGLE_CHANGE_RULE": "none"})
        records, solver = [], ScriptedSolver([(289, 3.34, stop_text(289, "cl"))])
        self.assertEqual(solve(make_boundary(solver, policy, records), PROBE), 0)
        self.assertEqual(records[0]["criterion"], "cl")
        self.assertIn("angle_changed", records[0]["transition"]["reasons"])
        self.assertFalse(records[0]["transition"]["residual_required"])

    def test_unknown_seed_or_input_is_treated_as_an_angle_change(self):
        _, policy = self.policy()
        for seed, angle in ((None, SEED), (SEED, None)):
            records, solver = [], ScriptedSolver([(289, 3.34, stop_text(289, "cl")),
                                                  (900, 3.36, stop_text(900, "residual"))])
            boundary = make_boundary(solver, policy, records, seed=seed)
            with in_temporary_directory():
                self.assertEqual(solve(boundary, angle), 0)
            self.assertEqual(records[0]["angle_change"]["rule_applied"], "residual_required")
            self.assertEqual(solver.calls, 2)
        self.assertIn("angle_unknown", records[0]["transition"]["reasons"])

    def test_state_angle_follows_the_shared_solver_sequence(self):
        _, policy = self.policy()
        records, solver = [], ScriptedSolver([
            (101, 3.3947, stop_text(101, "cl")),            # high_lift at the seed angle
            (2786, 3.3656, stop_text(2786)),                # probe, one degree lower
            (1245, 3.3947, stop_text(1245)),                # back at the seed angle: a change again
            (101, 3.3947, stop_text(101, "cl")),            # same angle again, state converged
        ])
        boundary = make_boundary(solver, policy, records)
        for angle, owner in ((SEED, "high_lift"), (PROBE, "stall_probe"), (SEED, "high_lift"),
                             (SEED, "high_lift")):
            self.assertEqual(solve(boundary, angle, owner=owner), 0)
        self.assertEqual([r["angle_change"]["rule_applied"] for r in records],
                         ["cl_allowed", "residual_required", "residual_required", "cl_allowed"])
        self.assertEqual([r["criterion"] for r in records], ["cl", "residual", "residual", "cl"])
        self.assertEqual([r["angle_change"]["state_deg"] for r in records], [SEED, SEED, PROBE, SEED])
        self.assertEqual(records[1]["transition"]["reasons"], ["angle_changed", "scenario_owner_changed"])

    def test_a_rejected_solve_leaves_an_unconverged_state_that_needs_residual(self):
        _, policy = self.policy()
        records, solver = [], ScriptedSolver([
            (4000, 3.4, stop_text(4000, "cap")),
            (101, 3.4, stop_text(101, "cl")), (900, 3.4, stop_text(900, "residual"))])
        boundary = make_boundary(solver, policy, records)
        self.assertEqual(solve(boundary, SEED), 1)
        with in_temporary_directory():
            self.assertEqual(solve(boundary, SEED), 0)
        self.assertEqual(records[1]["angle_change"]["rule_applied"], "residual_required")
        self.assertIn("predecessor_not_accepted", records[1]["transition"]["reasons"])
        self.assertEqual(records[1]["criterion"], "residual")

    # -- explicit transition state (T03) -----------------------------------------------------
    def test_unchanged_warm_solves_keep_the_native_cl_rule(self):
        """Regression: repeated true warm solves (same owner, angle, coordinates) stop on CL."""
        _, policy = self.policy()
        records, solver = [], ScriptedSolver([(101 + i, 3.3947, stop_text(101 + i, "cl")) for i in range(3)])
        boundary = make_boundary(solver, policy, records)
        self.assertEqual([solve(boundary, SEED) for _ in range(3)], [0, 0, 0])
        self.assertEqual([r["angle_change"]["rule_applied"] for r in records], ["cl_allowed"] * 3)
        self.assertEqual([r["transition"]["state"]["origin"] for r in records],
                         ["certified_seed", "solve", "solve"])
        self.assertEqual(solver.calls, 3)

    def test_same_angle_mapped_seed_is_a_transition_real_p3mm_stop(self):
        """Findings 21 item 4: the +3 mm mapped strict solve fired a CL stop at 198
        (CL 3.39894, +3.6e-3). An uncertified (mapped) seed at the unchanged angle
        must continue it to a residual stop; only a certified warm state accepts it."""
        data = json.loads((FIXTURES / "p3mm_mapped_first_stop.json").read_text())
        first, final = data["first_stop"], data["residual_converged_stop"]
        angle = data["operating_angle_deg"]
        text = stop_text(first["iteration"], "cl", std=first["relative_std"],
                         slope=first["relative_slope_per_iteration"], continuity=first["continuity"],
                         field=first["p_initial_residual"])
        _, policy = self.policy({"PRIMAL_MODE": "strict"})
        script = [(first["iteration"], first["CL"], text),
                  (int(final["iteration"]), final["CL"], stop_text(int(final["iteration"])))]
        with tempfile.TemporaryDirectory() as temporary:
            case = Path(temporary)
            (case / "0").mkdir()
            (case / "0/U").write_text(f"internalField uniform (50 0 0);\ninletValue uniform (48.33 12.79 0);")
            seed = load_seed_state(case)
        self.assertEqual((seed["source"], seed["reasons"]), ("uncertified", ["no_certificate"]))
        records, solver = [], ScriptedSolver(script)
        with in_temporary_directory():
            self.assertEqual(solve(make_boundary(solver, policy, records, seed_state=seed["state"]), angle), 0)
        record = records[0]
        self.assertEqual(record["angle_change"]["differs"], True)          # unknown state angle
        self.assertIn("seed_uncertified", record["transition"]["reasons"])
        self.assertEqual([x["criterion"] for x in record["invocation_log"]], ["cl", "residual"])
        self.assertEqual(record["CL"], final["CL"])
        self.assertGreater(first["CL"] - final["CL"], 3e-3)
        # Even when the template angle equals the operating angle, a mapped seed is
        # never warm: an uncertified state carrying that angle still requires residual.
        mapped = solve_state(origin="uncertified_seed", accepted=None, angle_deg=angle, owner="high_lift",
                             operating={"patchV": [50.0, "angle"]}, coords_digest=coords_digest(),
                             unknown_reasons=["seed_uncertified"])
        records, solver = [], ScriptedSolver(list(script))
        with in_temporary_directory():
            solve(make_boundary(solver, policy, records, seed_state=mapped), angle)
        self.assertEqual(records[0]["transition"]["reasons"], ["seed_uncertified"])
        self.assertEqual(records[0]["CL"], final["CL"])
        # The same stop on a certified warm state is accepted: that is the hazard.
        records, solver = [], ScriptedSolver(list(script))
        solve(make_boundary(solver, policy, records, seed=angle), angle)
        self.assertEqual((records[0]["criterion"], records[0]["CL"]), ("cl", first["CL"]))

    def test_same_angle_in_memory_deformation_is_a_transition(self):
        """IDWarp coordinates passed to DAFoam change while the on-disk mesh does not."""
        _, policy = self.policy()
        records, solver = [], ScriptedSolver([
            (101, 3.3947, stop_text(101, "cl")),
            (150, 3.3950, stop_text(150, "cl")), (700, 3.3951, stop_text(700, "residual")),
            (101, 3.3951, stop_text(101, "cl"))])
        boundary = make_boundary(solver, policy, records)
        with in_temporary_directory():
            self.assertEqual(solve(boundary, SEED), 0)
            self.assertEqual(solve(boundary, SEED, coords=DEFORMED), 0)
            self.assertEqual(solve(boundary, SEED, coords=DEFORMED), 0)
        self.assertEqual([r["angle_change"]["rule_applied"] for r in records],
                         ["cl_allowed", "residual_required", "cl_allowed"])
        self.assertEqual(records[1]["transition"]["reasons"], ["mesh_coordinates_changed"])
        self.assertFalse(records[1]["angle_change"]["differs"])
        self.assertEqual(records[1]["criterion"], "residual")

    def test_mesh_update_outside_set_solver_input_is_observed(self):
        _, policy = self.policy()
        records, solver = [], ScriptedSolver([(101, 3.3947, stop_text(101, "cl")),
                                              (150, 3.39, stop_text(150, "cl")), (700, 3.39, stop_text(700))])
        boundary = make_boundary(solver, policy, records)
        with in_temporary_directory():
            solve(boundary, SEED)
            boundary.updateOFMesh(DEFORMED)
            solve(boundary, SEED, coords=None)
        self.assertEqual(solver.mutations[0], ("updateOFMesh", DEFORMED))
        self.assertEqual(records[1]["transition"]["reasons"], ["mesh_coordinates_changed"])

    def test_scenario_exchange_at_the_same_angle_is_a_transition(self):
        _, policy = self.policy()
        records, solver = [], ScriptedSolver([(101, 3.39, stop_text(101, "cl")),
                                              (120, 3.39, stop_text(120, "cl")), (600, 3.39, stop_text(600))])
        boundary = make_boundary(solver, policy, records)
        with in_temporary_directory():
            solve(boundary, SEED, owner="high_lift")
            solve(boundary, SEED, owner="other_scenario")
        self.assertEqual(records[1]["transition"]["reasons"], ["scenario_owner_changed"])
        self.assertEqual(records[1]["criterion"], "residual")
        # An unidentifiable owner is never warm.
        records, solver = [], ScriptedSolver([(101, 3.39, stop_text(101, "cl")), (600, 3.39, stop_text(600))])
        boundary = make_boundary(solver, policy, records)
        with in_temporary_directory():
            solve(boundary, SEED, owner="")
        self.assertIn("scenario_owner_changed", records[0]["transition"]["reasons"])

    def test_failed_native_predecessor_requires_residual_at_the_same_angle(self):
        _, policy = self.policy()
        records, solver = [], ScriptedSolver([(0, 3.4, "", 7), (120, 3.39, stop_text(120, "cl")),
                                              (600, 3.39, stop_text(600))])
        boundary = make_boundary(solver, policy, records)
        self.assertEqual(solve(boundary, SEED), 7)
        with in_temporary_directory():
            self.assertEqual(solve(boundary, SEED), 0)
        self.assertEqual(records[0]["rejection_reason"], "native_failure")
        self.assertEqual(records[1]["transition"]["state"]["origin"], "failed_solve")
        self.assertIn("predecessor_not_accepted", records[1]["transition"]["reasons"])
        self.assertEqual(records[1]["criterion"], "residual")

    def test_operating_condition_change_at_the_same_angle_is_a_transition(self):
        _, policy = self.policy()
        records, solver = [], ScriptedSolver([(101, 3.39, stop_text(101, "cl")),
                                              (120, 3.39, stop_text(120, "cl")), (600, 3.39, stop_text(600))])
        boundary = make_boundary(solver, policy, records)
        with in_temporary_directory():
            solve(boundary, SEED)
            solve(boundary, SEED + 5e-7, speed=51.0)
        self.assertEqual(records[1]["transition"]["reasons"], ["operating_condition_changed"])
        self.assertFalse(records[1]["angle_change"]["differs"])        # within the angle tolerance

    def test_state_restored_by_set_states_keeps_its_context(self):
        """mphys linearize/setStates writes a known scenario's fields back: the state
        regains that scenario's context; unidentified fields are a transition."""
        _, policy = self.policy()
        records, solver = [], ScriptedSolver([
            (101, 3.3947, stop_text(101, "cl")), (2786, 3.3656, stop_text(2786)),
            (101, 3.3947, stop_text(101, "cl")),
            (110, 3.3947, stop_text(110, "cl")), (900, 3.3947, stop_text(900))])
        boundary = make_boundary(solver, policy, records)
        with in_temporary_directory():
            solve(boundary, SEED, owner="high_lift")
            high_lift = [0.0] * 3
            boundary.getOFFields(high_lift)                        # pyDAFoam.getStates
            boundary.updateOFFields(list(high_lift))               # pyDAFoam.setStates
            solve(boundary, PROBE, owner="stall_probe")
            probe = [0.0] * 3
            boundary.getOFFields(probe)
            boundary.updateOFFields(list(high_lift))               # linearize(high_lift)
            solve(boundary, SEED, owner="high_lift")
            boundary.updateOFFields([9.0, 9.0, 9.0])               # unidentified fields
            solve(boundary, SEED, owner="high_lift")
        self.assertEqual([r["angle_change"]["rule_applied"] for r in records],
                         ["cl_allowed", "residual_required", "cl_allowed", "residual_required"])
        self.assertEqual(records[2]["transition"]["state"]["solve_index"], 1)
        self.assertIn("fields_replaced", records[3]["transition"]["reasons"])

    def test_other_field_or_mesh_writes_make_the_state_unknown(self):
        _, policy = self.policy()
        records, solver = [], ScriptedSolver([(101, 3.39, stop_text(101, "cl")),
                                              (120, 3.39, stop_text(120, "cl")), (600, 3.39, stop_text(600))])
        boundary = make_boundary(solver, policy, records)
        with in_temporary_directory():
            solve(boundary, SEED)
            boundary.setPrimalInitialConditions()
            solve(boundary, SEED)
        self.assertEqual(solver.mutations, [("setPrimalInitialConditions",)])
        self.assertIn("fields_replaced", records[1]["transition"]["reasons"])
        self.assertEqual(records[1]["criterion"], "residual")

    def test_state_reporter_receives_the_state_left_behind(self):
        _, policy = self.policy()
        reports, solver = [], ScriptedSolver([(1245, 3.39, stop_text(1245)), (4000, 3.3, stop_text(4000, "cap"))])
        boundary = make_boundary(solver, policy, seed=None, state_reports=reports)
        solve(boundary, SEED)
        self.assertEqual(reports[0][0]["accepted"], True)
        self.assertEqual((reports[0][0]["owner"], reports[0][0]["angle_deg"], reports[0][1]),
                         ("high_lift", SEED, 1))
        self.assertEqual(reports[0][0]["coords_digest"], coords_digest())
        solve(boundary, SEED)
        self.assertEqual((reports[1][0]["accepted"], reports[1][0]["origin"]), (False, "rejected_solve"))
        provenance = state_provenance("run_primary", reports[0][0], 1)
        json.dumps(provenance, allow_nan=False)
        self.assertEqual(provenance["kind"], "primal_state_provenance")

    def test_assess_transition_is_conservative_for_missing_context(self):
        _, policy = self.policy()
        self.assertEqual(assess_transition(policy, None, {})["reasons"],
                         ["state_unknown", "angle_unknown", "operating_condition_unknown",
                          "mesh_coordinates_unknown", "owner_unknown"])
        warm = warm_state()
        request = {"owner": "high_lift", "angle_deg": SEED, "operating": {"patchV": [50.0, "angle"]},
                   "coords_digest": coords_digest(), "fields_replaced": False}
        self.assertEqual(assess_transition(policy, warm, request)["reasons"], [])
        self.assertFalse(assess_transition(policy, warm, request)["residual_required"])
        unknown_operating = dict(request, operating=None)          # an unparseable solver input
        self.assertEqual(assess_transition(policy, warm, unknown_operating)["reasons"],
                         ["operating_condition_unknown"])
        self.assertTrue(assess_transition(policy, warm, unknown_operating)["residual_required"])

    def test_owner_is_the_calling_openmdao_scenario(self):
        class System:
            def __init__(self, pathname):
                self.pathname = pathname

            def solve_nonlinear(self):
                return Solver().call()

        class Solver:
            def call(self):
                return scenario_owner_from_stack()

        self.assertEqual(System("high_lift.coupling.aero").solve_nonlinear(), "high_lift")
        self.assertEqual(System("stall_probe.coupling.aero").solve_nonlinear(), "stall_probe")
        self.assertIsNone(Solver().call())

    # -- seed certificate (restored state across processes) --------------------------------
    def write_case(self, root, fields=None):
        (root / "constant/polyMesh").mkdir(parents=True)
        for name, text in (("points", "((0 0 0) (1 0 0))"), ("faces", "(4(0 1 2 3))"),
                           ("owner", "(0)"), ("neighbour", "()"), ("boundary", "(main)")):
            (root / "constant/polyMesh" / name).write_text(text)
        (root / "0").mkdir()
        for name, text in (fields or {"U": "converged U", "p": "converged p"}).items():
            (root / "0" / name).write_text(text)

    def certify(self, root, state=None, task="run_primary"):
        archive = root / "candidate/case_state"
        archive.mkdir(parents=True)
        shutil.copytree(root / "constant/polyMesh", archive / "polyMesh")
        shutil.copytree(root / "0", archive / "0")
        provenance = root / "logs/primal_state_provenance.json"
        provenance.parent.mkdir(exist_ok=True)
        state = state or solve_state(origin="solve", accepted=True, owner="high_lift", angle_deg=SEED,
                                     operating={"patchV": [50.0, "angle"]}, coords_digest=coords_digest(),
                                     criterion="residual", solve_index=1)
        provenance.write_text(json.dumps(state_provenance(task, state, 1)))
        output = root / "candidate/primal_seed_certificate.json"
        bind_seed_certificate(provenance, archive, output, require_owner="high_lift",
                              require_task="run_primary")
        shutil.copy(output, root / "logs/primal_seed_certificate.json")
        return output

    def test_exactly_restored_certified_seed_is_warm(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.write_case(root)
            self.certify(root)
            seed = load_seed_state(root)
        self.assertEqual((seed["source"], seed["reasons"]), ("certified", []))
        self.assertEqual((seed["state"]["owner"], seed["state"]["angle_deg"]), ("high_lift", SEED))
        _, policy = self.policy({"PRIMAL_MODE": "strict"}, "compute_validation_adjoint")
        records, solver = [], ScriptedSolver([(104, 3.39466, stop_text(104, "cl"))])
        self.assertEqual(solve(make_boundary(solver, policy, records, seed_state=seed["state"]), SEED), 0)
        self.assertEqual((records[0]["criterion"], records[0]["angle_change"]["rule_applied"]),
                         ("cl", "cl_allowed"))

    def test_mapped_remeshed_or_restored_other_seed_is_uncertified(self):
        cases = {
            "seed_fields_changed": lambda root: (root / "0/U").write_text("mapFields interior"),
            "seed_mesh_coordinates_changed": lambda root: (root / "constant/polyMesh/points").write_text("((0 0 0) (1.001 0 0))"),
            "seed_mesh_connectivity_changed": lambda root: (root / "constant/polyMesh/faces").write_text("(4(0 1 3 2))"),
        }
        for expected, change in cases.items():
            with self.subTest(expected), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                self.write_case(root)
                self.certify(root)
                change(root)
                seed = load_seed_state(root)
                self.assertEqual(seed["source"], "certificate_rejected")
                self.assertEqual(seed["reasons"], [expected])
                self.assertIsNone(seed["state"]["accepted"])
                self.assertIn("seed_uncertified", seed["state"]["unknown_reasons"])
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.write_case(root)
            (root / "logs").mkdir()
            (root / "logs/primal_seed_certificate.json").write_text("{not json")
            self.assertEqual(load_seed_state(root)["reasons"], ["unreadable_certificate"])

    def test_certificate_requires_an_accepted_owned_primary_state(self):
        bad_states = {
            "state_not_accepted": solve_state(origin="rejected_solve", accepted=False, owner="high_lift"),
            "owner_mismatch": solve_state(origin="solve", accepted=True, owner="stall_probe", angle_deg=PROBE,
                                          coords_digest=coords_digest(), criterion="residual"),
            "coords_digest_unknown": solve_state(origin="solve", accepted=True, owner="high_lift",
                                                 angle_deg=SEED, criterion="residual"),
        }
        for problem, state in bad_states.items():
            with self.subTest(problem), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                self.write_case(root)
                with self.assertRaisesRegex(ValueError, problem):
                    self.certify(root, state)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.write_case(root)
            with self.assertRaisesRegex(ValueError, "task_mismatch"):
                self.certify(root, task="run_model")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = stopping_main(["bind-seed-certificate", "--provenance", str(root / "missing.json"),
                                      "--state-dir", str(root), "--output", str(root / "c.json")])
            self.assertEqual(code, 1)
            self.assertFalse(json.loads(out.getvalue())["certified"])
            self.assertFalse((root / "c.json").exists())

    def test_runscript_and_workflow_wire_the_explicit_state(self):
        source = (ROOT / "runScript.py").read_text()
        self.assertIn('seed_state=SEED_STATE["state"]', source)
        self.assertIn("owner_resolver=scenario_owner_from_stack", source)
        self.assertNotIn("seed_angle=", source)
        workflow = (ROOT / "robust_validation_workflow.sh").read_text()
        self.assertIn("bind-seed-certificate", workflow)
        self.assertIn("--require-owner high_lift --require-task run_primary", workflow)
        self.assertIn("rm -f logs/baseline.json logs/primary_state.json logs/primal_state_provenance.json",
                      workflow)

    # -- cumulative iteration budget ---------------------------------------------------------
    def test_review_probe_3900_cl_plus_500_residual_is_not_an_in_budget_solve(self):
        """Section 23 P1: before T03 this returned 0 with cumulative 4400 at cap 4000."""
        _, policy = self.policy()
        records, solver = [], ScriptedSolver([(3900, 3.4, stop_text(3900, "cl")),
                                              (500, 3.4, stop_text(500, "residual"))])
        with in_temporary_directory():
            self.assertEqual(solve(make_boundary(solver, policy, records), PROBE), 1)
        record = records[0]
        self.assertEqual(solver.calls, 1)                    # remaining 100 < 101: not continued
        self.assertEqual((record["accepted"], record["rejection_reason"], record["basis"]),
                         (False, "transition_requires_residual", "not_converged"))
        self.assertEqual(record["solver_convergence"], {"criterion": "cl", "converged": True,
                                                        "residual_converged": False})
        self.assertEqual((record["budget"]["cumulative_iterations"], record["budget"]["remaining"],
                          record["budget"]["continuation_refused"]), (3900, 100, True))

    def test_continued_solve_over_budget_is_rejected_but_keeps_its_residual_convergence(self):
        _, policy = self.policy()
        records, solver = [], ScriptedSolver([(3800, 3.4, stop_text(3800, "cl")),
                                              (500, 3.41, stop_text(500, "residual")),
                                              (120, 3.41, stop_text(120, "cl")), (900, 3.41, stop_text(900))])
        boundary = make_boundary(solver, policy, records)
        with in_temporary_directory():
            self.assertEqual(solve(boundary, PROBE), 1)
            self.assertEqual(solve(boundary, PROBE), 0)
        record = records[0]
        self.assertEqual((record["accepted"], record["criterion"], record["basis"], record["rejection_reason"]),
                         (False, "residual", "over_budget", "iteration_budget_exceeded"))
        self.assertTrue(record["solver_convergence"]["residual_converged"])
        self.assertEqual((record["budget"]["cumulative_iterations"], record["budget"]["overshoot"],
                          record["budget"]["eligible"]), (4300, 300, False))
        self.assertIsNone(scenario_convergence_basis([record["basis"]]))
        self.assertIn("predecessor_not_accepted", records[1]["transition"]["reasons"])

    def test_exact_cap_is_ineligible_and_one_below_is_accepted(self):
        _, policy = self.policy()
        for second, accepted, eligible, remaining in ((500, False, False, 0), (499, True, True, 1)):
            records, solver = [], ScriptedSolver([(3500, 3.4, stop_text(3500, "cl")),
                                                  (second, 3.4, stop_text(second, "residual"))])
            with in_temporary_directory():
                solve(make_boundary(solver, policy, records), PROBE)
            budget = records[0]["budget"]
            self.assertEqual((records[0]["accepted"], budget["eligible"], budget["remaining"], budget["overshoot"]),
                             (accepted, eligible, remaining, 0))
            self.assertEqual(records[0]["criterion"], "residual")

    def test_continuation_guard_boundary(self):
        _, policy = self.policy()
        for first, calls in ((3898, 2), (3899, 1)):
            records, solver = [], ScriptedSolver([(first, 3.4, stop_text(first, "cl")),
                                                  (101, 3.4, stop_text(101, "residual"))])
            with in_temporary_directory():
                solve(make_boundary(solver, policy, records), PROBE)
            self.assertEqual(solver.calls, calls)
        self.assertEqual(records[0]["rejection_reason"], "transition_requires_residual")

    def test_repeated_cl_stops_stop_continuing_when_no_in_budget_stop_remains(self):
        _, policy = self.policy()
        records, solver = [], ScriptedSolver([(1000, 3.4, stop_text(1000, "cl"))] * 6)
        with in_temporary_directory():
            self.assertEqual(solve(make_boundary(solver, policy, records), PROBE), 1)
        self.assertEqual(solver.calls, 4)
        self.assertEqual((records[0]["budget"]["cumulative_iterations"], records[0]["criterion"]), (4000, "cl"))

    def test_native_failure_inside_a_continuation_is_reported(self):
        _, policy = self.policy()
        records, solver = [], ScriptedSolver([(300, 3.4, stop_text(300, "cl")), (0, 3.4, "", 7)])
        with in_temporary_directory():
            self.assertEqual(solve(make_boundary(solver, policy, records), PROBE), 7)
        self.assertEqual((records[0]["rejection_reason"], records[0]["invocations"],
                          records[0]["budget"]["cumulative_iterations"]), ("native_failure", 2, 300))
        self.assertFalse(records[0]["solver_convergence"]["converged"])

    def test_single_invocation_warm_cl_and_residual_terminals_at_the_budget_edge(self):
        _, policy = self.policy()
        for kind in ("cl", "residual"):
            records, solver = [], ScriptedSolver([(3999, 3.4, stop_text(3999, kind))])
            self.assertEqual(solve(make_boundary(solver, policy, records), SEED), 0)
            self.assertEqual((records[0]["criterion"], records[0]["budget"]["remaining"]), (kind, 1))
            records, solver = [], ScriptedSolver([(4000, 3.4, stop_text(4000, kind))])
            self.assertEqual(solve(make_boundary(solver, policy, records), SEED), 1)
            self.assertEqual(records[0]["rejection_reason"], "iteration_cap")

    # -- co-requirements ----------------------------------------------------------------
    def co_policy(self, **extra):
        env = {"PRIMAL_CL_CONTINUITY_MAX": "1e-6", "PRIMAL_CL_FIELD_RESIDUAL_MAX": "1e-5"}
        env.update(extra)
        return self.policy(env)[1]

    def test_native_stop_failing_a_co_requirement_is_rejected_like_the_cap(self):
        policy = self.co_policy()
        for text, key in ((stop_text(101, "cl", continuity=7.1e-5), "continuity"),
                          (stop_text(101, "cl", field=7.5e-4), "field_residual")):
            records, solver = [], ScriptedSolver([(101, 3.3947, text)])
            self.assertEqual(solve(make_boundary(solver, policy, records), SEED), 1)
            record = records[0]
            self.assertEqual((record["accepted"], record["basis"], record["rejection_reason"], record["criterion"]),
                             (False, "not_converged", "co_requirement_failed", "cl"))
            self.assertEqual(record["co_requirements"][key]["status"], "failed")
            self.assertTrue(record["co_requirements"][key]["enforced"])

    def test_native_stop_meeting_the_co_requirements_is_accepted_and_reported(self):
        records, solver = [], ScriptedSolver([(101, 3.3947, stop_text(101, "cl", continuity=1e-8, field=1e-7))])
        self.assertEqual(solve(make_boundary(solver, self.co_policy(), records), SEED), 0)
        co = records[0]["co_requirements"]
        self.assertEqual((co["continuity"]["status"], co["field_residual"]["status"], co["satisfied"]),
                         ("passed", "passed", True))

    def test_unverifiable_required_floor_is_rejected(self):
        text = stop_text(101, "cl").replace("Time step continuity errors", "Ignored")
        records, solver = [], ScriptedSolver([(101, 3.3947, text)])
        self.assertEqual(solve(make_boundary(solver, self.co_policy(), records), SEED), 1)
        self.assertEqual(records[0]["co_requirements"]["continuity"]["status"], "not_checked")

    def test_residual_stops_are_not_held_to_the_floors_but_are_reported(self):
        records, solver = [], ScriptedSolver([(1245, 3.3947, stop_text(1245, continuity=3e-5))])
        self.assertEqual(solve(make_boundary(solver, self.co_policy(), records), SEED), 0)
        co = records[0]["co_requirements"]["continuity"]
        self.assertEqual((co["status"], co["enforced"]), ("failed", False))

    def test_evaluate_co_requirements_defaults_to_not_required(self):
        report = evaluate_co_requirements(self.policy()[1], {"continuity_error": 1.0}, True)
        self.assertTrue(report["satisfied"])
        self.assertEqual(report["continuity"]["status"], "not_required")

    # -- MPI consistency -------------------------------------------------------------------
    def test_non_root_ranks_adopt_the_root_ranks_parse(self):
        _, policy = self.policy()
        comm = FakeComm(1, 2, lambda: parse_stop_statistics(stop_text(1245), 4000, 1245))
        solver = ScriptedSolver([(1245, 3.3947, "")])
        boundary = make_boundary(solver, policy, comm=comm,
                                 seed_state=warm_state() | {"coords_digest": coords_digest(ranks=2)})
        self.assertEqual(solve(boundary, SEED), 0)
        self.assertEqual(comm.seen, [None])

    def run_ranks(self, size, scripts, local_coords, policy, seed_coords):
        """Run each rank in a thread with real allgather/bcast semantics."""
        world = ThreadWorld(size)
        records = [[] for _ in range(size)]
        results = [[] for _ in range(size)]
        seed = warm_state() | {"coords_digest": combine_rank_digests([array_digest(c) for c in seed_coords])}
        errors = []

        def rank_main(rank):
            try:
                solver = ScriptedSolver(scripts[rank])
                if rank != 0:
                    solver.last_text = ""
                boundary = PrimalStoppingBoundary(
                    solver, policy, records[rank].append, comm=world.comm(rank), seed_state=seed,
                    owner_resolver=lambda: "high_lift",
                    capture=(lambda: SolverCapture(solver)) if rank == 0 else None)
                for coords in local_coords[rank]:
                    results[rank].append(solve(boundary, SEED, coords=coords))
                results[rank].append(("calls", solver.calls))
            except Exception as error:   # surfaced in the main thread
                errors.append(error)
                world.barrier.abort()

        with in_temporary_directory():
            threads = [threading.Thread(target=rank_main, args=(rank,)) for rank in range(size)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(30)
        self.assertEqual(errors, [])
        return records, results, world

    def test_a_deformation_on_one_rank_is_a_transition_on_every_rank(self):
        _, policy = self.policy()
        texts = [(101, 3.39, stop_text(101, "cl")), (130, 3.39, stop_text(130, "cl")),
                 (800, 3.39, stop_text(800, "residual"))]
        scripts = [list(texts), [(i, cl, "") for i, cl, _ in texts]]
        local = [[COORDS, COORDS], [COORDS, DEFORMED]]       # only rank 1's partition moves
        records, results, world = self.run_ranks(2, scripts, local, policy, [COORDS, COORDS])
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0], [0, 0, ("calls", 3)])
        self.assertEqual([r["angle_change"]["rule_applied"] for r in records[0]],
                         ["cl_allowed", "residual_required"])
        self.assertEqual(records[0][1]["transition"]["reasons"], ["mesh_coordinates_changed"])
        self.assertEqual(world.calls[0], world.calls[1])     # identical collective sequence

    def test_a_rank_whose_fields_were_replaced_makes_every_rank_conservative(self):
        _, policy = self.policy()
        texts = [(101, 3.39, stop_text(101, "cl")), (800, 3.39, stop_text(800, "residual"))]
        world = ThreadWorld(2)
        seed = warm_state() | {"coords_digest": combine_rank_digests([array_digest(COORDS)] * 2)}
        records, decisions = [[], []], [None, None]

        def rank_main(rank):
            solver = ScriptedSolver(list(texts) if rank == 0 else [(i, cl, "") for i, cl, _ in texts])
            boundary = PrimalStoppingBoundary(solver, policy, records[rank].append, comm=world.comm(rank),
                                              seed_state=seed, owner_resolver=lambda: "high_lift",
                                              capture=(lambda: SolverCapture(solver)) if rank == 0 else None)
            if rank == 1:
                boundary.updateOFFields([7.0, 7.0])
            decisions[rank] = (solve(boundary, SEED), solver.calls)

        with in_temporary_directory():
            threads = [threading.Thread(target=rank_main, args=(r,)) for r in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(30)
        self.assertEqual(decisions, [(0, 2), (0, 2)])
        self.assertIn("fields_replaced", records[0][0]["transition"]["reasons"])

    # -- report compatibility --------------------------------------------------------------
    def boundary_log(self, policy, sequence, seed_state=None):
        """Log of the real boundary over a printing solver, as runScript emits it."""
        output, records = io.StringIO(), []

        def reporter(record):
            records.append(record)
            print(GUARD_PREFIX + json.dumps(record, allow_nan=False), flush=True)

        class PrintingSolver(ScriptedSolver):
            def solvePrimal(self):
                status = super().solvePrimal()
                print(self.last_text, end="")
                print("CL: %.11f final: %.11f" % (self.cl, self.cl))
                return status

        solver = PrintingSolver([step for _, _, steps in sequence for step in steps])
        boundary = PrimalStoppingBoundary(solver, policy, reporter, seed_state=seed_state or warm_state(),
                                          owner_resolver=lambda: solver.owner,
                                          capture=lambda: SolverCapture(solver))
        with in_temporary_directory(), contextlib.redirect_stdout(output):
            print(POLICY_PREFIX + json.dumps(policy))
            for angle, owner, _ in sequence:
                solver.owner = owner
                boundary.setSolverInput("aero_vol_coords", "volCoord", len(COORDS), COORDS, [0] * len(COORDS))
                boundary.setSolverInput("patchV", "patchVelocity", 2, [50.0, angle], [0, 0])
                boundary.solvePrimal()
        return output.getvalue(), records

    def test_continued_and_over_budget_solves_segment_into_scenarios(self):
        from analyze_cl_convergence import analyze_cl_convergence
        _, policy = self.policy({"PRIMAL_MODE": "strict"}, "run_model")
        text, records = self.boundary_log(policy, [
            (SEED, "high_lift", [(101, 3.39472, stop_text(101, "cl"))]),
            (PROBE, "stall_probe", [(3800, 3.33, stop_text(3800, "cl")), (500, 3.36566, stop_text(500))])])
        self.assertEqual(text.count(CONTINUE_PREFIX), 1)
        report = analyze_cl_convergence(text, window=3, required_scenarios=2)
        self.assertEqual(len(report["scenarios"]), 2)
        self.assertEqual(report["terminating_criteria"], ["cl", "residual"])
        probe = report["scenarios"][1]
        self.assertFalse(probe["runtime_stop_accepted"])
        self.assertEqual(probe["runtime_stop"]["basis"], "over_budget")
        self.assertEqual(probe["criterion_violations"], [])
        self.assertEqual(probe["residual_status"], "passed")
        self.assertEqual(report["scenarios"][0]["angle_change"]["rule_applied"], "cl_allowed")
        # The CL-only label stays independent: it is computed from the CL history,
        # whatever the residual/budget acceptance of the runtime record.
        self.assertIn(report["converged"], (True, False))
        self.assertEqual(report["checks"]["CL"]["required"], True)
        self.assertEqual(report["checks"]["residual"]["required"], False)

    def test_cl_stop_recorded_on_a_transition_is_still_a_report_violation(self):
        from analyze_cl_convergence import analyze_cl_convergence
        _, policy = self.policy({"PRIMAL_MODE": "strict"}, "run_model")
        forged = {"schema_version": 3, "accepted": True, "criterion": "cl", "basis": "cl_only",
                  "angle_change": {"rule_applied": "residual_required"},
                  "transition": {"residual_required": True, "reasons": ["mesh_coordinates_changed"]},
                  "co_requirements": {"satisfied": True}}
        text = (POLICY_PREFIX + json.dumps(policy) + "\n" + stop_text(150, "cl") + "CL: 3.39 final: 3.39\n"
                + GUARD_PREFIX + json.dumps(forged) + "\n")
        report = analyze_cl_convergence(text, window=3, required_scenarios=1)
        self.assertEqual(report["scenarios"][0]["criterion_violations"], ["cl_stop_on_angle_change_solve"])

    def test_schema_3_records_keep_every_schema_2_key(self):
        _, policy = self.policy()
        records, solver = [], ScriptedSolver([(1245, 3.39, stop_text(1245))])
        solve(make_boundary(solver, policy, records), SEED)
        historical = json.loads((FIXTURES / "schema2_stop_record.json").read_text())["record"]
        self.assertEqual(historical["schema_version"], 2)
        self.assertLessEqual(set(historical), set(records[0]))
        self.assertLessEqual(set(historical["angle_change"]), set(records[0]["angle_change"]))
        self.assertEqual(records[0]["schema_version"], 3)

    # -- reference trajectories -----------------------------------------------------------------
    def test_october_7_probe_trajectory_is_rejected(self):
        """The pilot's false convergence: CL stop at 289 (CL 3.33973 vs 3.36566)."""
        _, pilot = self.policy({"PRIMAL_CL_SLOPE_TOL": "1e-6"})
        october_7 = stop_text(289, "cl", std=9.31510427546e-05, slope=7.41729762782e-07,
                              slope_tol="1e-06", continuity=7.10208377247e-05, field=7.5259582278e-04)
        # Under the production rule the stop is not accepted; the solve continues
        # and an endless sequence of such CL stops ends in a rejection.
        records = []
        solver = ScriptedSolver([(289 + i, 3.33972858387, october_7.replace("289", str(289 + i)))
                                 for i in range(60)])
        with in_temporary_directory():
            self.assertEqual(solve(make_boundary(solver, pilot, records), PROBE), 1)
        self.assertFalse(records[0]["accepted"])
        self.assertEqual(records[0]["rejection_reason"], "transition_requires_residual")
        # The same trajectory also fails the optional floors on a same-angle solve.
        floors = self.policy({"PRIMAL_CL_SLOPE_TOL": "1e-6", "PRIMAL_CL_CONTINUITY_MAX": "1e-6",
                              "PRIMAL_CL_FIELD_RESIDUAL_MAX": "1e-5"})[1]
        records, solver = [], ScriptedSolver([(289, 3.33972858387, october_7)])
        self.assertEqual(solve(make_boundary(solver, floors, records, seed=PROBE), PROBE), 1)
        self.assertEqual(records[0]["rejection_reason"], "co_requirement_failed")
        # And it is never accepted under the production tolerances (mismatch).
        records, solver = [], ScriptedSolver([(289, 3.33972858387, october_7)])
        self.assertEqual(solve(make_boundary(solver, self.policy()[1], records, seed=PROBE), PROBE), 1)

    def test_october_5_primary_is_accepted_with_residual_stops(self):
        """Residual-converged control: 1245 / 2786 / 3767 iterations."""
        _, policy = self.policy()
        records = []
        solver = ScriptedSolver([(1245, 3.39469314901, stop_text(1245)),
                                 (2786, 3.36565790257, stop_text(2786)),
                                 (3767, 3.39466342, stop_text(3767))])
        boundary = make_boundary(solver, policy, records)
        self.assertEqual([solve(boundary, angle) for angle in (SEED, PROBE, SEED)], [0, 0, 0])
        self.assertEqual([r["criterion"] for r in records], ["residual"] * 3)
        self.assertEqual([r["basis"] for r in records], ["residual"] * 3)
        self.assertEqual([r["invocations"] for r in records], [1, 1, 1])
        self.assertEqual(scenario_convergence_basis([r["basis"] for r in records]), "residual")

    def test_convergence_basis_reflects_the_actual_criteria(self):
        self.assertEqual(scenario_convergence_basis(["residual", "residual"]), "residual")
        self.assertEqual(scenario_convergence_basis(["cl_only", "cl_only"]), "cl_only")
        self.assertEqual(scenario_convergence_basis(["residual", "cl_only"]), "mixed_residual_cl")
        self.assertIsNone(scenario_convergence_basis(["residual", None]))
        self.assertIsNone(scenario_convergence_basis(["residual", "over_budget"]))
        self.assertIsNone(scenario_convergence_basis([]))

    def test_saved_pilot_and_control_logs_are_classified_when_available(self):
        base = ROOT / "logs/analysis"
        tail = ("stages/current_joint_run_20260901T091641Z/02_joint/remesh_validation/"
                "candidates/shape_baseline/strict_block_1.log")
        control = base / "residual_history_control_20261007/evidence" / tail
        pilot = base / "snappy_clstop_pilot_20261007/evidence" / tail
        if not (control.is_file() and pilot.is_file()):
            self.skipTest("saved evidence is not part of a fresh clone (logs/ is ignored)")
        split = lambda path: path.read_text(errors="replace").split("Starting time loop")[1:]
        controls = [parse_stop_statistics(x, 4000, None) for x in split(control)]
        self.assertEqual([(c["criterion"], c["iteration"]) for c in controls],
                         [("residual", 1245), ("residual", 2786)])
        pilots = [parse_stop_statistics(x, 4000, None) for x in split(pilot)]
        self.assertEqual([(c["criterion"], c["iteration"]) for c in pilots], [("cl", 101), ("cl", 289)])
        self.assertGreater(pilots[1]["continuity_error"], 1e-5)
        self.assertGreater(pilots[1]["field_residual_max"], 1e-4)
        # The real October 7 probe stop is a continuation (not an acceptance) under the rule.
        _, policy = self.policy({"PRIMAL_CL_SLOPE_TOL": "1e-6"})
        solver = ScriptedSolver([(289, 3.33972858387, split(pilot)[1])])
        records = []
        with in_temporary_directory():
            self.assertEqual(solve(make_boundary(solver, policy, records), PROBE), 1)
        self.assertEqual(records[0]["invocation_log"][0]["criterion"], "cl")
        self.assertFalse(records[0]["accepted"])

    # -- native API ----------------------------------------------------------------------------------
    def test_boundary_only_uses_natively_available_calls(self):
        check = ROOT / "logs/cl_stopping_source/compiled_api_check.json"
        if not check.is_file():
            self.skipTest("compiled API evidence is not part of a fresh clone (logs/ is ignored)")
        api = json.loads(check.read_text())
        for section in ("primal", "reverse_ad"):
            for name in NATIVE_CALLS:
                self.assertTrue(api[section].get(name), f"{name} missing from {section}")
        # setSolverInput is observed and forwarded unchanged; pyDAFoam itself calls it.
        self.assertEqual(OBSERVED_CALLS, ("setSolverInput",))
        source = ROOT / "logs/cl_stopping_source/pyDAFoam.py"
        if source.is_file():
            text = source.read_text()
            self.assertIn("self.solver.setSolverInput(", text)
            for name in STATE_OBSERVED_CALLS:
                self.assertIn(f"self.solver.{name}(", text)

    def test_state_calls_are_forwarded_unchanged(self):
        _, policy = self.policy()
        solver = ScriptedSolver()
        boundary = make_boundary(solver, policy)
        boundary.setSolverInput("shape", "designVariable", 3, [1.0, 2.0, 3.0], [0, 0, 0])
        boundary.setSolverInput("patchV", "patchVelocity", 2, [50.0, SEED], [0.0, 0.0])
        self.assertEqual(solver.inputs[0][0], "shape")
        self.assertEqual(solver.inputs[1], ("patchV", "patchVelocity", 2, [50.0, SEED]))
        fields = [0.0] * 3
        boundary.getOFFields(fields)
        self.assertEqual(fields, solver.fields)
        boundary.updateOFFields([4.0, 5.0, 6.0])
        self.assertEqual(solver.fields, [4.0, 5.0, 6.0])

    # -- stdout capture ---------------------------------------------------------------------------------
    @unittest.skipUnless(shutil.which("tee"), "tee is required")
    def test_stdout_capture_passes_native_output_through_and_returns_the_text(self):
        code = (
            "import os, sys\n"
            "sys.path.insert(0, %r)\n"
            "from primal_stopping import StdoutTee\n"
            "print('before', flush=True)\n"
            "with StdoutTee() as capture:\n"
            "    os.write(1, b'Time = 7\\nMinimal residual 1e-08 satisfied the prescribed tolerance 1e-07\\n')\n"
            "print('after', flush=True)\n"
            "sys.stderr.write(repr(capture.text))\n" % str(ROOT / "post"))
        done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.split("\n")[:5],
                         ["before", "Time = 7", "Minimal residual 1e-08 satisfied the prescribed tolerance 1e-07",
                          "after", ""])
        self.assertIn("Minimal residual", done.stderr)

    def test_native_cl_marker_requires_explicit_policy_and_runtime_guard(self):
        _, policy = self.policy()
        text = native_scenario()
        self.assertIsNotNone(native_cl_stop(text, policy))
        self.assertIsNone(native_cl_stop(text, None))
        self.assertIsNone(native_cl_stop(native_scenario(accepted=False), policy))
        self.assertIsNone(native_cl_stop(text.split(GUARD_PREFIX)[0], policy))

    def test_native_marker_nonfinite_statistics_wrong_tolerance_or_limit_are_rejected(self):
        _, policy = self.policy()
        for text in (native_scenario().replace("std 1e-5", "std nan"),
                     native_scenario().replace("std 1e-5", "std 1e-3"),
                     native_scenario().replace("tolerance 1e-4", "tolerance 1e-3"),
                     native_scenario(iteration=4000), native_scenario(iteration=100)):
            self.assertIsNone(native_cl_stop(text, policy))

    def test_inline_policy_can_be_recovered(self):
        _, policy = self.policy()
        self.assertEqual(policy_from_log(POLICY_PREFIX + json.dumps(policy) + "\n" + native_scenario()), policy)


class ResidualToleranceSettingTest(unittest.TestCase):
    def test_policy_tolerance_follows_primal_min_res_tol(self):
        _, policy = stopping_settings("derivative_point", {"PRIMAL_STOP_POLICY": "residual",
                                                           "PRIMAL_MIN_RES_TOL": "1.0e-8"}, 16000)
        self.assertEqual(policy["residual_tolerance"], 1e-8)

    def test_default_tolerance_unchanged(self):
        _, policy = stopping_settings("run_model", {}, 4000)
        self.assertEqual(policy["residual_tolerance"], 1e-7)


if __name__ == "__main__":
    unittest.main()
