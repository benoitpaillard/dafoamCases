import os, subprocess,glob,numpy

for jj in [1.25,1.5,1.75,2]:#numpy.arange(1.1,1.3,0.1):#numpy.arange(.5,3,.25):

	os.system("sed -i 's/^mainJibRatio=.*/mainJibRatio="+str(jj)+"/' multiProfile.py")

	os.system("./Allclean.sh; rm -rf *.stl iter*;~/FreeCAD*.AppImage -c multiProfile.py; python3 ffdRead.py; python3 prePro.py")

	os.system('rm -rf results;mkdir results')

#	Cls=numpy.unique(list(numpy.arange(2.5,2.7,0.1))+list(numpy.arange(2.7,2.9,0.05))+list(numpy.arange(2.9,3.1,0.025))+list(numpy.arange(3.1,3.5,0.01)))
	Cl=2.5
	nFail=0
	for ii in range(50):

		os.system("sed -i 's/^CL_target =.*/CL_target = "+str(Cl)+"/' runScript_anyElements.py")

		os.system("docker run --rm -u dafoamuser --mount \"type=bind,src=$(pwd),target=/home/dafoamuser/mount\" -w /home/dafoamuser/mount dafoam/opt-packages:v4.0.3 bash -c '. /home/dafoamuser/dafoam/OpenFOAM/OpenFOAM-v1812/etc/bashrc && . /home/dafoamuser/dafoam/loadDAFoam.sh && mpirun -np 32 /home/dafoamuser/dafoam/packages/miniconda3/bin/python runScript_anyElements.py 2>&1 | tee logOpt"+str(ii)+".txt'")
		if 'Solved To Acceptable Level' in open('logOpt'+str(ii)+'.txt').read() or 'Solve Succeeded' in open('logOpt'+str(ii)+'.txt').read():
			Cl+=0.1
			nFail=0
		else:
			nFail+=1
		
		if nFail>5:
			break
		else:
			os.system('reconstructPar')

			os.system("surfaceMeshExtract mep.stl -patches '(\"profile.*\")'")
			os.system("surfaceMeshExtract -patches 'profile0' profile0.stl")
			os.system("surfaceMeshExtract -patches 'profile1' profile1.stl")

			tiime=subprocess.getoutput('foamListTimes').split()[-1]### this is only here because surfaceMeshExtract -latestTime does not output latest time

			os.system('cp mep_'+tiime+'.stl results/mep'+str(ii)+'.stl')
			os.system('cp profile0_'+tiime+'.stl results/profile0'+str(ii)+'.stl')
			os.system('cp profile1_'+tiime+'.stl results/profile1'+str(ii)+'.stl')
			os.system('cp deformedFFD.dat results/deformedFFD'+str(ii)+'.dat')
			os.system('cp OptDesignVars.json results/OptDesignVars'+str(ii)+'.json')
			
			os.system("rm -rf iter"+str(ii)+";mkdir iter"+str(ii)+";mv center0 TEconsProfile0 thicknessCons0 LEconsProfile1 TEconsProfile1 mep* profile0* profile1* opt_IPOPT.txt 0 0.0* {1..9}* logOpt"+str(ii)+".txt iter"+str(ii)+";cp -r constant system paraview.foam FFD iter"+str(ii))
			
			os.system("cp iter"+str(ii)+"/mep_"+tiime+".stl mep.stl")
			os.system("cp iter"+str(ii)+"/profile0_"+tiime+".stl profile0.stl")
			os.system("cp iter"+str(ii)+"/profile1_"+tiime+".stl profile1.stl")

			os.system("./Allclean.sh; python3 ffdRead.py; python3 prePro.py; mv deformedFFD.xyz FFD/wing.xyz")
		
	os.system("rm -rf ratio"+str(jj)+"; mkdir ratio"+str(jj)+";mv iter* results ratio"+str(jj))
