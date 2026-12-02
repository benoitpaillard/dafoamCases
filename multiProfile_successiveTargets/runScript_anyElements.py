#!/usr/bin/env python
"""
DAFoam run script for the NACA0012 airfoil at low-speed
"""

# =============================================================================
# Imports
# =============================================================================
import os,glob
import subprocess
import argparse
import numpy as np
import json
from mpi4py import MPI
import openmdao.api as om
from pyspline import Curve
from mphys.multipoint import Multipoint
from dafoam.mphys import DAFoamBuilder, OptFuncs
from mphys.scenario_aerodynamic import ScenarioAerodynamic
from pygeo.mphys import OM_DVGEOCOMP
from pygeo import geo_utils


parser = argparse.ArgumentParser()
# which optimizer to use. Options are: IPOPT (default), SLSQP, and SNOPT
parser.add_argument("-optimizer", help="optimizer to use", type=str, default="IPOPT")
# which task to run. Options are: opt (default), runPrimal, runAdjoint, checkTotals
parser.add_argument("-task", help="type of run to do", type=str, default="run_driver")
args = parser.parse_args()


profiles=['profile'+str(i) for i in range(len(glob.glob('profile*.stl')))]


def reconstruct_latest_for_post():
    """Write the latest decomposed moving mesh/fields to the root case."""
    if MPI.COMM_WORLD.rank == 0:
        for cmd in [
            "reconstructParMesh -latestTime",
            "reconstructPar -latestTime",
            "foamToVTK -latestTime -overwrite -name VTK_latest -no-fields",
        ]:
            status = subprocess.call(cmd, shell=True)
            if status != 0:
                print(f"Warning: {cmd} failed with status {status}", flush=True)
    MPI.COMM_WORLD.Barrier()


# =============================================================================
# Rear-element axis / main-element anchor constraint setup
# =============================================================================
# This custom geometric constraint keeps the rear-element axis colinear with an
# anchor point embedded in the main element. The rear axis is defined by two
# embedded points A and B, typically near the flap leading and trailing edges.
#
# Provide the anchor point either by creating AnchorProfile1.txt (preferred) or
# by editing HINGE_POINT_PROFILE1 below.
#
# File format accepted by the helper below:
#   x y
# or
#   x y z
#
# If only x and y are given, z is set to 0.05 (mid-plane of the 2D extrusion).

REAR_PROFILE_INDEX = 1
HINGE_POINT_PROFILE1 = np.loadtxt('center0')#np.array([0.5, 0.14, 0.05])


def _load_single_point(fname, default_z=0.05):
    arr = np.atleast_1d(np.loadtxt(fname)).astype(float).reshape(-1)
    if arr.size < 2:
        raise ValueError(f"{fname} must contain at least x and y coordinates")
    if arr.size == 2:
        arr = np.array([arr[0], arr[1], default_z])
    return arr[:3]


def _get_constraint_points(profile_index=REAR_PROFILE_INDEX):
    le_file = f"LEconsProfile{profile_index}"
    te_file = f"TEconsProfile{profile_index}"
    anchor_file = f"AnchorProfile{profile_index}.txt"

    axis_a = _load_single_point(le_file)

    if not os.path.isfile(te_file):
        raise FileNotFoundError(
            f"Missing {te_file}. The custom colinearity constraint needs a rear-axis point near the trailing edge."
        )
    axis_b = _load_single_point(te_file)

    if os.path.isfile(anchor_file):
        anchor = _load_single_point(anchor_file)
    elif HINGE_POINT_PROFILE1 is not None:
        anchor = np.asarray(HINGE_POINT_PROFILE1, dtype=float).reshape(3)
    else:
        raise FileNotFoundError(
            f"Missing {anchor_file}. Create this file with the anchor-point coordinates inside the main element, or set HINGE_POINT_PROFILE1 in the script."
        )

    ref_chord = np.linalg.norm(axis_b[:2] - axis_a[:2])
    if ref_chord <= 1.0e-12:
        raise ValueError(
            f"Rear-axis reference length built from {le_file} and {te_file} is zero."
        )

    return anchor, axis_a, axis_b, ref_chord


ANCHOR_POINT_1, REAR_AXIS_POINT_A_1, REAR_AXIS_POINT_B_1, REAR_AXIS_REF_CHORD_1 = _get_constraint_points()


