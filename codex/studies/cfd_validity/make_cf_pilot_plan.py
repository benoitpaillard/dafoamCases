#!/usr/bin/env python3
"""Write the frozen C03 gradient-pilot plan (no CFD).

One base state, four directions, three steps in ratio two, every process
restarts from the same seed (the converged base fields). User choices of
8 December 2026: base 10.5 deg, converged base as the seed, pilot caps
0.12 (main) / 0.04 (flap) as hypotheses, not calibrated limits.
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIZES = {'patchV': 2, 'flapRotation': 1, 'flapTranslation': 2, 'mainShape': 14, 'flapShape': 10}
CF = 'high_lift.aero_post.'
ADJOINT_OF = [CF + 'mainCfMargin', CF + 'flapCfMargin', CF + 'mainSeparation', CF + 'flapSeparation']
DIRECTIONS = [
    # id, group, index, steps (physical units), unit, label of the steps
    ('main10', 'mainShape', 10, [0.00075, 0.0015, 0.003], 'm (FFD control-point displacement)'),
    ('aoa', 'patchV', 1, [0.05, 0.10, 0.20], 'deg'),
    ('flaprot', 'flapRotation', 0, [0.0625, 0.125, 0.25], 'deg'),
    ('flapty', 'flapTranslation', 1, [0.000125, 0.00025, 0.0005], 'm'),
]


def increments(group=None, index=None, value=0.0):
    out = {name: [0.0] * size for name, size in SIZES.items()}
    if group is not None:
        out[group][index] = value
    return out


def leg(label, group=None, index=None, value=0.0):
    return {'label': label, 'increments': increments(group, index, value)}


def main():
    jobs = [
        {'id': 'base', 'phase': 1, 'task': 'derivative_point', 'role': 'base from the seed',
         'legs': [leg('base')], 'critical': True},
        {'id': 'noise_main10_p3mm', 'phase': 1, 'task': 'derivative_point',
         'role': 'repeat of main10 +3 mm from the seed, then return to x0 from that state',
         'legs': [leg('main10_p3mm_repeat', 'mainShape', 10, 0.003), leg('return_from_p3mm')], 'critical': True},
        {'id': 'noise_main10_m3mm', 'phase': 1, 'task': 'derivative_point',
         'role': 'repeat of main10 -3 mm from the seed, then return to x0 from that state',
         'legs': [leg('main10_m3mm_repeat', 'mainShape', 10, -0.003), leg('return_from_m3mm')], 'critical': True},
        {'id': 'adjoint', 'phase': 1, 'task': 'derivative_totals', 'role': 'base repeat, then four adjoints',
         'legs': [leg('base_repeat')], 'critical': True, 'totals_of': ADJOINT_OF},
    ]
    for did, group, index, steps, unit in DIRECTIONS:
        for h in steps:
            for sign, tag in ((1.0, 'p'), (-1.0, 'm')):
                jobs.append({'id': f'{did}_{tag}{h:g}', 'phase': 1 if did == 'main10' else 2,
                             'task': 'derivative_point', 'role': 'finite-difference leg from the seed',
                             'direction': did, 'h': sign * h,
                             'legs': [leg(f'{did}_{tag}{h:g}', group, index, sign * h)], 'critical': False})
    primals = sum(len(j['legs']) for j in jobs)
    plan = {
        'schema_version': 1,
        'name': 'C03 Cf-margin gradient pilot',
        'frozen': '2026-12-08, before launch',
        'brief': 'docs/BRIEF_20261208_CF_MARGIN_AND_OFFLINE_H.md',
        'image': {'tag': 'dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh-cfmargin-20261208',
                  'id': 'sha256:58f9c4090743f977f0d77ce6de05af6fb21675e226fbbb885f4890b2354789db'},
        'base_state': {
            'source_case': '/home/jony/dafoamRuns/codex_stall_capture_20261208T133421Z/case',
            'time': '8699', 'aoa_deg': 10.5, 'geometry': 'archived C2 CAD/FFD (separated FFD), zero design',
            'mesh': 'Mantle +1 (m_d100_p1), fixed connectivity, IDWarp rotations off',
            'model': 'DASimpleFoam, SpalartAllmarasFv3, bounded Gauss linearUpwindV grad(U)',
            'qualification': 'residual stop 9.98679565035e-11 at 1e-10; scalar comparison passed; '
                             'not a complete CFD/adjoint qualification',
            'recorded': {'CL': 3.148902222472017, 'main_separation': 0.037064503122073995,
                         'flap_separation': 0.002405388520405446},
            'frozen_8_rank_cf_margin': {'main': 0.118362237973, 'flap': 0.0241620210815}},
        'seed': 'Every process starts from a private copy of the same template: original mesh, start fields = '
                'saved final fields of the base state (U, p, nuTilda, nut, phi). No chaining between processes; '
                'the only in-process chained legs are the two return-to-x0 noise legs.',
        'sensor': {'measureMode': 'cfMargin', 'directionMode': 'geometricTangent', 'CfThreshold': 0.001,
                   'CfWidth': 0.0003, 'CfReferencePressure_solver_units': 1250.0, 'surfaceMode': 'suction',
                   'sideSharpness': 20.0, 'chordwiseMask': 'none',
                   'witness': 'separatedAreaFraction, tauRef 1 Pa, beta 10, parallelToFlow'},
        'environment': {
            'FLOW_MODEL': 'incompressible', 'BASELINE_AOA': '10.5', 'PRIMAL_STOP_POLICY': 'residual',
            'PRIMAL_MIN_RES_TOL': '1e-10', 'ENABLE_STALL_SLOPE_CONSTRAINT': '0',
            'ENABLE_SEPARATION_CONSTRAINT': '1', 'SEPARATION_MEASURE_MODE': 'separatedAreaFraction',
            'SEPARATION_TAU_REF': '1', 'SEPARATION_SOFTPLUS_BETA': '10', 'IDWARP_USE_ROTATIONS': '0',
            'PROFILE_FAIRNESS_REFERENCE_DIR': 'reference/analytic_cad', 'ENABLE_CF_MARGIN_RESPONSE': '1',
            'CF_MARGIN_THRESHOLD': '0.001', 'CF_MARGIN_WIDTH': '0.0003', 'ADJ_GMRES_REL_TOL': '1.0e-8',
            'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'MALLOC_ARENA_MAX': '2',
            'HOME': '/home/dafoamuser'},
        'primal': {'residual_target': 1e-10, 'iteration_cap': 24000, 'timeout_s_per_solve': 14400,
                   'mpi_ranks': 8, 'rule': 'no gradient on a failed state; caps are never adapted'},
        'adjoint': {'responses': ADJOINT_OF, 'gmres_relative_tolerance': 1e-8, 'gmres_max_iterations': 2000,
                    'timeout_s_total': 14400, 'state': 'base repeat solved in the same process from the seed',
                    'CL': 'measured on every primal; its adjoint is not computed or qualified in this pilot'},
        'directions': [{'id': d, 'group': g, 'index': i, 'steps': s, 'unit': u} for d, g, i, s, u in DIRECTIONS],
        'candidate_caps': {
            'status': 'pilot hypotheses chosen by the user before any derivative result; not calibrated limits. '
                      'They were chosen knowing the base-state values, so activity is a near-limit numerical '
                      'test, not a calibration.',
            'main': 0.12, 'flap': 0.04, 'scalers': {'main': 1.0 / 0.12, 'flap': 1.0 / 0.04},
            'activity_rule': 'scaled slack scaler*(cap - value) <= 0.05 at the base (existing contract)',
            'expected_scaled_slack_from_frozen_values': {'main': (0.12 - 0.118362237973) / 0.12,
                                                         'flap': (0.04 - 0.0241620210815) / 0.04}},
        'classification': {
            'source': 'post/topology/derivatives.py classify_component, constants of '
                      'studies/adaptive_topology/derivatives_design.json',
            'coverage_factor_k': 2, 'relative_error_ceiling': 0.05, 'relative_error_target': 0.01,
            'noise': 'u_R = max(prior, range of the noise set {base, return_from_p3mm, return_from_m3mm}); '
                     'prior 3e-5 for CL only, no prior transplanted to the Cf responses or witnesses',
            'noise_priors': {CF + 'CL': 3e-05},
            'identical_start_checks': ['main10 +/-3 mm repeats against the finite-difference legs',
                                       'adjoint-task base repeat against base'],
            'identical_start_limit': 1e-4},
        'order': 'phase 1: base, two noise processes, adjoint task, main10 legs; phase 2: aoa, flaprot, flapty',
        'continuation_rule': 'Phase 2 starts only if every critical phase-1 process completed and mainCfMargin '
                             'in direction main10 shows no clear disagreement (contract definition) with the '
                             'measured noise. A failed finite-difference leg is recorded and the level is missing.',
        'budget': {'primal_solves': primals, 'adjoint_right_hand_sides': len(ADJOINT_OF),
                   'additional_primals_imposed_by_framework': 0, 'deadline_s': 86400,
                   'cpus': 8, 'memory': '16g', 'swap': 'none',
                   'estimate': 'earlier warm legs at 1e-10 took about 14 min and adjoints about 10 min each '
                               '(pilot_c4_steps_a10); measured times of this run replace this estimate'},
        'not_covered': ['flapShape', 'flapTranslation x', 'other mainShape components', 'combined directions',
                        'second incidence or guard scenario', 'CL adjoint', 'flap response near its cap'],
        'jobs': jobs,
    }
    assert primals == 30
    path = HERE / 'cf_pilot_plan.json'
    path.write_text(json.dumps(plan, indent=1) + '\n')
    print(path, 'jobs', len(jobs), 'primals', primals)


if __name__ == '__main__':
    main()
