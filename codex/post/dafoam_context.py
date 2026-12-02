#!/usr/bin/env python3
"""Restore each scenario's DAFoam solver inputs before its reverse-mode Jacobian products.

Both MPhys scenarios (high lift and the stall probe at alpha - 1 deg) share one DAFoam solver. DAFoam's
``calcJacTVecProduct`` assigns only the input it differentiates; every other input (the ``patchV`` flow
angle that also sets the force directions, the volume coordinates) keeps whatever value was assigned
last. The T08 adjoint log shows each CL right-hand side computed before that scenario's own
``d[CL]/d[patchV]`` product, i.e. in the other scenario's angle (November 11, 2026 chain check: dCL/dW
changes by 1.0% between the two contexts).

``install`` wraps ``DAFoamFunctions.compute_jacvec_product``, ``DAFoamSolver.apply_linear`` and
``DAFoamSolver.solve_linear`` so that each first assigns its own scenario's solver inputs (and, for the
linear solve, its states). The wrapped originals stay reachable through ``__wrapped__``.
"""

from __future__ import annotations

import functools

import numpy as np

MARKER = "_restores_scenario_inputs"
ZERO_SEED = 1.0e-12


def solver_input_names(solver):
    """Inputs that DAFoam assigns through ``set_solver_input`` (the solver component's inputs)."""
    return [name for name, info in solver.getOption("inputInfo").items() if "solver" in info["components"]]


def assign_inputs(solver, inputs):
    """Assign this scenario's solver inputs when the component has all of them; return whether it did."""
    names = solver_input_names(solver)
    if not all(name in inputs for name in names):
        return False
    solver.set_solver_input({name: np.ascontiguousarray(inputs[name]) for name in names})
    return True


def _mark(wrapper):
    setattr(wrapper, MARKER, True)
    return wrapper


def wrap_function_products(original):
    @functools.wraps(original)
    def compute_jacvec_product(self, inputs, d_inputs, d_outputs, mode):
        if mode == "rev" and any(np.any(np.abs(np.asarray(d_outputs[name])) >= ZERO_SEED) for name in d_outputs):
            assign_inputs(self.DASolver, inputs)
        return original(self, inputs, d_inputs, d_outputs, mode)
    return _mark(compute_jacvec_product)


def wrap_apply_linear(original):
    @functools.wraps(original)
    def apply_linear(self, inputs, outputs, d_inputs, d_outputs, d_residuals, mode):
        if mode == "rev":
            assign_inputs(self.DASolver, inputs)
        return original(self, inputs, outputs, d_inputs, d_outputs, d_residuals, mode)
    return _mark(apply_linear)


def wrap_solve_linear(original):
    @functools.wraps(original)
    def solve_linear(self, d_outputs, d_residuals, mode):
        if mode == "rev":
            # The matrix-free adjoint operator differentiates the residual at the solver's current inputs and
            # states; make them this scenario's (its nonlinear input/output vectors).
            if assign_inputs(self.DASolver, self._inputs):
                self.DASolver.setStates(np.ascontiguousarray(self._outputs[self.stateName]))
        return original(self, d_outputs, d_residuals, mode)
    return _mark(solve_linear)


def install(functions_class, solver_class) -> bool:
    """Wrap the three methods once; return True if anything was wrapped now."""
    changed = False
    for cls, name, wrapper in ((functions_class, "compute_jacvec_product", wrap_function_products),
                               (solver_class, "apply_linear", wrap_apply_linear),
                               (solver_class, "solve_linear", wrap_solve_linear)):
        current = getattr(cls, name)
        if not getattr(current, MARKER, False):
            setattr(cls, name, wrapper(current))
            changed = True
    return changed
