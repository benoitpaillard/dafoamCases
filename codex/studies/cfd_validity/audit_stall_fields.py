#!/usr/bin/env python3
"""Restartable, read-only audit of existing wallShearStress fields; no CFD.

Supports ASCII/gzip polyMesh and ASCII or binary scalar64 wall vectors.
Unknown formats/states are recorded, never silently approximated. Outputs are
diagnostic until equivalence with a simultaneous DAFoam scalar is demonstrated.
"""
import argparse
import csv
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import time

import numpy as np

VERSION = 2
DEFAULT_ROOTS = [
    '/home/jony/dafoamRuns/codex_pilot_20261205T102947Z/cases',
    '/home/jony/dafoamRuns/codex_nlr7301_20261207T205116Z/cases_nlr',
    '/home/jony/dafoamRuns/codex_cfd_validity_20261202T150820Z/cases',
]


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n')
    temp.replace(path)


def physical_path(path):
    if path.is_file():
        return path
    packed = Path(str(path) + '.gz')
    if packed.is_file():
        return packed
    raise FileNotFoundError(path)


def read(path, manifest):
    path = physical_path(path)
    before = path.stat()
    data = path.read_bytes()
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError(f'input changed while reading: {path}')
    manifest.append({'path': str(path), 'bytes': len(data), 'mtime_ns': after.st_mtime_ns,
                     'sha256': hashlib.sha256(data).hexdigest()})
    return gzip.decompress(data) if path.suffix == '.gz' else data


def foam_body(data):
    match = re.search(rb'FoamFile\s*\{.*?\}', data, re.S)
    if not match:
        raise ValueError('missing FoamFile header')
    return data[match.end():]


def ascii_body(data):
    if not re.search(rb'format\s+ascii\s*;', data[:2048]):
        raise ValueError('polyMesh must be ASCII (binary mesh requires a separate conversion copy)')
    text = foam_body(data).decode('ascii')
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    return re.sub(r'//[^\n]*', '', text)


def wall_mesh(case, instant, manifest):
    mesh = case / 'constant/polyMesh'
    # Most recent coordinate instance at/before this saved state, never a later one.
    coordinate_dir = mesh
    times = sorted((p for p in case.iterdir() if p.is_dir() and numeric(p.name) is not None
                    and numeric(p.name) <= numeric(instant)), key=lambda p: numeric(p.name))
    for t in times:
        if (t / 'polyMesh/points').is_file() or (t / 'polyMesh/points.gz').is_file():
            coordinate_dir = t / 'polyMesh'
        # Refuse a changed topology rather than silently mixing it with constant faces.
        if (t / 'polyMesh/faces').is_file() or (t / 'polyMesh/faces.gz').is_file():
            raise ValueError('time-varying topology is not supported by this audit')
    pts = ascii_body(read(coordinate_dir / 'points', manifest))
    match = re.search(r'(\d+)\s*\(', pts)
    n = int(match.group(1))
    points = np.array([list(map(float, s.split())) for s in re.findall(r'\(([^()]*)\)', pts[match.end():])])
    if points.shape != (n, 3):
        raise ValueError('point count mismatch')
    b = ascii_body(read(mesh / 'boundary', manifest))
    patches = {}
    for name in ('main', 'flap'):
        match = re.search(r'\b' + name + r'\s*\{([^}]*)\}', b, re.S)
        if not match:
            raise ValueError('missing wall patch ' + name)
        patches[name] = {k: int(re.search(k + r'\s+(\d+);', match.group(1)).group(1))
                         for k in ('nFaces', 'startFace')}
    faces = ascii_body(read(mesh / 'faces', manifest))
    match = re.search(r'(\d+)\s*\(', faces)
    nfaces = int(match.group(1))
    wanted = {p['startFace'] + j: (name, j) for name, p in patches.items() for j in range(p['nFaces'])}
    geometry = {name: [] for name in patches}
    count = 0
    for face in re.finditer(r'(\d+)\s*\(([^()]*)\)', faces[match.end():]):
        fi = count
        count += 1
        if fi not in wanted:
            continue
        ids = np.fromstring(face.group(2), dtype=int, sep=' ')
        if len(ids) != int(face.group(1)) or len(ids) < 3:
            raise ValueError('invalid polygon')
        p = points[ids]
        origin = p[0]
        sf = .5 * np.cross(p-origin, np.roll(p, -1, axis=0)-origin).sum(axis=0)
        area = np.linalg.norm(sf)
        if area <= 0 or not math.isfinite(area):
            raise ValueError('degenerate wall polygon')
        geometry[wanted[fi][0]].append((fi, p.mean(axis=0), sf / area, area))
    if count != nfaces or any(len(geometry[k]) != v['nFaces'] for k, v in patches.items()):
        raise ValueError('face count mismatch')
    return geometry


