import os, subprocess,glob,numpy,re,gzip

HOST_UID = os.getuid()
HOST_GID = os.getgid()

SUCCESS_MARKERS = ("Solved To Acceptable Level", "Solve Succeeded", "Optimal Solution Found")
FLOAT_RE = r"[-+]?(\d+(\.\d*)?|\.\d+)([eE][-+]?\d+)?"

def read_log(log_file):
	try:
		return open(log_file, errors="ignore").read()
	except FileNotFoundError:
		return ""

def run_succeeded(log_text):
	return any(marker in log_text for marker in SUCCESS_MARKERS)

def latest_mesh_ok(log_text):
	start = log_text.rfind("Checking mesh quality")
	if start < 0:
		return False
	block = log_text[start:]
	end = block.find("Nonlinear constraints")
	if end >= 0:
		block = block[:end]
	return "Mesh OK." in block and "Failed " not in block

def has_finite_aero(log_text):
	vals = {}
	for key, val, *_ in re.findall(r"^(CL|CD):\s*("+FLOAT_RE+r")\b", log_text, re.MULTILINE):
		vals[key] = float(val)
	return all(key in vals and numpy.isfinite(vals[key]) for key in ("CL", "CD"))

def usable_candidate(log_text):
	return latest_mesh_ok(log_text) and has_finite_aero(log_text)

def latest_time():
	times = subprocess.getoutput('foamListTimes').split()
	return times[-1] if times else None

def _mesh_text(path):
	if path.endswith(".gz"):
		return gzip.open(path, "rt", errors="ignore").read()
	return open(path, errors="ignore").read()

def _mesh_points(time_name):
	for path in [time_name+"/polyMesh/points.gz", time_name+"/polyMesh/points", "constant/polyMesh/points.gz", "constant/polyMesh/points"]:
		if os.path.isfile(path):
			return numpy.array(
				[tuple(map(float, match.groups())) for match in re.finditer(r"\(([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\)", _mesh_text(path))]
			)
	raise FileNotFoundError("No polyMesh points found for time "+time_name)

def _mesh_faces():
	text = _mesh_text("constant/polyMesh/faces.gz" if os.path.isfile("constant/polyMesh/faces.gz") else "constant/polyMesh/faces")
	faces = []
	for match in re.finditer(r"(\d+)\(([^()]*)\)", text):
		face = [int(val) for val in match.group(2).split()]
		if len(face) == int(match.group(1)):
			faces.append(face)
	return faces

def _mesh_boundary():
	lines = _mesh_text("constant/polyMesh/boundary").splitlines()
	patches = {}
	for i, line in enumerate(lines):
		name = line.strip()
		if not name.startswith("profile"):
			continue
		block = "\n".join(lines[i:i+20])
		n_faces = re.search(r"nFaces\s+(\d+)\s*;", block)
		start_face = re.search(r"startFace\s+(\d+)\s*;", block)
		if n_faces and start_face:
			patches[name] = (int(start_face.group(1)), int(n_faces.group(1)))
	return patches

def _facet_normal(a, b, c):
	normal = numpy.cross(b-a, c-a)
	norm = numpy.linalg.norm(normal)
	if norm > 0:
		normal /= norm
	return normal

def write_moved_patch_stl(time_name, patch_names, out_file):
	points = _mesh_points(time_name)
	faces = _mesh_faces()
	boundary = _mesh_boundary()
	with open(out_file, "w") as f:
		f.write("solid movedPatch\n")
		for patch_name in patch_names:
			start, n_faces = boundary[patch_name]
			for face in faces[start:start+n_faces]:
				for i in range(1, len(face)-1):
					tri = [points[face[0]], points[face[i]], points[face[i+1]]]
					normal = _facet_normal(tri[0], tri[1], tri[2])
					f.write("  facet normal %.16g %.16g %.16g\n" % tuple(normal))
					f.write("    outer loop\n")
					for point in tri:
						f.write("      vertex %.16g %.16g %.16g\n" % tuple(point))
					f.write("    endloop\n")
					f.write("  endfacet\n")
		f.write("endsolid movedPatch\n")

