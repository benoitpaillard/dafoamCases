#!/usr/bin/env python3
"""Regression checks for the December stall evidence diagnostics (no CFD)."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'studies/cfd_validity' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


audit = load('audit_stall_fields')
reclass = load('reclassify_stall_derivatives')
summary = load('summarize_stall_fields')
sys.path.insert(0, str(ROOT / 'studies/cfd_validity'))
capture = load('capture_stall_support')


class CaptureQualificationTests(unittest.TestCase):
    def test_missing_residual_stop_is_not_qualification(self):
        import json
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            (case/'logs').mkdir()
            (case/'logs/primary_state.json').write_text(json.dumps({
                'field_scenario': 'high_lift', 'stall_probe_enabled': False,
                'aoa_deg': 10, 'primal_stopping': {'name': 'residual'}}))
            log = case/'logs/run_primary.log'
            log.write_text('Reached iteration cap 24000\n')
            with self.assertRaises(ValueError):
                capture.qualify(case)
            log.write_text('Minimal residual 9.99e-11 satisfied the prescribed tolerance 1e-10\n')
            self.assertEqual(capture.qualify(case)['adjoint'], 'not_run')
            with self.assertRaisesRegex(ValueError, 'incidence'):
                capture.qualify(case, expected_aoa=10.5)
            log.write_text('Minimal residual 9.99e-8 satisfied the prescribed tolerance 1e-7\n')
            with self.assertRaises(ValueError):
                capture.qualify(case)


class ScalarEquivalenceTests(unittest.TestCase):
    def test_exact_recorded_density_and_unit_mismatch(self):
        rho = 1.2252256827617731
        result = self.result()
        ref = result['metadata']['logs/primary_state.json']
        ref['flow_model'] = {'model': 'incompressible', 'rho0': rho}
        ref['separation_tau_ref_solver'] = 1/rho
        self.assertEqual(audit.density_scale(result['metadata'])[0], rho)
        result['states'][0]['tau_ref_solver'] = 1/1.22523
        with self.assertRaisesRegex(ValueError, 'stress reference'):
            summary.compare_scalar(result)
        result['states'][0]['tau_ref_solver'] = 1/rho
        self.assertTrue(summary.compare_scalar(result)['pass'])

    def test_density_fallback_is_explicit_and_invalid_primary_fails(self):
        rho, source = audit.density_scale({})
        self.assertEqual(rho, 1.22523)
        self.assertIn('adopted', source)
        with self.assertRaises(ValueError):
            audit.density_scale({'logs/primary_state.json': {
                'flow_model': {'model': 'incompressible', 'rho0': float('nan')}}})

    def result(self):
        return {'case': 'saved', 'aoa_deg': 10,
                'definition': {'measure_mode': 'separatedAreaFraction', 'tau_ref_pa': 1., 'beta': 10.},
                'metadata': {'logs/primary_state.json': {
                    'field_scenario': 'high_lift', 'aoa_deg': 10,
                    'separation_measure_mode': 'separatedAreaFraction',
                    'separation_tau_ref_pa': 1., 'separation_softplus_beta': 10.,
                    'main_separation': .006, 'flap_separation': .003}},
                'states': [{'status': 'extracted', 'time': '6000', 'patches': {
                    'main': {'S_current': .006 + 1e-11}, 'flap': {'S_current': .003 - 1e-11}}}]}

    def test_rounding_passes_but_scale_error_fails(self):
        result = self.result()
        self.assertTrue(summary.compare_scalar(result)['pass'])
        result['states'][0]['patches']['main']['S_current'] *= 1.22523
        self.assertFalse(summary.compare_scalar(result)['pass'])

    def test_wrong_sensor_or_ambiguous_time_is_rejected(self):
        result = self.result()
        result['metadata']['logs/primary_state.json']['separation_tau_ref_pa'] = 2
        with self.assertRaises(ValueError):
            summary.compare_scalar(result)
        result = self.result()
        result['states'].append(result['states'][0])
        with self.assertRaises(ValueError):
            summary.compare_scalar(result)

    def test_wrong_scenario_and_nan_are_rejected(self):
        result = self.result()
        result['metadata']['logs/primary_state.json']['field_scenario'] = 'stall_probe'
        with self.assertRaises(ValueError):
            summary.compare_scalar(result)
        result = self.result()
        result['states'][0]['patches']['flap']['S_current'] = float('nan')
        with self.assertRaises(ValueError):
            summary.compare_scalar(result)


class DerivativePolicyTests(unittest.TestCase):
    def test_patch_velocity_uses_full_physical_vector(self):
        report = {'base_design_variables': {'patchV': [50., 10.]}}
        leg = {'design_variables': {'patchV': [10.1]}, 'values': {'patchV': [50., 10.1]}}
        group, index, step = reclass.increment(report, leg)[0]
        self.assertEqual((group, index), ('patchV', 1))
        self.assertAlmostEqual(step, .1)

    def test_missing_half_step_is_rejected(self):
        with self.assertRaises(ValueError):
            reclass.half_ladder([{'h': .001}, {'h': .004}])

    def test_smooth_quadratic_can_verify_with_resolved_taylor(self):
        levels = [{'h': h, 'plus': 1+2*h+3*h*h, 'minus': 1-2*h+3*h*h}
                  for h in (.001, .002, .004)]
        result = reclass.classify_component(levels, 2., 1., 1e-10, 2., .05, .01, False)
        self.assertEqual(result['status'], 'verified')
        self.assertAlmostEqual(result['taylor']['order'], 2., places=6)

    def test_single_pair_never_verifies(self):
        result = reclass.classify_component([{'h': .01, 'plus': 1.0203, 'minus': .9803}],
                                            2., 1., 1e-10, 2., .05, .01, False)
        self.assertNotEqual(result['status'], 'verified')

    def test_truncation_prevents_false_verification(self):
        # C2 separation-flap/main10: excellent small-step agreement does not
        # remove the uncertainty of the larger step or supply its own h/2.
        levels = [{'h': .0015, 'plus': .0015*.0293712186, 'minus': -.0015*.0293712186},
                  {'h': .003, 'plus': .003*.0303821301, 'minus': -.003*.0303821301}]
        result = reclass.classify_component(levels, .0291954708, 0., 4.9e-9, 2., .05, .01, False)
        self.assertNotEqual(result['status'], 'verified')
        self.assertGreater(result['levels'][-1]['e_trunc'], .001)


class FieldTests(unittest.TestCase):
    def test_user_stop_is_not_a_stall_or_unfinished_flow_label(self):
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)/'case'
            case.mkdir()
            (case/'user_stop.json').write_text('{"status":"stopped_by_user"}')
            result = audit.audit_case(case, Path(directory)/'audit')
            self.assertEqual(result['status'], 'stopped_by_user')
            self.assertIn('not a stall label', result['physical_classification'])

    def header(self, fmt='ascii'):
        return ('FoamFile { format '+fmt+'; arch "LSB;label=32;scalar=64"; }\n'
                'dimensions [0 2 -2 0 0 0 0];\nboundaryField {\nmain {\n').encode()

    def test_ascii_and_binary_patch_vectors_agree(self):
        expected = np.array([[1., 2., 3.], [-1., -2., -3.]])
        ascii_field = self.header()+b'value nonuniform List<vector> 2\n(\n(1 2 3)\n(-1 -2 -3)\n);\n}\n}'
        binary_field = self.header('binary')+b'value nonuniform List<vector> 2\n('+expected.astype('<f8').tobytes()+b');\n}\n}'
        np.testing.assert_array_equal(audit.patch_vectors(ascii_field, 'main', 2), expected)
        np.testing.assert_array_equal(audit.patch_vectors(binary_field, 'main', 2), expected)

    def test_uniform_vectors_and_missing_patch(self):
        field = self.header()+b'value uniform (1 0 0);\n}\n}'
        self.assertEqual(audit.patch_vectors(field, 'main', 3).shape, (3, 3))
        with self.assertRaises(ValueError):
            audit.patch_vectors(field, 'flap', 3)

    def test_count_mismatch_fails(self):
        field = self.header()+b'value nonuniform List<vector> 1\n((1 0 0));\n}\n}'
        with self.assertRaises(ValueError):
            audit.patch_vectors(field, 'main', 2)

    def test_list_terminator_with_whitespace_does_not_consume_next_patch(self):
        field = self.header()+b'value nonuniform List<vector> 1\n((1 2 3)\n)\n;\n}\nflap { value uniform (0 0 0); } }'
        np.testing.assert_array_equal(audit.patch_vectors(field, 'main', 1), [[1., 2., 3.]])

    def test_native_stress_sign_and_area_weighting(self):
        geom = [(0, np.zeros(3), np.array([0., -1., 0.]), 1.),
                (1, np.zeros(3), np.array([0., -1., 0.]), 3.)]
        # Native=-body: first face attached, second reversed. Weighted fraction=3/4.
        stress = np.array([[-10., 0., 0.], [10., 0., 0.]])
        summary, columns = audit.sensor(stress, geom, 0., 1.)
        self.assertAlmostEqual(summary['S_current'], .75)
        self.assertAlmostEqual(summary['weighted_sign_disagreement'], 0.)
        self.assertGreater(columns['tau_parallel'][0], 0.)

    def test_incompressible_and_dynamic_units_agree(self):
        geom = [(0, np.zeros(3), np.array([0., -1., 0.]), 1.)]
        stress = np.array([[-.05, 0., 0.]])
        a, _ = audit.sensor(stress, geom, 10., 1.)
        b, _ = audit.sensor(stress/1.22523, geom, 10., 1./1.22523)
        self.assertAlmostEqual(a['S_current'], b['S_current'])

    def test_extreme_sigmoid_is_finite(self):
        np.testing.assert_array_equal(audit.sigmoid([-1e6, 1e6]), [0., 1.])


if __name__ == '__main__':
    unittest.main()
