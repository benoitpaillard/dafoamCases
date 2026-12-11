#!/usr/bin/env python3
"""Checks of the offline Cf-margin reference sensor and H integrals (no CFD)."""
import importlib.util
import math
from pathlib import Path
import tempfile
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'studies/cfd_validity' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sensor = load('cf_margin_sensor')
audit = load('audit_stall_fields')
hfac = load('h_factor_offline')


def ellipse(count=400, chord=1.0, thickness=0.12, angle_deg=0.0, shift=(0.0, 0.0)):
    """Closed thin ellipse; fluid-outward normals point into the body."""
    t = np.linspace(0, 2 * math.pi, count, endpoint=False)
    nodes = np.column_stack((0.5 * chord * np.cos(t), 0.5 * thickness * np.sin(t)))
    a = math.radians(angle_deg)
    rot = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    nodes = nodes @ rot.T + np.asarray(shift)
    nxt = np.roll(nodes, -1, axis=0)
    edge = nxt - nodes
    areas = np.linalg.norm(edge, axis=1)
    centers = np.column_stack((0.5 * (nodes + nxt), np.zeros(count)))
    outward_body = np.column_stack((edge[:, 1], -edge[:, 0])) / areas[:, None]
    normals = np.column_stack((-outward_body, np.zeros(count)))  # out of the fluid
    return centers, normals, areas


def attached_traction(normals, magnitude=1.0):
    """Unit shear along the geometric LE->TE tangent of the upper side."""
    span = np.array([0.0, 0.0, 1.0])
    return magnitude * np.cross(-normals, span)


class FrameTests(unittest.TestCase):
    def test_chord_coordinate_spans_zero_to_one(self):
        centers, _, areas = ellipse()
        s, frame = sensor.local_frame(centers, areas)
        self.assertLess(abs(s.min()), 0.08)
        self.assertLess(abs(s.max() - 1.0), 0.08)
        self.assertAlmostEqual(frame['axis'][0], 1.0, places=6)

    def test_window_follows_rigid_motion(self):
        base, _, areas = ellipse()
        moved, _, areas2 = ellipse(angle_deg=-27.0, shift=(1.3, -0.4))
        s0, _ = sensor.local_frame(base, areas)
        s1, frame = sensor.local_frame(moved, areas2)
        np.testing.assert_allclose(s1, s0, atol=1e-12)
        self.assertAlmostEqual(frame['theta_deg'], -27.0, places=8)

    def test_round_or_vertical_patch_is_refused(self):
        centers, _, areas = ellipse(thickness=0.9)
        with self.assertRaises(ValueError):
            sensor.local_frame(centers, areas)
        centers, _, areas = ellipse(angle_deg=88.0)
        with self.assertRaises(ValueError):
            sensor.local_frame(centers, areas)


