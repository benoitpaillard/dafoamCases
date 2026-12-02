import os,numpy,glob
from stl import mesh

#os.system("csplit -z deformedFFD.dat /Zone/ '{*}'")

#nElements=len(glob.glob('profile*.stl'))

#for ii in range(nElements):
#	box=numpy.loadtxt('xx0'+str(int(ii*2+1)),skiprows=2)
#	box=box[:int(len(box)/2)]
#	boxExtrados=box[:int(len(box)/2)]
#	boxIntrados=box[int(len(box)/2):]
#	weightTip=0.9
#	boxTEx=weightTip*(boxExtrados[0,0]+boxIntrados[0,0])/2 +(1-weightTip)*(boxExtrados[1,0]+boxIntrados[1,0])/2
#	boxTEy=weightTip*(boxExtrados[0,1]+boxIntrados[0,1])/2 +(1-weightTip)*(boxExtrados[1,1]+boxIntrados[1,1])/2
#	boxLEx=weightTip*(boxExtrados[-1,0]+boxIntrados[-1,0])/2+(1-weightTip)*(boxExtrados[-2,0]+boxIntrados[-2,0])/2
#	boxLEy=weightTip*(boxExtrados[-1,1]+boxIntrados[-1,1])/2+(1-weightTip)*(boxExtrados[-2,1]+boxIntrados[-2,1])/2
#	numpy.savetxt('LEconsProfile'+str(ii),[boxLEx,boxLEy,0])
#	numpy.savetxt('TEconsProfile'+str(ii),[boxTEx,boxTEy,0])
	
##debug
# Using an existing stl file:
mesh0 = mesh.Mesh.from_file('profile0.stl')

#profile0=numpy.array([numpy.mean([x for x in mesh0.v0 if x[0]>xx and x[0]<xx+.05], axis=0) for xx in numpy.linspace(1e-9,0.35,20)])#[1e-3,1e-2,0.05,0.1,0.15,0.2,0.3,0.4,0.5]])
#profile0=numpy.unique(profile0,axis=0)
#numpy.savetxt('thicknessCons0',profile0)#[1e-2,1e-2,0])

profile0=numpy.array([numpy.mean([x for x in mesh0.v0 if x[0]>xx and x[0]<xx+.05], axis=0) for xx in numpy.linspace(0.1,0.35,20)])#[1e-3,1e-2,0.05,0.1,0.15,0.2,0.3,0.4,0.5]])
profile0=numpy.unique(profile0,axis=0)
numpy.savetxt('thicknessCons0',profile0)#[1e-2,1e-2,0])

profile0=numpy.array([numpy.mean([x for x in mesh0.v0 if x[0]>xx and x[0]<xx+.05], axis=0) for xx in numpy.linspace(0.4,0.5,20)])#[1e-3,1e-2,0.05,0.1,0.15,0.2,0.3,0.4,0.5]])
profile0=numpy.unique(profile0,axis=0)
numpy.savetxt('thicknessConsCenter0',profile0)#[1e-2,1e-2,0])

profile0TE=numpy.mean([x for x in mesh0.v0 if x[0]>max(mesh0.v0[:,0])*0.999 and x[0]<max(mesh0.v0[:,0])], axis=0)
numpy.savetxt('TEconsProfile0',profile0TE)#[1e-2,1e-2,0])

profile0Center=numpy.mean([x for x in mesh0.v0 if x[0]>.5-.05 and x[0]<.5+.05], axis=0)
numpy.savetxt('center0',[.5,profile0Center[1],.05])#[1e-2,1e-2,0])

# Using an existing stl file:
mesh1 = mesh.Mesh.from_file('profile1.stl')
vertices = mesh1.vectors.reshape(-1, 3)
vertices = numpy.unique(vertices, axis=0)

x = vertices[:, 0]
xmin = x.min()
xmax = x.max()
xspan = xmax - xmin

# choose a thin band near front/back
front_limit = xmin + 0.02 * xspan   # front = first 2% of length
back_limit  = xmax - 0.02 * xspan   # back  = last 2% of length

front_vertices = vertices[x <= front_limit]
back_vertices  = vertices[x >= back_limit]

front_center = front_vertices.mean(axis=0)
back_center  = back_vertices.mean(axis=0)

front_center[-1]=1e-3
back_center[-1]=1e-3

numpy.savetxt('LEconsProfile1',front_center)#[1e-2,1e-2,0])
numpy.savetxt('TEconsProfile1',back_center)#[1e-2,1e-2,0])

#point1=numpy.mean([x for x in mesh0.v0 if x[0]>0.4 and x[0]<.41], axis=0)
#point0=numpy.mean([x for x in mesh0.v0 if x[0]>0.001 and x[0]<.01], axis=0)

#numpy.savetxt('LEconsProfile0',point0)#[1e-2,1e-2,0])
##numpy.savetxt('TEconsProfile0',[1-1e-2,1e-2,0])
#numpy.savetxt('TEconsProfile0',point1)#[0.4,0.165,0])
