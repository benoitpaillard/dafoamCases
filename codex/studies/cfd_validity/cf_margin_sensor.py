#!/usr/bin/env python3
"""Reference (offline) definition of the wall-shear sensors, no CFD.

Mirrors the options of DAFunctionWallShearStressSoftplus so that one Python
function is the comparison target of the legacy modes and of the candidate
`cfMargin` mode. Inputs are per-face arrays of one wall patch:

  tau_body : body-side viscous traction (opposite sign of native
             OpenFOAM wallShearStress), solver units
  centers  : face centres
  normals  : unit face normals pointing out of the fluid (Sf/|Sf|)
  areas    : face areas

The sensor is a smoothed low-friction area fraction. It is neither a
separated fraction nor a margin in degrees.
"""
import math

import numpy as np

SQRT12 = math.sqrt(12.0)


def sigmoid(x):
    return np.exp(-np.logaddexp(0.0, -np.asarray(x, dtype=float)))


def local_frame(centers, areas, flow_axis=0, normal_axis=1):
    """Smooth element frame from area moments of the whole patch.

    Centroid and principal axis follow rigid motion of the element and depend
    smoothly on the geometry; no running min/max of face centres is used.
    The chord coordinate s = 1/2 + xi/(sqrt(12) sigma) is about 0 at the
    leading edge and 1 at the trailing edge for an airfoil-like contour; its
    actual end values are geometry dependent and must be reported.
    """
    xy = np.asarray(centers, dtype=float)[:, [flow_axis, normal_axis]]
    areas = np.asarray(areas, dtype=float)
    total = areas.sum()
    if not np.isfinite(total) or total <= 0:
        raise ValueError('zero patch area')
    centroid = (areas[:, None] * xy).sum(axis=0) / total
    d = xy - centroid
    ixx = (areas * d[:, 0] ** 2).sum() / total
    iyy = (areas * d[:, 1] ** 2).sum() / total
    ixy = (areas * d[:, 0] * d[:, 1]).sum() / total
    # Same closed form as the C++ function: largest eigenvalue of the 2x2
    # moment tensor and the eigenvector (major - iyy, ixy), whose flow-axis
    # component is non-negative (leading-to-trailing-edge orientation).
    half = 0.5 * (ixx - iyy)
    variance = 0.5 * (ixx + iyy) + math.sqrt(half * half + ixy * ixy)
    minor = ixx + iyy - variance
    raw = np.array([variance - iyy, ixy])
    norm = math.hypot(raw[0], raw[1])
    if variance <= 1e-15 or norm <= 1e-15 or minor > 0.25 * variance:
        raise ValueError('patch is not elongated enough to define a chord axis')
    axis = raw / norm
    if axis[0] < 0.1:
        raise ValueError('chord axis nearly perpendicular to the reference flow axis')
    sigma = math.sqrt(variance)
    s = 0.5 + (d @ axis) / (SQRT12 * sigma)
    return s, {'centroid': centroid.tolist(), 'axis': axis.tolist(), 'sigma': sigma,
               'theta_deg': math.degrees(math.atan2(axis[1], axis[0])),
               'minor_to_major_variance': minor / variance}


def directions(aoa_deg, flow_axis=0, normal_axis=1):
    angle = math.radians(aoa_deg)
    flow = np.zeros(3)
    lift = np.zeros(3)
    flow[flow_axis], flow[normal_axis] = math.cos(angle), math.sin(angle)
    lift[flow_axis], lift[normal_axis] = -math.sin(angle), math.cos(angle)
    span = np.cross(np.eye(3)[flow_axis], np.eye(3)[normal_axis])
    return flow, lift, span


def evaluate(tau_body, centers, normals, areas, aoa_deg, *, measure_mode,
             direction_mode='parallelToFlow', tau_ref=None, beta=10.0,
             cf_threshold=None, cf_width=None, cf_reference_pressure=None,
             side_sharpness=20.0, surface_mode='suction', chordwise_mask='none',
             window_start=None, window_width=None, window_end=None,
             flow_axis=0, normal_axis=1):
    tau_body = np.asarray(tau_body, dtype=float)
    normals = np.asarray(normals, dtype=float)
    areas = np.asarray(areas, dtype=float)
    flow, lift, span = directions(aoa_deg, flow_axis, normal_axis)
    solid_to_fluid = -normals
    if direction_mode == 'parallelToFlow':
        projected = tau_body @ flow
    elif direction_mode == 'geometricTangent':
        if (np.abs(normals @ span) > 1e-6).any():
            raise ValueError('wall is not a spanwise extrusion; geometric tangent undefined')
        # Leading-edge to trailing-edge on the suction side; continuous around
        # the closed contour and independent of the instantaneous shear sign.
        tangent = np.cross(solid_to_fluid, span)
        projected = np.einsum('ij,ij->i', tau_body, tangent)
    else:
        raise ValueError('unsupported direction mode')
    if measure_mode == 'separatedAreaFraction':
        if tau_ref is None or tau_ref <= 0 or beta <= 0:
            raise ValueError('tau_ref and beta must be positive')
        argument = -beta * projected / tau_ref
        cf = None
    elif measure_mode == 'cfMargin':
        values = (cf_threshold, cf_width, cf_reference_pressure)
        if any(v is None or not math.isfinite(v) for v in values):
            raise ValueError('cfMargin requires finite threshold, width and reference pressure')
        if cf_threshold < 0 or cf_width <= 0 or cf_reference_pressure <= 0:
            raise ValueError('cfMargin requires threshold >= 0, width > 0, reference pressure > 0')
        cf = projected / cf_reference_pressure
        argument = (cf_threshold - cf) / cf_width
    else:
        raise ValueError('unsupported measure mode')
    response = sigmoid(argument)
    if surface_mode == 'suction':
        side = sigmoid(side_sharpness * (solid_to_fluid @ lift))
    elif surface_mode == 'all':
        side = np.ones(len(areas))
    else:
        raise ValueError('unsupported surface mode')
    s, frame = local_frame(centers, areas, flow_axis, normal_axis)
    if chordwise_mask == 'none':
        window = np.ones(len(areas))
    elif chordwise_mask == 'smoothWindow':
        if window_start is None or window_width is None or window_width <= 0:
            raise ValueError('smoothWindow requires a start and a positive width')
        window = sigmoid((s - window_start) / window_width)
        if window_end is not None:
            window = window * sigmoid((window_end - s) / window_width)
    else:
        raise ValueError('unsupported chordwise mask')
    weight = areas * side * window
    total = weight.sum()
    if not np.isfinite(total) or total <= 1e-15:
        raise ValueError('selected wall area is zero')
    columns = {'s': s, 'projected': projected, 'cf': cf, 'argument': argument,
               'response': response, 'side_weight': side, 'window_weight': window,
               'weight': weight, 'lower_side': (solid_to_fluid @ lift) < 0}
    return float((weight * response).sum() / total), float(total), columns, frame