def patch_vectors(data, patch, count):
    boundary = data[data.index(b'boundaryField'):]
    match = re.search(rb'\b' + patch.encode() + rb'\s*\{', boundary)
    if not match:
        raise ValueError('missing field patch ' + patch)
    block = boundary[match.end():]
    # The next value belongs to this patch; reject absent values before its closing brace.
    value = re.search(rb'\bvalue\s+(uniform|nonuniform)\s+', block)
    if not value or b'}' in block[:value.start()]:
        raise ValueError('patch has no explicit wall values')
    body = block[value.end():]
    if value.group(1) == b'uniform':
        match = re.match(rb'\(([^()]*)\)', body)
        vec = np.fromstring(match.group(1).decode(), sep=' ')
        arr = np.tile(vec, (count, 1))
    else:
        match = re.match(rb'List<vector>\s+(\d+)\s*\(', body)
        if not match or int(match.group(1)) != count:
            raise ValueError('wall vector count mismatch')
        payload = body[match.end():]
        if re.search(rb'format\s+binary\s*;', data[:2048]):
            if not re.search(rb'LSB;label=32;scalar=64', data[:2048]):
                raise ValueError('unsupported binary architecture')
            # OpenFOAM binary primitive lists start immediately after opening '('.
            arr = np.frombuffer(payload[:count * 3 * 8], dtype='<f8').reshape(count, 3).copy()
            if not payload[count * 3 * 8:].lstrip().startswith(b')'):
                raise ValueError('binary vector delimiter mismatch')
        else:
            # Always locate the first list terminator; searching literal ');'
            # first can skip a '\n)\n;' and run into the following patch.
            endmatch = re.search(rb'\)\s*;', payload)
            if not endmatch:
                raise ValueError('missing vector-list terminator')
            end = endmatch.start()
            arr = np.array([np.fromstring(s.decode(), sep=' ') for s in re.findall(rb'\(([^()]*)\)', payload[:end])])
    if arr.shape != (count, 3) or not np.isfinite(arr).all():
        raise ValueError('invalid wall vectors')
    return arr


def sigmoid(x):
    return np.exp(-np.logaddexp(0.0, -np.asarray(x)))


def sensor(tau_native, geometry, aoa, tau_ref, beta=10., sharpness=20.):
    angle = math.radians(aoa)
    flow = np.array([math.cos(angle), math.sin(angle), 0.])
    lift = np.array([-math.sin(angle), math.cos(angle), 0.])
    normals = np.array([g[2] for g in geometry])
    areas = np.array([g[3] for g in geometry])
    # Verified in the v2506 image: native wallShearStress=(-Sf/|Sf|)&Reff;
    # the DAFoam function uses body traction=(Sf/|Sf|)&devRhoReff.
    tau_body = -tau_native
    parallel = tau_body @ flow
    side = sigmoid(sharpness * ((-normals) @ lift))
    response = sigmoid(-beta * parallel / tau_ref)
    area_weight = areas * side
    total = area_weight.sum()
    if total <= 0:
        raise ValueError('zero weighted surface')
    contribution = area_weight * response / total
    # A geometric diagnostic only: reversing the in-plane normal gives the
    # LE->TE tangent on the upper surface; lower faces remain masked smoothly.
    tangent = np.column_stack((-normals[:, 1], normals[:, 0], np.zeros(len(normals))))
    norm = np.linalg.norm(tangent, axis=1)
    if (norm < .99).any():
        raise ValueError('wall not a spanwise extrusion; tangent diagnostic invalid')
    tangent /= norm[:, None]
    local = np.einsum('ij,ij->i', tau_body, tangent)
    tangent_s = float((area_weight * sigmoid(-beta * local / tau_ref)).sum() / total)
    return {'S_current': float(contribution.sum()), 'S_tangent_diagnostic': tangent_s,
            'weighted_area': float(total),
            'weighted_sign_disagreement': float((area_weight * (parallel * local < 0)).sum()/total)}, \
        {'tau_parallel': parallel, 'tau_tangent': local, 'side_weight': side,
         'response': response, 'contribution': contribution}


