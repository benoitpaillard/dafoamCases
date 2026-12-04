"""pvpython: velocity + mesh renders of the suction side, snappy vs Mantle.

Usage: pvpython render_extrados.py <fields_dir> <out_dir>
Each case dir holds case.foam and one solution time. Writes <case>_<view>.png.
"""
import math
import sys
from pathlib import Path

from paraview.simple import (Calculator, CellDatatoPointData, ColorBy, Contour, Slice, Transform, GetActiveViewOrCreate,
                             GetColorTransferFunction, Hide, OpenFOAMReader, Render, SaveScreenshot, Show,
                             UpdatePipeline)

fields, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
CASES = {"yp_snappy_o0_aref": 14.822860841358523, "yp_mantle_aref": 14.822860841358523,
         "yp_snappy_p1_aref": 14.822860841358523, "yp_mantle_a13": 13.0, "yp_snappy_o0_a13": 13.0}
VIEWS = {  # name: (centre x, centre y, parallel scale = half height, edges)
    "aft": (0.80, -0.01, 0.13, False),
    "aft_mesh": (0.80, -0.01, 0.13, True),
    "main_wall": (0.601, 0.071, 0.010, True),
    "flap_wall": (0.902, -0.055, 0.010, True),
}

view = GetActiveViewOrCreate("RenderView")
view.ViewSize = [1600, 900]
view.OrientationAxesVisibility = 0
view.Background = [1, 1, 1]
try:
    view.UseColorPaletteForBackground = 0
except AttributeError:
    pass
view.CameraParallelProjection = 1

for name, aoa in CASES.items():
    foam = fields / name / "case.foam"
    if not foam.is_file():
        continue
    r = OpenFOAMReader(FileName=str(foam))
    r.MeshRegions = ["internalMesh"]
    r.SkipZeroTime = 0
    r.CellArrays = ["U"]
    r.UpdatePipelineInformation()
    times = list(r.TimestepValues) if r.TimestepValues else [0.0]
    t = max(times) if isinstance(times, list) else times
    a = math.radians(aoa)
    calc = Calculator(Input=r, AttributeType="Cell Data", ResultArrayName="Uflow",
                      Function=f"U_X*{math.cos(a)}+U_Y*{math.sin(a)}")
    sl = Slice(Input=calc)
    sl.SliceType = "Plane"
    sl.SliceType.Origin = [0.0, 0.0, 0.05]
    sl.SliceType.Normal = [0.0, 0.0, 1.0]
    try:
        sl.Triangulatetheslice = 0
    except AttributeError:
        pass
    pts = CellDatatoPointData(Input=sl)
    cont = Contour(Input=pts, ContourBy=["POINTS", "Uflow"], Isosurfaces=[0.0])
    lift = Transform(Input=cont)
    lift.Transform.Translate = [0.0, 0.0, 0.01]
    UpdatePipeline(time=t, proxy=lift)
    view.ViewTime = t
    disp = Show(sl, view)
    disp.Ambient, disp.Diffuse = 1.0, 0.0
    ColorBy(disp, ("CELLS", "U", "Magnitude"))
    lut = GetColorTransferFunction("U")
    lut.ApplyPreset("Blues", True)
    lut.RescaleTransferFunction(0.0, 110.0)
    lut.AutomaticRescaleRangeMode = "Never"
    disp.SetScalarBarVisibility(view, False)
    cdisp = Show(lift, view)
    cdisp.ColorArrayName = [None, '']
    cdisp.AmbientColor = cdisp.DiffuseColor = [0.93, 0.27, 0.28]
    cdisp.LineWidth = 3.0
    for vname, (cx, cy, scale, edges) in VIEWS.items():
        disp.SetRepresentationType("Surface With Edges" if edges else "Surface")
        disp.EdgeColor = [0.25, 0.25, 0.25]
        view.CameraPosition = [cx, cy, 10.0]
        view.CameraFocalPoint = [cx, cy, 0.05]
        view.CameraViewUp = [0, 1, 0]
        view.CameraParallelScale = scale
        Render(view)
        view.CameraPosition = [cx, cy, 10.0]
        view.CameraFocalPoint = [cx, cy, 0.05]
        view.CameraParallelScale = scale
        Render(view)
        SaveScreenshot(str(out / f"{name}_{vname}.png"), view, ImageResolution=[1600, 900])
    Hide(sl, view)
    Hide(lift, view)
print("done")