class SensorTests(unittest.TestCase):
    def setUp(self):
        self.centers, self.normals, self.areas = ellipse()
        self.tau = attached_traction(self.normals, 2.0)

    def evaluate(self, **kwargs):
        return sensor.evaluate(self.tau, self.centers, self.normals, self.areas, 4.0, **kwargs)

    def test_legacy_matches_audited_implementation(self):
        geometry = [(i, c, n, a) for i, (c, n, a) in enumerate(zip(self.centers, self.normals, self.areas))]
        reference, _ = audit.sensor(-self.tau, geometry, 4.0, 0.8)
        value, _, _, _ = self.evaluate(measure_mode='separatedAreaFraction', tau_ref=0.8, beta=10.0)
        tangent, _, _, _ = self.evaluate(measure_mode='separatedAreaFraction', tau_ref=0.8, beta=10.0,
                                         direction_mode='geometricTangent')
        self.assertAlmostEqual(value, reference['S_current'], places=14)
        self.assertAlmostEqual(tangent, reference['S_tangent_diagnostic'], places=14)

    def test_zero_threshold_limit_equals_separated_fraction(self):
        q, tau_ref, beta = 1250.0, 0.8, 10.0
        legacy, _, _, _ = self.evaluate(measure_mode='separatedAreaFraction', tau_ref=tau_ref, beta=beta)
        limit, _, _, _ = self.evaluate(measure_mode='cfMargin', cf_threshold=0.0,
                                       cf_width=tau_ref / (beta * q), cf_reference_pressure=q)
        self.assertAlmostEqual(limit, legacy, places=13)

    def test_sign_units_and_threshold(self):
        q = 1250.0  # attached Cf_t = 2/1250 = 1.6e-3 everywhere on the upper side
        low, _, col, _ = self.evaluate(measure_mode='cfMargin', direction_mode='geometricTangent',
                                       cf_threshold=1e-3, cf_width=1e-4, cf_reference_pressure=q)
        high, _, _, _ = self.evaluate(measure_mode='cfMargin', direction_mode='geometricTangent',
                                      cf_threshold=3e-3, cf_width=1e-4, cf_reference_pressure=q)
        np.testing.assert_allclose(col['cf'], 1.6e-3, rtol=1e-12)
        self.assertLess(low, 0.01)
        self.assertGreater(high, 0.99)
        # Native wallShearStress has the opposite sign: forgetting the
        # conversion must flag the whole attached surface.
        wrong, _, _, _ = sensor.evaluate(-self.tau, self.centers, self.normals, self.areas, 4.0,
                                         measure_mode='cfMargin', direction_mode='geometricTangent',
                                         cf_threshold=1e-3, cf_width=1e-4, cf_reference_pressure=q)
        self.assertGreater(wrong, 0.99)

    def test_tangent_runs_downstream_on_suction_side_only(self):
        _, _, col, _ = self.evaluate(measure_mode='cfMargin', direction_mode='geometricTangent',
                                     cf_threshold=0.0, cf_width=1e-4, cf_reference_pressure=1.0)
        upper = self.normals[:, 1] < -0.5
        lower = self.normals[:, 1] > 0.5
        flow_x = np.cross(-self.normals, [0.0, 0.0, 1.0])[:, 0]
        self.assertTrue((flow_x[upper] > 0).all() and (flow_x[lower] < 0).all())
        self.assertTrue((col['side_weight'][lower] < 1e-3).all())

    def test_large_arguments_are_stable(self):
        self.tau *= 1e9
        value, _, _, _ = self.evaluate(measure_mode='cfMargin', direction_mode='geometricTangent',
                                       cf_threshold=1e-3, cf_width=1e-9, cf_reference_pressure=1.0)
        self.assertTrue(math.isfinite(value) and 0.0 <= value <= 1.0)

    def test_invalid_parameters_are_refused(self):
        bad = [dict(cf_threshold=-1e-3, cf_width=1e-4, cf_reference_pressure=1.0),
               dict(cf_threshold=1e-3, cf_width=0.0, cf_reference_pressure=1.0),
               dict(cf_threshold=1e-3, cf_width=1e-4, cf_reference_pressure=0.0),
               dict(cf_threshold=math.nan, cf_width=1e-4, cf_reference_pressure=1.0),
               dict(cf_threshold=1e-3, cf_width=math.inf, cf_reference_pressure=1.0),
               dict(cf_threshold=1e-3, cf_width=1e-4)]
        for options in bad:
            with self.assertRaises(ValueError):
                self.evaluate(measure_mode='cfMargin', **options)
        with self.assertRaises(ValueError):
            self.evaluate(measure_mode='cfMargin', cf_threshold=1e-3, cf_width=1e-4,
                          cf_reference_pressure=1.0, chordwise_mask='smoothWindow', window_start=0.1)

    def test_non_extruded_wall_refuses_tangent(self):
        self.normals[:, 2] = 0.1
        with self.assertRaises(ValueError):
            self.evaluate(measure_mode='cfMargin', direction_mode='geometricTangent',
                          cf_threshold=1e-3, cf_width=1e-4, cf_reference_pressure=1.0)

    def test_vanishing_denominator_is_refused(self):
        with self.assertRaises(ValueError):
            self.evaluate(measure_mode='cfMargin', cf_threshold=1e-3, cf_width=1e-4,
                          cf_reference_pressure=1.0, chordwise_mask='smoothWindow',
                          window_start=50.0, window_width=0.01)

    def test_same_weight_in_numerator_and_denominator(self):
        # Uniform low friction: the sensor equals the logistic value for any mask.
        tau = attached_traction(self.normals, 1e-9)
        for options in (dict(), dict(chordwise_mask='smoothWindow', window_start=0.5, window_width=0.05)):
            value, _, _, _ = sensor.evaluate(tau, self.centers, self.normals, self.areas, 4.0,
                                             measure_mode='cfMargin', direction_mode='geometricTangent',
                                             cf_threshold=0.0, cf_width=1.0, cf_reference_pressure=1.0,
                                             **options)
            self.assertAlmostEqual(value, 0.5, places=8)


