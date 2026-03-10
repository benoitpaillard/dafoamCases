import os,numpy,glob
from stl import mesh

os.system("surfaceMeshExtract -patches 'profile0' profile0.stl")
# Using an existing stl file:
mesh0 = mesh.Mesh.from_file('profile0.stl')

os.system("csplit -z deformedFFD.dat /Zone/ '{*}'")

nElements=len(glob.glob('profile*.stl'))

for ii in range(nElements):
	box=numpy.loadtxt('xx0'+str(int(ii*2+1)),skiprows=2)
	box=box[:int(len(box)/2)]

	boxExtrados=box[:int(len(box)/2)]
	boxIntrados=box[int(len(box)/2):]

	weightTip=0.9

	boxTEx=weightTip*(boxExtrados[0,0]+boxIntrados[0,0])/2 +(1-weightTip)*(boxExtrados[1,0]+boxIntrados[1,0])/2
	boxTEy=weightTip*(boxExtrados[0,1]+boxIntrados[0,1])/2 +(1-weightTip)*(boxExtrados[1,1]+boxIntrados[1,1])/2

	boxLEx=weightTip*(boxExtrados[-1,0]+boxIntrados[-1,0])/2+(1-weightTip)*(boxExtrados[-2,0]+boxIntrados[-2,0])/2
	boxLEy=weightTip*(boxExtrados[-1,1]+boxIntrados[-1,1])/2+(1-weightTip)*(boxExtrados[-2,1]+boxIntrados[-2,1])/2

	numpy.savetxt('LEconsProfile'+str(ii),[boxLEx,boxLEy,0])
	numpy.savetxt('TEconsProfile'+str(ii),[boxTEx,boxTEy,0])
	
##debug

test=numpy.array([numpy.mean([x for x in mesh0.v0 if x[0]>xx and x[0]<xx+.01], axis=0) for xx in [1e-3,0.1,0.2,0.3,0.4,0.5]])

numpy.savetxt('LEconsProfile0',test)#[1e-2,1e-2,0])

#point1=numpy.mean([x for x in mesh0.v0 if x[0]>0.4 and x[0]<.41], axis=0)
#point0=numpy.mean([x for x in mesh0.v0 if x[0]>0.001 and x[0]<.01], axis=0)

#numpy.savetxt('LEconsProfile0',point0)#[1e-2,1e-2,0])
##numpy.savetxt('TEconsProfile0',[1-1e-2,1e-2,0])
#numpy.savetxt('TEconsProfile0',point1)#[0.4,0.165,0])
