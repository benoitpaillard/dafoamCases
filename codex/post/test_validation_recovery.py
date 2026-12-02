#!/usr/bin/env python3
"""Regression tests for robust remesh recovery decisions."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from validation_recovery import (
    baseline_cache_decision,
    cached_mesh_provenance,
    record_mesh_provenance,
    fairness_limit_state,
    needs_alternate_recovery,
    premesh_rejection_report,
    rank_failed_targets,
    validated_base_lift,
)


class ValidationRecoveryTests(unittest.TestCase):
    @staticmethod
    def _write_cache_fixture(root, validated_cl=3.123689, baseline_cl=3.117075):
        source = root / "source"
        base = root / "base"
        active_mesh = root / "active_mesh"
        for relative in (
            "cad/main.dat",
            "cad/flap.dat",
            "cad/geometry.json",
            "FFD/twoElementFFD.xyz",
        ):
            (source / relative).parent.mkdir(parents=True, exist_ok=True)
            (base / relative).parent.mkdir(parents=True, exist_ok=True)
            (source / relative).write_text(relative, encoding="utf-8")
            (base / relative).write_text(relative, encoding="utf-8")
        (source / "case_state/polyMesh").mkdir(parents=True)
        (source / "case_state/polyMesh/points").write_text("body mesh")
        (source / "case_state/0").mkdir()
        (source / "case_state/0/U").write_text("validated fields")
        (source / "mesh_artifacts").mkdir()
        (source / "mesh_artifacts/mesh_summary.json").write_text(json.dumps({
            "valid": True,
            "body_fitted_topology": {
                "generator": "two_continuous_body_fitted_ogrids_v1",
                "structured_zones": 2,
                "conformal_outer_core_interface": True,
                "outer_core": "unstructured_quadrilateral",
            },
            "gmsh_elements": {"volume_cells": 41690, "hexahedron": 41690},
        }))
        (source / "mesh.log").write_text("Exec   : gmshToFoam /work/mesh.msh\n")
        (source / "profile_regularity.json").write_text("{}")
        (source / "validation.json").write_text(
            json.dumps(
                {
                    "restartable": True,
                    "adjoint_succeeded": True,
                    "validated_cl": validated_cl,
                }
            )
        )
        active_mesh.mkdir()
        (active_mesh / "points").write_text("snappy mesh")
        baseline = root / "baseline.json"
        baseline.write_text(json.dumps({"CL": baseline_cl}))
        return source, base, active_mesh, baseline

    def test_hybrid_body_cache_accepts_cross_mesh_lift_bias(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = self._write_cache_fixture(Path(temporary))
            decision = baseline_cache_decision(
                *paths, 0.002, "body_fitted_full_quad"
            )
            self.assertTrue(decision["eligible"])
            self.assertTrue(decision["authoritative_body_cache"])
            self.assertFalse(decision["cl_within_tolerance"])
            self.assertAlmostEqual(decision["cross_mesh_cl_delta"], 0.006614)

    def test_snappy_cache_still_requires_compatible_mesh_and_lift(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = self._write_cache_fixture(Path(temporary))
            decision = baseline_cache_decision(*paths, 0.002, "snappy")
            self.assertFalse(decision["eligible"])

    def test_hybrid_cache_rejects_different_geometry(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = self._write_cache_fixture(Path(temporary))
            (paths[1] / "cad/main.dat").write_text("different")
            decision = baseline_cache_decision(
                *paths, 0.002, "body_fitted_full_quad"
            )
            self.assertFalse(decision["eligible"])
            self.assertFalse(decision["geometry_and_ffd_identical"])

    def test_snappy_cache_cannot_be_promoted_as_body_even_with_matching_cl_mesh(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = self._write_cache_fixture(Path(temporary), baseline_cl=3.123689)
            source, _, active, _ = paths
            (source / "mesh_artifacts/mesh_summary.json").unlink()
            (source / "mesh.log").write_text("Exec   : snappyHexMesh -overwrite\n")
            (active / "points").write_text("body mesh")
            rejected = baseline_cache_decision(*paths, 0.002, "body_fitted_full_quad")
            self.assertFalse(rejected["eligible"])
            self.assertEqual(rejected["cached_mesh_backend"], "snappy")
            self.assertTrue(baseline_cache_decision(*paths, 0.002, "snappy")["eligible"])

    def test_snappy_cache_is_not_reused_across_refinement_offsets(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = self._write_cache_fixture(Path(temporary), baseline_cl=3.123689)
            source, _, active, _ = paths
            (source / "mesh_artifacts/mesh_summary.json").unlink()
            (source / "mesh.log").write_text("Exec   : snappyHexMesh -overwrite\n")
            (active / "points").write_text("body mesh")
            self.assertTrue(baseline_cache_decision(*paths, 0.002, "snappy", 0)["eligible"])
            refined = baseline_cache_decision(*paths, 0.002, "snappy", 1)
            self.assertFalse(refined["eligible"])
            self.assertEqual(refined["cached_mesh_refinement_level_offset"], 0)
            self.assertIn("refinement offset", refined["reason"])
            (source / "mesh_refinement.json").write_text(json.dumps({"mesh_refinement_level_offset": 1}))
            self.assertTrue(baseline_cache_decision(*paths, 0.002, "snappy", 1)["eligible"])
            self.assertEqual(record_mesh_provenance(source, "snappy")["mesh_refinement_level_offset"], 1)

    def test_empty_summary_does_not_prove_body_backend(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = self._write_cache_fixture(Path(temporary))
            (paths[0] / "mesh_artifacts/mesh_summary.json").write_text("{}")
            self.assertFalse(baseline_cache_decision(*paths, 0.002, "body_fitted_full_quad")["eligible"])

    def test_conflicting_summary_and_mesher_log_fail_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = self._write_cache_fixture(Path(temporary))
            (paths[0] / "mesh.log").write_text("Exec   : snappyHexMesh -overwrite\n")
            self.assertIsNone(cached_mesh_provenance(paths[0])["mesh_backend"])

    def test_provenance_record_binds_to_archived_mesh(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = self._write_cache_fixture(Path(temporary))
            record_mesh_provenance(paths[0], "body_fitted_full_quad")
            self.assertTrue(baseline_cache_decision(*paths, 0.002, "body_fitted_full_quad")["eligible"])
            (paths[0] / "case_state/polyMesh/points").write_text("replaced mesh")
            self.assertFalse(baseline_cache_decision(*paths, 0.002, "body_fitted_full_quad")["eligible"])

    def test_preserved_checkpoints_have_distinct_proven_backends(self):
        root = Path(__file__).resolve().parents[1] / "handoff/restart"
        self.assertEqual(cached_mesh_provenance(root / "latest_snappy/candidate")["mesh_backend"], "snappy")
        self.assertEqual(cached_mesh_provenance(root / "body_fitted_20260830/candidate")["mesh_backend"], "body_fitted_full_quad")

    def test_strict_restartable_lift_overrides_low_cold_transient(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "validation.json"
            path.write_text(
                json.dumps({"restartable": True, "validated_cl": 3.543125}),
                encoding="utf-8",
            )
            base = validated_base_lift(path, 2.829861)
            self.assertAlmostEqual(base, 3.543125)
            self.assertTrue(needs_alternate_recovery(3.543125, base, 0.002))

    def test_failed_direction_ranking_is_distinct(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for iteration, lift in ((2, 3.60), (7, 3.85), (8, 3.86), (11, 4.04)):
                candidate = root / f"iteration_{iteration}"
                candidate.mkdir()
                (candidate / "cold_validation.json").write_text(
                    json.dumps({"optimizer_cl": lift, "restartable": False}),
                    encoding="utf-8",
                )
            self.assertEqual(rank_failed_targets(root, 3.543, 2), [11, 2, 7])

    def test_premesh_fairness_rejection_is_ranked_for_backtracking(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            candidate = root / "iteration_4"
            candidate.mkdir()
            regularity = {
                "elements": {
                    "main": {
                        "max_turn_deg": 2.0,
                        "limit_deg": 5.0,
                        "fairness": {
                            "surfaces": {
                                "pressure": {
                                    "curvature_variation_ratio": 3.72,
                                    "satisfied": False,
                                }
                            }
                        },
                    }
                }
            }
            report = premesh_rejection_report(regularity, 4, 3.91)
            (candidate / "validation.json").write_text(json.dumps(report))
            self.assertEqual(report["rejection_reason"], "curvature_fairness")
            self.assertEqual(rank_failed_targets(root, 3.78, 2), [4])

    def test_screening_pass_does_not_trigger_backtracking(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            candidate = root / "iteration_3"
            candidate.mkdir()
            (candidate / "validation.json").write_text(
                json.dumps(
                    {
                        "optimizer_cl": 4.1,
                        "restartable": False,
                        "screening_passed": True,
                        "screening_cl": 4.05,
                    }
                )
            )
            self.assertEqual(rank_failed_targets(root, 4.0, 2), [])

    def test_repeated_boundary_rejection_is_identified(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            candidates = root / "candidates"
            candidate = candidates / "iteration_3"
            selected = candidates / "shape_baseline"
            candidate.mkdir(parents=True)
            selected.mkdir()
            selected_regularity = {
                "elements": {
                    "main": {
                        "fairness": {
                            "surfaces": {
                                "pressure": {"curvature_variation_ratio": 3.42}
                            }
                        }
                    }
                }
            }
            selected_path = selected / "profile_regularity.json"
            selected_path.write_text(json.dumps(selected_regularity))
            rejection = premesh_rejection_report(
                {
                    "elements": {
                        "main": {
                            "max_turn_deg": 2.0,
                            "limit_deg": 5.0,
                            "fairness": {
                                "surfaces": {
                                    "pressure": {
                                        "curvature_variation_ratio": 3.55,
                                        "satisfied": False,
                                    }
                                }
                            },
                        }
                    }
                },
                3,
                3.9,
            )
            (candidate / "validation.json").write_text(json.dumps(rejection))
            state = fairness_limit_state(candidates, selected_path, 3.5, 0.95)
            self.assertTrue(state["fairness_limited"])
            self.assertEqual(state["fairness_rejection_count"], 1)


if __name__ == "__main__":
    unittest.main()