class ShapeFactorTests(unittest.TestCase):
    def profile(self, power, n=400, delta=0.02, edge=60.0):
        y = np.geomspace(1e-5, 0.3, n)
        u = edge * np.minimum(y / delta, 1.0) ** (1.0 / power)
        p = -0.5 * edge ** 2 * np.ones(n)  # total pressure zero outside the layer
        return {'n': y, 'u_t': u, 'v_n': np.zeros(n), 'p': p, 'lateral': np.zeros(n), 'crossing': None}

    def test_power_law_shape_factor(self):
        for power in (7.0, 3.0):
            result = hfac.analyse(self.profile(power), 1250.0)
            self.assertEqual(result['status'], 'resolved', result.get('reason'))
            self.assertAlmostEqual(result['H_classic'], (power + 2.0) / power, delta=0.03)
            self.assertAlmostEqual(result['H_varying'], result['H_classic'], delta=0.03)

    def test_missing_edge_and_coarse_layer_are_unresolved(self):
        coarse = self.profile(7.0, n=6)
        self.assertEqual(hfac.analyse(coarse, 1250.0)['status'], 'unresolved')
        prof = self.profile(7.0)
        prof['u_t'] = prof['u_t'] * np.linspace(0.5, 0.9, len(prof['n']))  # never reaches U_I
        prof['p'] = -0.5 * 60.0 ** 2 * np.ones(len(prof['n']))
        prof['u_t'][-1] = 60.0  # reference total pressure reached only at the last point
        self.assertEqual(hfac.analyse(prof, 1250.0)['status'], 'unresolved')

    def wake(self, centre, width):
        prof = self.profile(7.0)
        y = prof['n']
        prof['u_t'] = prof['u_t'] * (1.0 - 0.3 * np.exp(-((y - centre) / width) ** 2))
        return hfac.analyse(prof, 1250.0)

    def test_separate_wake_is_flagged_and_merged_wake_is_unresolved(self):
        separate = self.wake(0.08, 0.01)
        self.assertEqual(separate['status'], 'resolved', separate.get('reason'))
        self.assertTrue(separate['wake_above_edge'])
        merged = self.wake(0.03, 0.012)
        self.assertEqual(merged['status'], 'unresolved')
        self.assertIn('non-monotonic', merged['reason'])


class PilotAnalysisTests(unittest.TestCase):
    """Synthetic pilot results: the classification and the phase-2 rule run without CFD."""

    def build(self, directory, adjoint_error=0.0, noise=1e-7):
        import json
        plan = json.loads((ROOT / 'studies/cfd_validity/cf_pilot_plan.json').read_text())
        sizes = {'patchV': 2, 'flapRotation': 1, 'flapTranslation': 2, 'mainShape': 14, 'flapShape': 10}
        base = {'patchV': [50.0, 10.5], 'flapRotation': [0.0], 'flapTranslation': [0.0, 0.0],
                'mainShape': [0.0] * 14, 'flapShape': [0.0] * 10}
        slopes = {'mainShape': 2.0, 'patchV': 0.03, 'flapRotation': -0.01, 'flapTranslation': 5.0}
        names = ['mainCfMargin', 'flapCfMargin', 'mainSeparation', 'flapSeparation', 'CL', 'CD']
        counter = [0]

        def leg(label, increments):
            h = sum(sum(v) for v in increments.values())
            group = next((g for g, v in increments.items() if any(v)), None)
            slope = slopes.get(group, 0.0)
            counter[0] += 1
            jitter = noise * ((counter[0] * 7919) % 13 - 6) / 6.0
            value = 0.118 + slope * h + 40.0 * slope * h * h + jitter
            values = {g: [a + b for a, b in zip(base[g], increments[g])] for g in sizes}
            for n in names:
                values['high_lift.aero_post.' + n] = [value]
            return {'label': label, 'analysis_error': None, 'responses': {}, 'values': values, 'surface': None}

        for job in plan['jobs']:
            report = {'base_design_variables': base, 'legs': [leg(l['label'], l['increments']) for l in job['legs']]}
            if job['task'] == 'derivative_totals':
                report['totals_driver_scaling'] = False
                report['totals'] = {}
                for response in job['totals_of']:
                    report['totals'][response] = {
                        'mainShape': [[0.0] * 10 + [slopes['mainShape'] * (1 + adjoint_error)] + [0.0] * 3],
                        'patchV': [[slopes['patchV'] * (1 + adjoint_error)]],
                        'flapRotation': [[slopes['flapRotation'] * (1 + adjoint_error)]],
                        'flapTranslation': [[0.0, slopes['flapTranslation'] * (1 + adjoint_error)]]}
            out = Path(directory) / job['id']
            out.mkdir(parents=True)
            (out / 'derivative.json').write_text(json.dumps(report))
            (out / 'record.json').write_text(json.dumps({'job': job['id'], 'status': 'completed'}))
        return plan

    def test_consistent_adjoint_verifies_and_phase_two_proceeds(self):
        pilot = load('cf_pilot_analysis')
        with tempfile.TemporaryDirectory() as directory:
            plan = self.build(directory)
            result = pilot.analyse(plan, pilot.load_results(directory), ROOT / 'post')
            self.assertEqual(result['status'], 'analysed')
            self.assertEqual(result['missing_jobs'], [])
            rows = {(r['response'].split('.')[-1], r['direction']): r for r in result['rows']}
            for direction in ('main10', 'aoa', 'flaprot', 'flapty'):
                self.assertEqual(rows[('mainCfMargin', direction)]['status'], 'verified', direction)
                self.assertEqual(rows[('CL', direction)]['status'], 'no_adjoint_in_this_pilot')
            self.assertTrue(all(step['matches_plan'] for step in result['applied_steps']))
            self.assertTrue(result['activity']['mainCfMargin']['active'])
            flap = result['activity']['flapCfMargin']  # synthetic value is above the flap cap
            self.assertAlmostEqual(flap['scaled_slack'], (0.04 - flap['base_value']) / 0.04, places=12)
            self.assertTrue(pilot.continuation(result)['proceed'])
            decision = pilot.tool_decision(result)
            self.assertTrue(decision['go'], decision['reason'])
            self.assertEqual(decision['directions']['main:aoa']['verdict'], 'ok')

    def test_wrong_adjoint_stops_before_phase_two(self):
        pilot = load('cf_pilot_analysis')
        with tempfile.TemporaryDirectory() as directory:
            plan = self.build(directory, adjoint_error=0.5)
            reports = pilot.load_results(directory)
            result = pilot.analyse(plan, reports, ROOT / 'post', directions=['main10'])
            self.assertEqual({r['direction'] for r in result['rows']}, {'main10'})
            decision = pilot.continuation(result)
            self.assertFalse(decision['proceed'])
            self.assertFalse(pilot.tool_decision(result)['go'])
            mild = self.build(directory + '/mild', adjoint_error=0.1)
            mild_result = pilot.analyse(mild, pilot.load_results(directory + '/mild'), ROOT / 'post')
            self.assertTrue(pilot.tool_decision(mild_result)['go'])  # 10 % error: tool-grade go

    def test_missing_adjoint_task_does_not_proceed(self):
        pilot = load('cf_pilot_analysis')
        with tempfile.TemporaryDirectory() as directory:
            plan = self.build(directory)
            reports = pilot.load_results(directory)
            del reports['adjoint']
            result = pilot.analyse(plan, reports, ROOT / 'post')
            self.assertFalse(pilot.continuation(result)['proceed'])
            self.assertFalse(pilot.tool_decision(result)['go'])