def numeric(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except ValueError:
        return None


def metadata(case, manifest):
    data = {}
    for rel in ('meta.json', 'result.json', 'logs/baseline.json', 'logs/primary_state.json', 'user_stop.json'):
        p = case / rel
        if p.is_file():
            data[rel] = json.loads(read(p, manifest))
    return data


def unchanged(inputs):
    # Hashes, not only timestamps, bind the resumed outputs to exact input bytes.
    for entry in inputs:
        p = Path(entry['path'])
        if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest() != entry['sha256']:
            return False
    return True


def density_scale(metadata):
    """Use recorded production units exactly; label a common-reference fallback.

    Rounding rho to 1.22523 changes an incompressible sigmoid sufficiently to
    fail a strict same-state scalar comparison. Do not silently use that
    rounded reference when the primary result records its exact conversion.
    """
    primary = metadata.get('logs/primary_state.json', {})
    flow = primary.get('flow_model', {})
    if isinstance(flow, dict) and flow.get('model') == 'incompressible':
        rho = float(flow['rho0'])
        if not math.isfinite(rho) or rho <= 0:
            raise ValueError('invalid recorded density')
        return rho, 'logs/primary_state.json:flow_model.rho0'
    return 1.22523, 'adopted common reference; no exact primary density available'


def audit_case(case, output):
    output.mkdir(parents=True, exist_ok=True)
    metadata_inputs = []
    meta = metadata(case, metadata_inputs)
    if 'user_stop.json' in meta:
        result = {'case': str(case), 'status': 'stopped_by_user',
                  'metadata': meta, 'metadata_inputs': metadata_inputs,
                  'physical_classification': 'none: resource stop is not a stall label'}
        atomic_json(output / 'result.json', result)
        return result
    # New NLR cases do not have result.json until the solver/field processing ended.
    if case.parent.name == 'cases_nlr' and 'result.json' not in meta:
        result = {'case': str(case), 'status': 'skipped_active_or_unfinished'}
        atomic_json(output / 'result.json', result)
        return result
    aoa = None
    for record in reversed(list(meta.values())):
        aoa = record.get('aoa_deg', record.get('aoa_requested_deg'))
        if aoa is not None:
            break
    times = sorted([p for p in case.iterdir() if p.is_dir() and numeric(p.name) is not None
                    and numeric(p.name) > 0], key=lambda p: numeric(p.name))
    fields = [t for t in times if (t/'wallShearStress').is_file() or (t/'wallShearStress.gz').is_file()]
    rho, rho_source = density_scale(meta)
    result = {'case': str(case), 'metadata': meta, 'aoa_deg': aoa,
              'available_solution_times': [p.name for p in times], 'states': [],
              'status': 'no_saved_wall_field' if not fields else 'diagnostic_only',
              'equivalence': 'not_demonstrated', 'schema_version': VERSION,
              'definition': {'measure_mode': 'separatedAreaFraction', 'tau_ref_pa': 1.0,
                             'beta': 10., 'side_sharpness': 20., 'rho_for_kinematic_scale': rho,
                             'rho_source': rho_source,
                             'direction': 'parallelToFlow',
                             'scope': 'Recomputed common reference sensor, not automatically the historical case setting.'},
              'metadata_inputs': metadata_inputs}
    if aoa is None:
        result['status'] = 'missing_incidence'
        atomic_json(output / 'result.json', result)
        return result
    for instant in fields:
        manifest = list(metadata_inputs)
        try:
            data = read(instant / 'wallShearStress', manifest)
            dimensions = re.search(rb'dimensions\s*\[([^]]+)\]', data).group(1).split()
            dims = [float(x) for x in dimensions]
            if dims == [0, 2, -2, 0, 0, 0, 0]:
                tau_ref = 1.0 / rho
                units = f'kinematic; rho={rho:.17g} kg/m3 for the 1 Pa sensor scale ({rho_source})'
            elif dims == [1, -1, -2, 0, 0, 0, 0]:
                tau_ref, units = 1.0, 'Pa'
            else:
                raise ValueError('unsupported stress dimensions')
            geom = wall_mesh(case, instant.name, manifest)
            state = {'time': instant.name, 'tau_ref_solver': tau_ref, 'units': units,
                     'patches': {}, 'inputs': manifest,
                     'warning': 'Saved snapshot only; no time-average or DAFoam equivalence asserted.'}
            for patch, faces in geom.items():
                stress = patch_vectors(data, patch, len(faces))
                summary, columns = sensor(stress, faces, float(aoa), tau_ref)
                state['patches'][patch] = summary
                name = output / f'{instant.name}_{patch}.csv'
                temp = name.with_suffix('.csv.tmp')
                with temp.open('w') as stream:
                    writer = csv.writer(stream)
                    writer.writerow(['face', 'x', 'y', 'z', 'nx_fluid', 'ny_fluid', 'nz_fluid',
                                     'area', 'tau_native_x', 'tau_native_y', 'tau_native_z', *columns])
                    for j, (fi, center, normal, area) in enumerate(faces):
                        writer.writerow([fi, *center, *normal, area, *stress[j],
                                         *(value[j] for value in columns.values())])
                temp.replace(name)
            if not unchanged(manifest):
                raise ValueError('input changed during audit')
            state['status'] = 'extracted'
            result['states'].append(state)
        except (ValueError, OSError, AttributeError, IndexError, UnicodeError) as error:
            result['states'].append({'time': instant.name, 'status': 'unresolved',
                                     'reason': str(error), 'inputs': manifest})
    if fields:
        passed = sum(s['status'] == 'extracted' for s in result['states'])
        if not passed:
            result['status'] = 'unresolved_fields'
        elif passed != len(fields):
            result['status'] = 'partial_fields'
    atomic_json(output / 'result.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, action='append')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--max-seconds', type=int, default=7200)
    args = parser.parse_args()
    roots = args.root or list(map(Path, DEFAULT_ROOTS))
    args.output.mkdir(parents=True, exist_ok=True)
    lock = args.output / '.lock'
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise SystemExit('audit lock exists; verify the previous job stopped before removing it')
    os.close(fd)
    started = time.monotonic()
    progress = {'schema_version': VERSION, 'state': 'running', 'cases': [],
                'script_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                'roots': list(map(str, roots)), 'no_cfd': True}
    atomic_json(args.output / 'status.json', progress)
    try:
        for root in roots:
            if not root.is_dir():
                progress['cases'].append({'root': str(root), 'status': 'missing_root'})
                continue
            for case in sorted(root.iterdir()):
                if not case.is_dir():
                    continue
                if time.monotonic() - started > args.max_seconds:
                    progress['state'] = 'time_budget_reached'
                    return
                dest = args.output / root.parent.name / case.name
                print(f'audit {case}', flush=True)
                # Recompute small per-case results on resume; never trust an old result
                # solely because it exists. Each completed state is atomically saved.
                try:
                    result = audit_case(case, dest)
                    progress['cases'].append({'case': str(case), 'status': result['status'],
                        'states_extracted': sum(s['status'] == 'extracted' for s in result.get('states', []))})
                except Exception as error:
                    progress['cases'].append({'case': str(case), 'status': 'error', 'reason': str(error)})
                progress['wall_seconds'] = time.monotonic() - started
                atomic_json(args.output / 'status.json', progress)
        progress['state'] = 'completed_with_diagnostics'
    finally:
        progress['wall_seconds'] = time.monotonic() - started
        atomic_json(args.output / 'status.json', progress)
        lock.unlink()


if __name__ == '__main__':
    main()