def main():
	for jj in [1.,1.5]:#numpy.arange(1.1,1.3,0.1):#numpy.arange(.5,3,.25):

		os.system("sed -i 's/^mainJibRatio=.*/mainJibRatio="+str(jj)+"/' multiProfile.py")

		os.system("./Allclean.sh; rm -rf deformedFFDs* *.stl iter*;~/FreeCAD*.AppImage -c multiProfile.py; python3 ffdRead.py; python3 prePro.py")

		os.system('rm -rf results;mkdir results')

	#	Cls=numpy.unique(list(numpy.arange(2.5,2.7,0.1))+list(numpy.arange(2.7,2.9,0.05))+list(numpy.arange(2.9,3.1,0.025))+list(numpy.arange(3.1,3.5,0.01)))
		Cl=2.7
		nFail=0
		for ii in range(50):

			os.system("sed -i 's/^CL_target =.*/CL_target = "+str(Cl)+"/' runScript_anyElements.py")

			log_file='logOpt'+str(ii)+'.txt'
			os.system("docker run --rm -u root --mount \"type=bind,src=$(pwd),target=/home/dafoamuser/mount\" -w /home/dafoamuser/mount dafoam/opt-packages:latest bash -c 'chmod o+rx /home/dafoamuser && setpriv --reuid="+str(HOST_UID)+" --regid="+str(HOST_GID)+" --clear-groups env HOME=/home/dafoamuser/mount bash -c \". /home/dafoamuser/dafoam/loadDAFoam.sh && mpirun -np 32 /home/dafoamuser/dafoam/packages/miniconda3/bin/python runScript_anyElements.py 2>&1 | tee "+log_file+"\"'")
			log_text=read_log(log_file)
			candidate_ok=usable_candidate(log_text)
			if run_succeeded(log_text) and candidate_ok:
				Cl+=0.1
				nFail=0
			else:
				nFail+=1

			if nFail>5:
				break
			elif not candidate_ok:
				print("No usable candidate in "+log_file+"; stopping this ratio before remeshing.")
				break
			else:
				os.system('reconstructParMesh -latestTime')
				os.system('reconstructPar -latestTime')

				tiime=latest_time()### this is only here because surfaceMeshExtract -latestTime does not output latest time
				if tiime is None:
					print("No reconstructed time in "+log_file+"; stopping this ratio before remeshing.")
					break
				write_moved_patch_stl(tiime, ["profile0", "profile1"], "mep_"+tiime+".stl")
				write_moved_patch_stl(tiime, ["profile0"], "profile0_"+tiime+".stl")
				write_moved_patch_stl(tiime, ["profile1"], "profile1_"+tiime+".stl")
				if not all(os.path.isfile(f) for f in ['mep_'+tiime+'.stl','profile0_'+tiime+'.stl','profile1_'+tiime+'.stl']):
					print("Missing extracted STL for "+log_file+"; stopping this ratio before remeshing.")
					break

				os.system('cp mep_'+tiime+'.stl results/mep'+str(ii)+'.stl')
				os.system('cp profile0_'+tiime+'.stl results/profile0'+str(ii)+'.stl')
				os.system('cp profile1_'+tiime+'.stl results/profile1'+str(ii)+'.stl')
				os.system('cp deformedFFD.dat results/deformedFFD'+str(ii)+'.dat')
				os.system('cp OptDesignVars.json results/OptDesignVars'+str(ii)+'.json')

				os.system("rm -rf iter"+str(ii)+";mkdir iter"+str(ii)+";mv deformedFFDs* center0 TEconsProfile0 thicknessCons0 LEconsProfile1 TEconsProfile1 mep* profile0* profile1* opt_IPOPT.txt 0 0.0* {1..9}* logOpt"+str(ii)+".txt iter"+str(ii)+";cp -r constant system paraview.foam FFD iter"+str(ii))

				os.system("cp iter"+str(ii)+"/mep_"+tiime+".stl mep.stl")
				os.system("cp iter"+str(ii)+"/profile0_"+tiime+".stl profile0.stl")
				os.system("cp iter"+str(ii)+"/profile1_"+tiime+".stl profile1.stl")

				os.system("./Allclean.sh; python3 ffdRead.py; python3 prePro.py; mv deformedFFD.xyz FFD/wing.xyz")

		os.system("rm -rf ratio"+str(jj)+"; mkdir ratio"+str(jj)+";mv iter* results ratio"+str(jj))


if __name__ == "__main__":
	main()
