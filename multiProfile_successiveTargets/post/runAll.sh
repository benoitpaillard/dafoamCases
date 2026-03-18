python collect_logs.py ~/dafoamCases/multiProfile_successiveTargets combined_CL_CD.csv
python best_by_bin.py combined_CL_CD.csv best_by_CL_bin.csv 2.5 4.0 0.05
python best_by_ratio.py combined_CL_CD.csv best_by_ratio_and_CL_bin.csv 2.5 4.0 0.05
python plot_cd_finesse_by_ratio.py best_by_ratio_and_CL_bin.csv cd.png finesse.png