def _get_main_ffd_shape0_limits(profile_index=0, min_gap=0.06, max_tip_shear=0.02):
    ffd_file = f"FFD/profile{profile_index}.xyz"
    arr = np.loadtxt(ffd_file)
    if arr.shape[0] != 3:
        raise ValueError(f"{ffd_file} must contain x/y/z rows")

    n_x = arr.shape[1] // 4
    y = arr[1, : 2 * n_x]
    gaps = []
    for i in range(1, n_x // 2):
        gaps.append(y[i] - y[n_x + i])

    if not gaps:
        raise ValueError(f"Could not build main FFD gap constraints from {ffd_file}")

    return np.array(gaps), float(min_gap), float(max_tip_shear)


MAIN_FFD_GAPS_0, MAIN_FFD_MIN_GAP_0, MAIN_FFD_MAX_TIP_SHEAR_0 = _get_main_ffd_shape0_limits()


class MainFfdNoCrossConstraint(om.ExplicitComponent):
    """Keep the main-element FFD rows separated and limit tip x-shear."""

    def initialize(self):
        self.options.declare("initial_gaps", types=np.ndarray)
        self.options.declare("n_shape", types=int)

    def setup(self):
        self.initial_gaps = self.options["initial_gaps"]
        self.n_gap = len(self.initial_gaps)
        self.n_shape = self.options["n_shape"]

        self.add_input("shape0", shape=self.n_shape)
        self.add_output("gap", shape=self.n_gap)
        self.add_output("tipShear", shape=1)

        gap_rows = []
        gap_cols = []
        gap_vals = []
        for i in range(self.n_gap):
            gap_rows.extend([i, i])
            gap_cols.extend([2 * i, 2 * i + 1])
            gap_vals.extend([1.0, -1.0])

        self.declare_partials("gap", "shape0", rows=np.array(gap_rows), cols=np.array(gap_cols), val=np.array(gap_vals))
        self.declare_partials("tipShear", "shape0", rows=np.array([0]), cols=np.array([self.n_shape - 1]), val=np.array([1.0]))

    def compute(self, inputs, outputs):
        shape0 = inputs["shape0"]
        for i in range(self.n_gap):
            outputs["gap"][i] = self.initial_gaps[i] + shape0[2 * i] - shape0[2 * i + 1]
        outputs["tipShear"] = shape0[-1]


class RearAxisAnchorConstraint(om.ExplicitComponent):
    """Constraint g = 0 enforcing that anchor, A, and B remain colinear in x-y."""

    def initialize(self):
        self.options.declare("c_ref", types=float)

    def setup(self):
        self.add_input("anchor", shape=3)
        self.add_input("axis_a", shape=3)
        self.add_input("axis_b", shape=3)
        self.add_output("rearAxisThroughAnchor", shape=1)

        rows = np.zeros(3, dtype=int)
        cols = np.arange(3, dtype=int)
        self.declare_partials("rearAxisThroughAnchor", "anchor", rows=rows, cols=cols)
        self.declare_partials("rearAxisThroughAnchor", "axis_a", rows=rows, cols=cols)
        self.declare_partials("rearAxisThroughAnchor", "axis_b", rows=rows, cols=cols)

    def compute(self, inputs, outputs):
        H = inputs["anchor"]
        A = inputs["axis_a"]
        B = inputs["axis_b"]
        c2 = self.options["c_ref"] ** 2

        ax = H[0] - A[0]
        ay = H[1] - A[1]
        bx = B[0] - A[0]
        by = B[1] - A[1]

        outputs["rearAxisThroughAnchor"] = (ax * by - ay * bx) / c2

    def compute_partials(self, inputs, partials):
        H = inputs["anchor"]
        A = inputs["axis_a"]
        B = inputs["axis_b"]
        c2 = self.options["c_ref"] ** 2

        ax = H[0] - A[0]
        ay = H[1] - A[1]
        bx = B[0] - A[0]
        by = B[1] - A[1]

        partials["rearAxisThroughAnchor", "anchor"] = np.array([by, -bx, 0.0]) / c2
        partials["rearAxisThroughAnchor", "axis_b"] = np.array([-ay, ax, 0.0]) / c2
        partials["rearAxisThroughAnchor", "axis_a"] = np.array([ay - by, bx - ax, 0.0]) / c2


class PatchVelocityToU(om.ExplicitComponent):
    """Convert fixed-speed AoA input into the inlet velocity vector."""

    def setup(self):
        self.add_input("patchV", val=np.array([U0, aoa0]))
        self.add_output("inoutU", val=np.array([U0, 0.0, 0.0]))
        self.declare_partials("inoutU", "patchV", rows=[0, 0, 1, 1], cols=[0, 1, 0, 1])

    def compute(self, inputs, outputs):
        u_mag, aoa_deg = inputs["patchV"]
        aoa_rad = np.deg2rad(aoa_deg)
        outputs["inoutU"] = np.array([u_mag * np.cos(aoa_rad), u_mag * np.sin(aoa_rad), 0.0])

    def compute_partials(self, inputs, partials):
        u_mag, aoa_deg = inputs["patchV"]
        aoa_rad = np.deg2rad(aoa_deg)
        deg = np.pi / 180.0
        partials["inoutU", "patchV"] = np.array(
            [
                np.cos(aoa_rad),
                -u_mag * np.sin(aoa_rad) * deg,
                np.sin(aoa_rad),
                u_mag * np.cos(aoa_rad) * deg,
            ]
        )


class FlowAlignedAeroCoeffs(om.ExplicitComponent):
    """Rotate fixed-frame force coefficients into drag/lift axes."""

    def setup(self):
        self.add_input("forceX", val=np.zeros(1))
        self.add_input("forceY", val=np.zeros(1))
        self.add_input("patchV", val=np.array([U0, aoa0]))
        self.add_output("CD", val=np.zeros(1))
        self.add_output("CL", val=np.zeros(1))
        self.declare_partials("CD", "forceX")
        self.declare_partials("CD", "forceY")
        self.declare_partials("CL", "forceX")
        self.declare_partials("CL", "forceY")
        self.declare_partials("CD", "patchV", rows=[0, 0], cols=[0, 1])
        self.declare_partials("CL", "patchV", rows=[0, 0], cols=[0, 1])

    def compute(self, inputs, outputs):
        force_x = inputs["forceX"][0]
        force_y = inputs["forceY"][0]
        aoa_rad = np.deg2rad(inputs["patchV"][1])
        c = np.cos(aoa_rad)
        s = np.sin(aoa_rad)
        outputs["CD"] = force_x * c + force_y * s
        outputs["CL"] = -force_x * s + force_y * c

    def compute_partials(self, inputs, partials):
        force_x = inputs["forceX"][0]
        force_y = inputs["forceY"][0]
        aoa_rad = np.deg2rad(inputs["patchV"][1])
        c = np.cos(aoa_rad)
        s = np.sin(aoa_rad)
        deg = np.pi / 180.0
        cd = force_x * c + force_y * s
        cl = -force_x * s + force_y * c

        partials["CD", "forceX"] = c
        partials["CD", "forceY"] = s
        partials["CL", "forceX"] = -s
        partials["CL", "forceY"] = c
        partials["CD", "patchV"] = np.array([0.0, cl * deg])
        partials["CL", "patchV"] = np.array([0.0, -cd * deg])


# =============================================================================
# Input Parameters
# =============================================================================
U0 = 5.0
p0 = 0.0
nuTilda0 = 4.5e-5#nu*4.349*(turbl)**0.25
CL_target = 2.7
aoa0 = 0
#A0 = 1*(1+0.5+0.5)
A0 = .1*(len(profiles))
# rho is used for normalizing CD and CL
rho0 = 1.0
MAIN_THICKNESS_MIN = 0.04
MAIN_THICKNESS_MAX = 0.10
MAIN_CENTER_THICKNESS_MIN = 0.06

# Input parameters for DAFoam
daOptions = {
"writeDeformedFFDs": True,
    "designSurfaces": profiles,
    "solverName": "DASimpleFoam",
    "primalMinResTol": 1.0e-4,
    "primalMinIters": 400,
    "primalFuncStdTol": {"tol": 1.0e-5, "funcName": "CD", "nStepsFrac": 0.4},
#    "printInterval":10,
#    "writeMinorIterations":True,
    "primalBC": {
        "U0": {"variable": "U", "patches": ["inout"], "value": [U0, 0.0, 0.0]},
        "p0": {"variable": "p", "patches": ["inout"], "value": [p0]},
        "nuTilda0": {"variable": "nuTilda", "patches": ["inout"], "value": [nuTilda0]},
        "useWallFunction": True,
    },
    # Keep DAFoam on fixed-frame forces; OpenMDAO rotates these to flow axes.
    "function": {
        "CD": {
            "type": "force",
            "source": "patchToFace",
            "patches": profiles,
            "directionMode": "fixedDirection",
            "direction": [1.0, 0.0, 0.0],
            "scale": 1.0 / (0.5 * U0 * U0 * A0 * rho0),
        },
        "CL": {
            "type": "force",
            "source": "patchToFace",
            "patches": profiles,
            "directionMode": "fixedDirection",
            "direction": [0.0, 1.0, 0.0],
            "scale": 1.0 / (0.5 * U0 * U0 * A0 * rho0),
        },
        "skewness": {
            "type": "meshQualityKS",
            "source": "allCells",
            "coeffKS": 20.0,
            "metric": "faceSkewness",
            "scale": 1.0,
        },
        "nonOrtho": {
            "type": "meshQualityKS",
            "source": "boxToCell",
            "min": [0.0, -1.0, -1.0],
            "max": [2.0, 1.0,  1.0],
            "coeffKS": 1.0,
            "metric": "nonOrthoAngle",
            "scale": 1.0,
        },
    },
    "adjEqnOption": {
    "gmresRelTol": 1.0e-6,
#"gmresRelTol": 1e-4,
     "pcFillLevel": 1, 
#          "pcFillLevel": 2, 
     "jacMatReOrdering": "rcm",
     "gmresMaxIters": 2000, "gmresRestart": 2000
     },
    "normalizeStates": {
        "U": U0,
        "p": U0 * U0 / 2.0,
        "nuTilda": nuTilda0 * 10.0,
        "phi": 1.0,
    },
    "checkMeshThreshold": {"maxAspectRatio": 500000.0, "maxNonOrth": 80, "maxSkewness": 25.0, "maxIncorrectlyOrientedFaces": 0,},
    "inputInfo": {
        "aero_vol_coords": {"type": "volCoord", "components": ["solver", "function"]},
        "inoutU": {
            "type": "patchVar",
            "varName": "U",
            "varType": "vector",
            "patches": ["inout"],
            "components": ["solver", "function"],
        },
    },
}

# Mesh deformation setup
meshOptions = {
    "gridFile": os.getcwd(),
    "fileType": "OpenFOAM",
    # point and normal for the symmetry plane
    "symmetryPlanes": [[[0, 0, 0], [0, 0, .1]], [[0, 0, .1], [0, 0, .1]]],
}


# Top class to setup the optimization problem
class Top(Multipoint):
    def setup(self):

        # create the builder to initialize the DASolvers
        dafoam_builder = DAFoamBuilder(daOptions, meshOptions, scenario="aerodynamic")
        dafoam_builder.initialize(self.comm)

        # add the design variable component to keep the top level design variables
        self.add_subsystem("dvs", om.IndepVarComp(), promotes=["*"])

        # add the mesh component
        self.add_subsystem("mesh", dafoam_builder.get_mesh_coordinate_subsystem())

        # add the geometry component (FFD)
        self.add_subsystem("geometry", OM_DVGEOCOMP(file="FFD/wing.xyz", type="ffd"))

        # custom nonlinear geometric constraint enforcing that the rear-element
        # axis keeps passing through an anchor point in the main element
        self.add_subsystem(
            "rear_axis_anchor_con",
            RearAxisAnchorConstraint(c_ref=REAR_AXIS_REF_CHORD_1),
        )
        self.add_subsystem(
            "main_ffd_no_cross_con",
            MainFfdNoCrossConstraint(initial_gaps=MAIN_FFD_GAPS_0, n_shape=2 * len(MAIN_FFD_GAPS_0) + 1),
        )
        self.add_subsystem("patch_velocity_to_u", PatchVelocityToU())
        self.add_subsystem("flow_aligned_aero", FlowAlignedAeroCoeffs())

        # add a scenario (flow condition) for optimization, we pass the builder
        # to the scenario to actually run the flow and adjoint
        self.mphys_add_scenario("scenario1", ScenarioAerodynamic(aero_builder=dafoam_builder))

        # need to manually connect the x_aero0 between the mesh and geometry components
        # here x_aero0 means the surface coordinates of structurally undeformed mesh
        self.connect("mesh.x_aero0", "geometry.x_aero_in")
        # need to manually connect the x_aero0 between the geometry component and the scenario1
        # scenario group
        self.connect("geometry.x_aero0", "scenario1.x_aero")
        self.connect("patch_velocity_to_u.inoutU", "scenario1.inoutU")
        self.connect("scenario1.aero_post.CD", "flow_aligned_aero.forceX")
        self.connect("scenario1.aero_post.CL", "flow_aligned_aero.forceY")

    def configure(self):

        # get the surface coordinates from the mesh component
        points = self.mesh.mphys_get_surface_mesh()

        # add pointset to the geometry component
        self.geometry.nom_add_discipline_coords("aero", points)

        # set the triangular points to the geometry component for geometric constraints
        tri_points = self.mesh.mphys_get_triangulated_surface()
        self.geometry.nom_setConstraintSurface(tri_points)

        # Add embedded pointsets used by the custom rear-axis/anchor constraint
        self.geometry.nom_addPointSet(ANCHOR_POINT_1, "anchor_profile1")
        self.geometry.nom_addPointSet(REAR_AXIS_POINT_A_1, "rear_axis_a_profile1")
        self.geometry.nom_addPointSet(REAR_AXIS_POINT_B_1, "rear_axis_b_profile1")

        idx3 = np.arange(3, dtype=int)

        self.scenario1.coupling.solver.add_dvgeo(self.geometry.DVGeo)

        self.connect("geometry.anchor_profile1", "rear_axis_anchor_con.anchor", src_indices=idx3)
        self.connect("geometry.rear_axis_a_profile1", "rear_axis_anchor_con.axis_a", src_indices=idx3)
        self.connect("geometry.rear_axis_b_profile1", "rear_axis_anchor_con.axis_b", src_indices=idx3)

        # Create reference axis for the twist variables
        for ii in [1]:#range(len(profiles)):
            leListFlap = np.loadtxt('LEconsProfile'+str(ii))#LEconsProfile1 is a text file with the position of the leading edge of the rear profile
            leListFlap = np.vstack((leListFlap,leListFlap))
            xFlap = leListFlap[:,0]
            yFlap = leListFlap[:,1]
            zFlap = [0, .1]
            cFlap = Curve(x=xFlap, y=yFlap, z=zFlap, k=2)
            # Note here we set raySize=5 to avoid the warning when having highly skewed FFDs
            # "ray might not have been longenough to intersect the nearest curve."
            self.geometry.nom_addRefAxis(name="Axis"+str(ii), curve=cFlap, axis="z", volumes=[ii], raySize=10)
            def translateVar(axis):
                def translateflap(val, geo):
                    C = geo.extractCoef(axis)
                    dx = val[0]
                    dy = val[1]
                    for i in range(len(C)):
                        C[i, 0] = C[i, 0] + dx
                    for i in range(len(C)):
                        C[i, 1] = C[i, 1] + dy
                    geo.restoreCoef(C, axis)
                return translateflap
            # add the global shape variable
            self.geometry.nom_addGlobalDV(dvName="translate"+str(ii), value=np.zeros(2), func=translateVar('Axis'+str(ii)))
            self.dvs.add_output("translate"+str(ii), val=np.zeros(2))
            self.connect("translate"+str(ii), "geometry.translate"+str(ii))

            def twistVar(axis):
                def twistflap(val, geo):
                    for i in range(2):
                        geo.rot_z[axis].coef[i] = -val[0]
                return twistflap
                
            self.geometry.nom_addGlobalDV(dvName="twist"+str(ii), value=[0.0], func=twistVar('Axis'+str(ii)))

            self.dvs.add_output("twist"+str(ii), val=np.array([0.0]))

            self.connect("twist"+str(ii), "geometry.twist"+str(ii))
        
        pts = []
        shapes=[[]]*len(profiles)
        
        # use the shape function to define shape variables for 2D airfoil
#        pts.append(self.geometry.DVGeo.getLocalIndex(0))
        dir_x = np.array([1.0, 0.0, 0.0])
        dir_y = np.array([0.0, 1.0, 0.0])
        
#####         setup the symmetry for forward foil
        pts0=self.geometry.DVGeo.getLocalIndex(0)
        shapes0 = []
        for i in range(1,int(pts0.shape[0]/2)):
            for j in range(pts0.shape[1]):
                # k=0 and k=1 move together to ensure symmetry
#                shapes0.append({pts0[i, j, 0]: dir_x, pts0[-i-1, j, 0]: -dir_x, pts0[i, j, 1]: dir_x, pts0[-i-1, j, 1]: -dir_x})
                shapes0.append({pts0[i, j, 0]: dir_y, pts0[-i-1, j, 0]: dir_y, pts0[i, j, 1]: dir_y, pts0[-i-1, j, 1]: dir_y})
#            shapes0.append({pts0[i, 0, 0]: dir_y, pts0[-i-1, 0, 0]: dir_y, pts0[i, 0, 1]: dir_y, pts0[-i-1, 0, 1]: dir_y, pts0[i, 1, 0]: dir_y, pts0[-i-1, 1, 0]: dir_y, pts0[i, 1, 1]: dir_y, pts0[-i-1, 1, 1]: dir_y})
        ############################
        ##### center
#        for j in range(pts0.shape[1]):
#            shapes0.append({pts0[int(pts0.shape[0]/2), j, 0]: dir_y, pts0[int(pts0.shape[0]/2), j, 1]: dir_y})
        
        
        ############################
        ##### LE TE
        shapes0.append({pts0[0, 0, 0]: dir_x, pts0[-1, 0, 0]: -dir_x, pts0[0, 0, 1]: dir_x, pts0[-1, 0, 1]: -dir_x, pts0[0, 1, 0]: -dir_x, pts0[-1, 1, 0]: dir_x, pts0[0, 1, 1]: -dir_x, pts0[-1, 1, 1]: dir_x})
                
#        pts1=self.geometry.DVGeo.getLocalIndex(1)
#        shapes1 = []
#        for i in range(1,pts1.shape[0]-1):
##            for j in range(pts1.shape[1]):
#                # k=0 and k=1 move together to ensure symmetry
##                shapes1.append({pts1[i, j, 0]: dir_x, pts1[i, j, 1]: dir_x})
#                shapes1.append({pts1[i, 0, 0]: dir_y, pts1[i, 0, 1]: dir_y, pts1[i, 1, 0]: dir_y, pts1[i, 1, 1]: dir_y})
#        
#        print(shapes0)
#        print(shapes1)
        
        self.geometry.nom_addShapeFunctionDV(dvName="shape0", shapes=shapes0)
        self.dvs.add_output("shape0", val=np.array([0] * len(shapes0)))
        self.connect("shape0", "geometry.shape0")
        self.connect("shape0", "main_ffd_no_cross_con.shape0")
        
#        self.geometry.nom_addShapeFunctionDV(dvName="shape1", shapes=shapes1)
#        self.dvs.add_output("shape1", val=np.array([0] * len(shapes1)))
#        self.connect("shape1", "geometry.shape1")
        
        self.dvs.add_output("patchV", val=np.array([U0, aoa0]))
        self.connect("patchV", "patch_velocity_to_u.patchV")
        self.connect("patchV", "flow_aligned_aero.patchV")

    ##         setup the thickness constraints
        leList=[]
        teList=[]
        for ii in [0]:
#            leList.append(np.loadtxt('LEconsProfile'+str(ii)))
#            leList[ii] = np.vstack((leList[ii],leList[ii]))
#            leList[ii][0,-1]=1e-4
#            leList[ii][1,-1]=.1-1e-4
#            teList.append(np.loadtxt('TEconsProfile'+str(ii)))
#            teList[ii] = np.vstack((teList[ii],teList[ii]))
#            teList[ii][0,-1]=1e-4
#            teList[ii][1,-1]=.1-1e-4
#            self.geometry.nom_addThicknessConstraints2D("thickcon"+str(ii), leList[ii], teList[ii], nSpan=2, nChord=10)
            leList=np.loadtxt('thicknessCons'+str(ii))
            leList[:,-1]=1e-4
            teList=np.loadtxt('thicknessCons'+str(ii))
            teList[:,-1]=.1-1e-4
            self.geometry.nom_addThicknessConstraints2D("thickcon"+str(ii), leList, teList, nSpan=8, nChord=2, scaled=False)
            leListCenter=np.loadtxt('thicknessConsCenter'+str(ii))
            leListCenter[:,-1]=1e-4
            teListCenter=np.loadtxt('thicknessConsCenter'+str(ii))
            teListCenter[:,-1]=.1-1e-4
            self.geometry.nom_addThicknessConstraints2D("thickconCenter"+str(ii), leListCenter, teListCenter, nSpan=2, nChord=2, scaled=False)
                            ###         setup the volume constraints
#            self.geometry.nom_addVolumeConstraint("volcon"+str(ii), leList[ii], teList[ii], nSpan=2, nChord=10)
#            self.geometry.nom_addCurvatureConstraint1D("curvature1",start=[0.1, 0, 0.05],end=[0.9, 0, 0.05],nPts=20,axis=[0, 1, 0],curvatureType="mean",scaled=False,)
########################

        # define the design variables to the top level
#        for ii in range(len(profiles)):
#            self.add_design_var("shape"+str(ii), lower=-.05, upper=.05, scaler=1)
#            self.add_constraint("geometry.thickcon"+str(ii), lower=1, upper=1, scaler=1.0)
#            self.add_constraint("geometry.linearcon"+str(ii), equals=0.0, scaler=1.0, linear=True)
#            self.add_constraint("geometry.linearcon2"+str(ii), equals=0.0, scaler=1.0, linear=True)

        self.add_design_var("shape0", lower=-.05, upper=.05, scaler=10)
#        self.add_constraint("geometry.thickcon0", lower=.8, upper=2., scaler=1)### Relative
        self.add_constraint("geometry.thickcon0", lower=MAIN_THICKNESS_MIN, upper=MAIN_THICKNESS_MAX, scaler=1)### Absolute
        self.add_constraint("geometry.thickconCenter0", lower=MAIN_CENTER_THICKNESS_MIN, upper=1, scaler=1)
#        self.add_constraint("geometry.thickcon0", equals=1., scaler=1)
        self.add_constraint("rear_axis_anchor_con.rearAxisThroughAnchor", lower=-2e-3, upper=2e-3, scaler=10.0)
        self.add_constraint("main_ffd_no_cross_con.gap", lower=MAIN_FFD_MIN_GAP_0, scaler=10.0)
        self.add_constraint(
            "main_ffd_no_cross_con.tipShear",
            lower=-MAIN_FFD_MAX_TIP_SHEAR_0,
            upper=MAIN_FFD_MAX_TIP_SHEAR_0,
            scaler=10.0,
        )
        self.add_design_var("translate1", lower=[-0.05, -0.05], upper=[0.05, 0.05], scaler=10)
        self.add_design_var("twist1", lower=-3.0, upper=3.0, scaler=0.2)
        
        # here we fix the U0 magnitude and allows the aoa to change
        self.add_design_var("patchV", lower=[U0, 0.0], upper=[U0, 10.0], scaler=0.1)

        # add objective and constraints to the top level
#        self.add_objective("scenario1.aero_post.CL", scaler=-1.0)
        self.add_objective("flow_aligned_aero.CD", scaler=1.0)
        self.add_constraint("flow_aligned_aero.CL", equals=CL_target, scaler=1.0)
#        self.add_constraint("scenario1.aero_post.CL", lower=CL_target, scaler=1.0)
#        self.add_constraint("scenario1.aero_post.CD", upper=10, scaler=1.0)
#        self.add_constraint("scenario1.aero_post.skewness", upper=6.0, scaler=1.0)
        self.add_constraint("scenario1.aero_post.nonOrtho", upper=70.0, scaler=0.01)
#        self.add_constraint("geometry.curvature1", lower=0.0, upper=0.1, scaler=10.0)


# OpenMDAO setup
prob = om.Problem()
prob.model = Top()
prob.setup(mode="rev")
om.n2(prob, show_browser=False, outfile="mphys.html")

# initialize the optimization function
optFuncs = OptFuncs(daOptions, prob)

# use pyoptsparse to setup optimization
prob.driver = om.pyOptSparseDriver()
prob.driver.options["optimizer"] = args.optimizer
# options for optimizers
#if args.optimizer == "SNOPT":
#    prob.driver.opt_settings = {
#        "Major feasibility tolerance": 1.0e-5,
#        "Major optimality tolerance": 1.0e-5,
#        "Minor feasibility tolerance": 1.0e-5,
#        "Verify level": -1,
#        "Function precision": 1.0e-5,
#        "Major iterations limit": 3,
#        "Nonderivative linesearch": None,
#        "Print file": "opt_SNOPT_print.txt",
#        "Summary file": "opt_SNOPT_summary.txt",
#    }
if args.optimizer == "IPOPT":
    prob.driver.opt_settings = {
    ############DEBUG
    # much looser final convergence
#    "tol": 1e-2,
#    "constr_viol_tol": 1e-3,
#    "dual_inf_tol": 1e-1,
#    "compl_inf_tol": 1e-2,

#    # stop early once things look roughly OK
#    "acceptable_tol": 5e-2,
#    "acceptable_constr_viol_tol": 5e-2,
#    "acceptable_dual_inf_tol": 1e1,
#    "acceptable_compl_inf_tol": 5e-2,
#    "acceptable_obj_change_tol": 1e-2,
#    "acceptable_iter": 2,

#    # keep optimizer cheap
#    "limited_memory_max_history": 5,
#    "mu_strategy": "adaptive",
#    "nlp_scaling_method": "none",

#    # optional but useful for debug
#    "max_iter": 50,

#    # less terminal spam
#    "print_level": 4,
#    "print_info_string": "yes",
#    "output_file": "opt_IPOPT_debug.txt",
    
    ######### PROD
        "max_iter": 50,#100,# for cl opt 3
        "tol": 1.0e-4,
        "constr_viol_tol": 1e-4,
        "dual_inf_tol": 1e-3,
        "compl_inf_tol": 1e-4,
        "output_file": "opt_IPOPT.txt",
        "mu_strategy": "adaptive",
        "limited_memory_max_history": 10,
        "nlp_scaling_method": "none",
        "alpha_for_y": "full",
        "recalc_y": "yes",
  # acceptable early stop (for "Solved To Acceptable Level")
  "acceptable_tol": 5e-3,
  "acceptable_constr_viol_tol": 5e-3,
  "acceptable_dual_inf_tol": 1e2,
  "acceptable_compl_inf_tol": 5e-3,
  # helpful if you use quasi-Newton / limited-memory Hessian:
  "acceptable_obj_change_tol": 1e-3,
  # key change vs your run:
  "acceptable_iter": 5,      # require 5 successive acceptable iterates
        "print_info_string": "yes",
	"print_level": 7,
    }
#elif args.optimizer == "SLSQP":
#    prob.driver.opt_settings = {
#        "ACC": 1.0e-5,
#        "MAXIT": 100,
#        "IFILE": "opt_SLSQP.txt",
#    }
else:
    print("optimizer arg not valid!")
    exit(1)

prob.driver.options["debug_print"] = ["nl_cons", "objs", "desvars"]
prob.driver.options["print_opt_prob"] = True
prob.driver.hist_file = "OptView.hst"

if args.task == "run_driver":
    # Start IPOPT near the target lift using a finite-difference AoA update.
    optFuncs.findFeasibleDesign(
        ["flow_aligned_aero.CL"],
        ["patchV"],
        targets=[CL_target],
        designVarsComp=[1],
        epsFD=[0.1],
        maxIter=4,
        maxNewtonStep=[0.5],
    )
    # run the optimization
    prob.run_driver()
    reconstruct_latest_for_post()
    prob.model.geometry.DVGeo.writeTecplot("deformedFFD.dat")
    prob.model.geometry.DVGeo.writePlot3d("deformedFFD.xyz")
    # write the optimal design variable values to disk
    OptDesignVars = {var: val.tolist() for var, val in prob.model.geometry.DVGeo.getValues().items()}
    with open('OptDesignVars.json', 'w') as f:
        json.dump(OptDesignVars, f, indent=4)
elif args.task == "run_model":
    # just run the primal once
    prob.run_model()
elif args.task == "compute_totals":
    # just run the primal and adjoint once
    prob.run_model()
    totals = prob.compute_totals()
    if MPI.COMM_WORLD.rank == 0:
        print(totals)
elif args.task == "check_totals":
    # verify the total derivatives against the finite-difference
    prob.run_model()
    prob.check_totals(compact_print=False, step=1e-3, form="central", step_calc="abs")
else:
    print("task arg not found!")
    exit(1)
