"""ParaView: snappy reference vs Mantle (Oct 5 geometry), stacked, linked cameras, one tab per zone.

Open with:  paraview --script=studies/cfd_validity/view_snappy_mantle.py
Meshes and 14.82 deg DAFoam solutions from results/fields (fetched by hand from jony3).
"""
import json
import os

from paraview.simple import *



def study_directory():
    """The ParaView GUI does not define __file__ for --script: read the path from the command line."""
    if "__file__" in globals():
        return os.path.dirname(os.path.abspath(__file__))
    with open("/proc/self/cmdline") as stream:
        for argument in stream.read().split("\0"):
            if argument.startswith("--script="):
                return os.path.dirname(os.path.abspath(argument[len("--script="):]))
    raise RuntimeError("set MESH_STUDY to the study directory")


HERE = os.environ.get("MESH_STUDY") or study_directory()
RUNS = os.path.join(HERE, "results", "fields")
MESHES = [("yp_snappy_o0_aref", "snappy reference 5 oct., 17 096 cellules, CL 3,395"),
          ("yp_mantle_aref", "Mantle, 16 842 cellules, CL 2,906 (plafond 8000 it.)")]
# name, centre, half height of each view (m)
ZONES = [("Ensemble", (0.52, -0.04), 0.16), ("Fente", (0.79, -0.025), 0.035),
         ("BA principal", (0.02, 0.0), 0.025), ("BF volet", (1.052, -0.176), 0.012),
         ("Champ lointain", (2.0, 0.0), 6.5)]

slices = {}
for key, _ in MESHES:
    reader = OpenFOAMReader(registrationName=key, FileName=os.path.join(RUNS, key, "case.foam"))
    reader.MeshRegions = ["internalMesh"]
    reader.CellArrays = ["U", "p", "nut"]
    reader.UpdatePipelineInformation()
    times = reader.TimestepValues
    last = max(times) if hasattr(times, "__len__") and len(times) else times
    cut = Slice(registrationName=key + "_coupe", Input=reader)
    cut.SliceType.Normal = [0, 0, 1]
    cut.SliceType.Origin = [0, 0, 0.05]
    cut.Triangulatetheslice = 0
    slices[key] = cut

for view in GetViews():
    Delete(view)
for layout in list(GetLayouts().values()):
    RemoveLayout(layout)

first = None
for zone, centre, scale in ZONES:
    layout = CreateLayout(zone)
    views = []
    cell = 0
    for index, (key, label) in enumerate(MESHES):
        view = CreateView("RenderView")
        view.UseColorPaletteForBackground = 0
        view.Background = [1, 1, 1]
        view.OrientationAxesVisibility = 0
        if index < len(MESHES) - 1:
            layout.SplitVertical(cell, 1.0 / (len(MESHES) - index))
            AssignViewToLayout(view=view, layout=layout, hint=2 * cell + 1)
            cell = 2 * cell + 2
        else:
            AssignViewToLayout(view=view, layout=layout, hint=cell)
        display = Show(slices[key], view)
        display.SetRepresentationType("Surface With Edges")
        ColorBy(display, ("POINTS", None))
        display.AmbientColor = display.DiffuseColor = [0.86, 0.90, 0.96]
        display.EdgeColor = [0.05, 0.05, 0.15]
        text = Text(registrationName=f"{zone}_{key}", Text=f"{label} - {zone}")
        note = Show(text, view)
        note.Color = [0, 0, 0]
        note.FontSize = 10
        Render(view)
        view.InteractionMode = "2D"
        view.CameraParallelProjection = 1
        view.CameraPosition = [centre[0], centre[1], 20]
        view.CameraFocalPoint = [centre[0], centre[1], 0]
        view.CameraViewUp = [0, 1, 0]
        view.CameraParallelScale = scale
        views.append(view)
    for k in range(1, len(views)):
        AddCameraLink(views[0], views[k], f"{zone}_{k}")
    if first is None:
        first = views[0]
for layout in list(GetLayouts().values()):
    if not GetViewsInLayout(layout):
        RemoveLayout(layout)  # the empty default tab of the GUI
SetActiveView(first)

AnimationScene1 = GetAnimationScene()
AnimationScene1.UpdateAnimationUsingDataTimeSteps()
AnimationScene1.AnimationTime = AnimationScene1.EndTime
RenderAllViews()