class CapCalibrationTests(unittest.TestCase):
    def rows(self, cl, status=None):
        alphas = [10.0, 10.5, 10.75, 11.0, 11.25, 11.5, 12.0]
        sensor = [0.10, 0.118, 0.127, 0.136, 0.145, 0.154, 0.172]
        status = status or ['completed'] * len(alphas)
        return [{'job': f'aoa_{a:g}', 'status': st, 'aoa_deg': a, 'CL': c, 'mainCfMargin': s,
                 'flapCfMargin': 0.03, 'mainSeparation': 0.02}
                for a, c, s, st in zip(alphas, cl, sensor, status)]

    def test_cap_is_sensor_half_a_degree_before_the_peak(self):
        caps = load('cf_caps_from_polar')
        result = caps.caps(self.rows([3.146, 3.149, 3.150, 3.151, 3.150, 3.147, 3.13]), 0.5)
        self.assertEqual(result['alpha_clmax_deg'], 11.0)
        self.assertAlmostEqual(result['caps']['main'], 0.118, places=12)
        self.assertEqual(result['caps']['flap'], result['caps']['main'])
        self.assertEqual(result['flags'], [])

    def test_unbracketed_or_degenerate_polars(self):
        caps = load('cf_caps_from_polar')
        rising = caps.caps(self.rows([3.10, 3.11, 3.12, 3.13, 3.14, 3.15, 3.16]), 0.5)
        self.assertIn('caps', rising)
        self.assertTrue(rising['flags'])  # peak at the highest incidence: flagged, not hidden
        falling = caps.caps(self.rows([3.16, 3.15, 3.14, 3.13, 3.12, 3.11, 3.10]), 0.5)
        self.assertIn('error', falling)
        stalled = caps.caps(self.rows([3.146, 3.149, 3.150, 3.151, 0, 0, 0],
                                      ['completed'] * 4 + ['failed'] * 3), 0.5)
        self.assertEqual(stalled['alpha_clmax_deg'], 11.0)  # last converged point before failed ones
        self.assertEqual(stalled['flags'], [])
        few = caps.caps(self.rows([3.1] * 7, ['completed'] * 2 + ['failed'] * 5), 0.5)
        self.assertIn('error', few)


if __name__ == '__main__':
    unittest.main()
