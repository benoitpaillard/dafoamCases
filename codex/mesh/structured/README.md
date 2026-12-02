# Two-zone body-fitted O-grid mesh tool

This tool creates an isolated two-element OpenFOAM case from `cad/main.dat`
and `cad/flap.dat`. It never modifies the production `constant/polyMesh`.

The near-wall topology contains exactly two continuous periodic structured
zones:

- one O-grid around the complete main-element surface;
- one O-grid around the complete flap surface.

Each O-grid has fixed circumferential indexing, 22 wall-normal layers, and a
geometrically expanded first cell. The two non-intersecting outer rings are
used verbatim as holes in the outer-core mesh. The merge step reuses the exact
outer-ring node IDs, producing conformal interfaces without AMI or overset
connectivity. The core is deliberately labelled as unstructured: it is not
reported as hundreds or thousands of fictitious C/O-grid blocks. The 2-D
structured quadrilaterals and core triangles are extruded to hexahedra and
prisms, respectively.

An experimental all-quadrilateral core can be requested with:

```bash
STRUCTURED_CORE_MODE=full_quad ./legacy/launch_structured_mesh_trial.sh
```

This produces only quadrilaterals in 2-D and only hexahedra after extrusion.
It remains an unstructured quadrilateral core around the two genuinely
structured O-grid zones; it is intentionally not mislabelled as a globally
block-structured grid.

Before OpenFOAM import, the generator rejects folded structured cells,
self-intersecting outer rings, insufficient slot clearance, missing interface
nodes, and hanging interface edges. The final quality gate checks boundary
types, exact structured-zone and cell counts, conformity, positive volume,
aspect ratio, non-orthogonality, and skewness. `checkMesh -allGeometry` reports
the expected high-aspect and determinant warnings for a one-cell-span 2-D
mesh; these are evaluated against explicit limits rather than treated as an
unqualified pass.

Launch an isolated mesh trial:

```bash
./legacy/launch_structured_mesh_trial.sh
./legacy/status_structured_mesh_trial.sh
```

Each immutable run is stored under `structured_mesh/runs/<UTC timestamp>/case`.
Important artifacts are:

- `body_fitted_core.geo` and `body_fitted_core.msh`: outer-core geometry/mesh;
- `body_fitted_ogrids.npz`: exact arrays for both structured zones;
- `two_element_body_fitted_2d.msh`: merged conformal 2-D mesh;
- `two_element_structured.msh`: one-cell-span OpenFOAM import mesh;
- `generator_metadata.json`: two-zone topology and spacing proof;
- `body_fitted_merge_metadata.json`: conformity and cell-count proof;
- `mesh_summary.json`: OpenFOAM and topology validation;
- `mesh_preview.png`: full-domain, airfoil, and slot views.

Resolution, wall spacing, core sizing, and quality limits are in
`mesh/structured/config.json`. Gmsh uses one thread by default for repeatable
controlled regrids.

After a mesh trial passes, validate its high-lift branch:

```bash
./legacy/launch_structured_primal.sh
./legacy/status_structured_primal.sh
```
