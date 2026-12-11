#!/usr/bin/env python3
"""Write the frozen plans of the stall-limited optimization chain (no CFD).

Chain after the gradient pilot (user decisions of 8 December 2026):
  1. go/no-go on the pilot with the tool rule (cf_pilot_analysis.tool_decision)
  2. calibration polar of the baseline on the working mesh (Mantle +1)
  3. caps from that polar (cf_caps_from_polar.py, margin 0.5 deg)
  4. one bounded optimization, incidence free, Cf-margin constraints

Two files: cf_polar_plan.json (schema of cf_pilot_job.py) and
cf_chain_plan.json (rule, margin, optimization environment and limits).
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIZES = {'patchV': 2, 'flapRotation': 1, 'flapTranslation': 2, 'mainShape': 14, 'flapShape': 10}
IMAGE = {'tag': 'dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh-cfmargin-20261208',
         'id': 'sha256:58f9c4090743f977f0d77ce6de05af6fb21675e226fbbb885f4890b2354789db'}
BASE = {'source_case': '/home/jony/dafoamRuns/codex_stall_capture_20261208T133421Z/case', 'time': '8699',
        'aoa_deg': 10.5, 'mesh': 'Mantle +1 (m_d100_p1), fixed connectivity, IDWarp rotations off',
        'model': 'DASimpleFoam, SpalartAllmarasFv3, bounded Gauss linearUpwindV grad(U)'}
COMMON = {
    'FLOW_MODEL': 'incompressible', 'BASELINE_AOA': '10.5', 'PRIMAL_STOP_POLICY': 'residual',
    'PRIMAL_MIN_RES_TOL': '1e-8', 'ENABLE_STALL_SLOPE_CONSTRAINT': '0',
    'ENABLE_SEPARATION_CONSTRAINT': '1', 'SEPARATION_MEASURE_MODE': 'separatedAreaFraction',
    'SEPARATION_TAU_REF': '1', 'SEPARATION_SOFTPLUS_BETA': '10', 'IDWARP_USE_ROTATIONS': '0',
    'PROFILE_FAIRNESS_REFERENCE_DIR': 'reference/analytic_cad', 'ENABLE_CF_MARGIN_RESPONSE': '1',
    'CF_MARGIN_THRESHOLD': '0.001', 'CF_MARGIN_WIDTH': '0.0003', 'OMP_NUM_THREADS': '1',
    'OPENBLAS_NUM_THREADS': '1', 'MALLOC_ARENA_MAX': '2', 'HOME': '/home/dafoamuser'}
ITERATION_CAP = 8000  # endTime of the polar template controlDict
# Amendment of 9 December 2026 (user: long convergence is acceptable if it secures the
# adjoint and the optimizer's choices): the optimization solves to the tolerance at which
# the gradients are verified by the pilot (1e-10), with a larger iteration cap and 72 h.
OPTIMIZATION_ITERATION_CAP = 12000


def aoa_leg(delta):
    increments = {name: [0.0] * size for name, size in SIZES.items()}
    increments['patchV'][1] = delta
    return {'label': f'aoa_{10.5 + delta:g}', 'increments': increments}


def main():
    deltas = [-0.5, 0.0, 0.25, 0.5, 0.75, 1.0, 1.5]
    polar = {
        'schema_version': 1, 'name': 'baseline calibration polar for the Cf-margin caps',
        'frozen': '2026-12-08, before launch', 'image': IMAGE, 'base_state': BASE,
        'seed': 'every incidence starts from the converged 10.5 deg base fields, as an optimizer step would',
        'environment': COMMON,
        'primal': {'residual_target': 1e-8, 'iteration_cap': ITERATION_CAP, 'timeout_s_per_solve': 7200,
                   'mpi_ranks': 8, 'rule': 'an incidence that does not converge is recorded as failed; '
                                           'it is not a physical stall label'},
        'adjoint': {'timeout_s_total': 0},
        'budget': {'primal_solves': len(deltas), 'adjoint_right_hand_sides': 0, 'deadline_s': 36000,
                   'cpus': 8, 'memory': '16g', 'swap': 'none'},
        'jobs': [{'id': f'aoa_{10.5 + d:g}', 'phase': 1, 'task': 'derivative_point',
                  'role': 'baseline polar point from the seed', 'legs': [aoa_leg(d)], 'critical': False}
                 for d in deltas],
    }
    optimization_env = dict(COMMON, **{
        'OPT_STAGE': 'joint', 'OPT_MAX_ITERATIONS': '30', 'ENABLE_CF_MARGIN_CONSTRAINT': '1',
        'PRIMAL_MIN_RES_TOL': '1e-10',
        # Witnesses stay recorded but cost no adjoint right-hand side.
        'ENABLE_SEPARATION_OPT_CONSTRAINT': '0', 'ADJ_GMRES_REL_TOL': '1.0e-8',
        # Fixed-connectivity window: three times the documented per-remesh windows
        # (0.75 deg, 1.5 deg, 1 mm, 3 mm main, 2 mm flap); mesh-quality failures reject the step.
        'LOCAL_AOA_TRUST_DEG': '1.5', 'LOCAL_FLAP_ROTATION_TRUST_DEG': '3.0',
        'LOCAL_FLAP_TRANSLATION_TRUST_M': '0.003', 'MAIN_SHAPE_BOUND': '0.009', 'FLAP_SHAPE_BOUND': '0.006',
        'N_PROCS': '8', 'OPT_TIMEOUT_S': '259200'})
    chain = {
        'schema_version': 1, 'name': 'stall-limited lift optimization chain', 'frozen': '2026-12-08, before launch',
        'image': IMAGE, 'base_state': BASE,
        'decisions': {
            'working_mesh': 'Mantle, fixed connectivity; +2 as the check; snappy as one final cross-check '
                            '(user decision, 8 December 2026)',
            'go_rule': 'no-go only if the main-element Cf-margin gradient has a wrong sign or is off by more '
                       'than 20 % at every resolved step in a direction that was run',
            'cap_rule': 'main cap = baseline sensor value 0.5 deg before the incidence of its largest converged '
                        'CL on this mesh; flap cap = same value (not calibrated by an incidence polar)',
            'incidence': 'design variable, bounded by the trust window and the constraints',
            'end': '30 optimizer iterations or 72 h; judged afterwards by polars of baseline and optimum on +1 '
                   'and +2; one fallback only (same sensor at +0.5 deg) if margin was lost'},
        'amendments': [
            {'date': '2026-12-09', 'before_optimization_start': True,
             'reason': 'user: long convergence is acceptable if it secures the adjoint and the optimizer choices',
             'changes': {'optimization PRIMAL_MIN_RES_TOL': '1e-8 -> 1e-10 (the tolerance of the gradient pilot)',
                         'optimization iteration cap': '8000 -> 12000',
                         'optimization time limit': '48 h -> 72 h',
                         'container memory': '16 GiB -> 32 GiB after the pilot adjoint OOM'},
             'unchanged': 'calibration polar at 1e-8 / 8000 (already running; the caps are working values)'}],
        'cap_margin_deg': 0.5,
        'iteration_cap': ITERATION_CAP,
        'optimization_iteration_cap': OPTIMIZATION_ITERATION_CAP,
        'optimization': {
            'task': 'run_driver, optimizer Uno (filtersqp trust region)', 'environment': optimization_env,
            'objective': 'maximize high_lift CL',
            'constraints': ['mainCfMargin <= cap', 'flapCfMargin <= cap', 'thickness, volume, fairness, slot '
                            'clearance and non-orthogonality as in the existing joint stage'],
            'adjoint_right_hand_sides_per_iteration': 'CL, mainCfMargin, flapCfMargin (and the trivial nonOrtho)',
            'limits': {'cpus': 8, 'memory': '32g', 'swap': 'none', 'timeout_s': 259200}},
        'not_claimed': ['global maximum', 'mesh-converged CLmax', '3-D validity', 'calibrated flap limit'],
    }
    (HERE / 'cf_polar_plan.json').write_text(json.dumps(polar, indent=1) + '\n')
    (HERE / 'cf_chain_plan.json').write_text(json.dumps(chain, indent=1) + '\n')
    print('polar jobs', [j['id'] for j in polar['jobs']])


if __name__ == '__main__':
    main()
