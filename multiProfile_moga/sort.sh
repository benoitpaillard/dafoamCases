##Sorting Cl
tail -n +2 dakota_tabular.dat | LC_ALL=C sort -n -k 13 | head -n 10

##Sorting finesse
LC_NUMERIC=C awk '
  $1 ~ /^%/ {next}
  NF<14 {next}
  ($13 < -2.95) && ($14!=0) { r=$13/$14; printf "%.12g\t%s\n", r, $0 }
' dakota_tabular.dat | sort -g | head -n 100
