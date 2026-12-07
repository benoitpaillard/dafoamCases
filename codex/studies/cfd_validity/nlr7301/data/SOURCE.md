# NLR7301 reference data

Copied unchanged from the multifoil project, `validation/data/nlr7301/` at commit
21adddf (files verified identical
to the working tree; SHA-256 in SHA256SUMS). Origin as recorded there: digitised in M. Ranneberg's viiflow
examples (MIT licence, LICENSE) from van den Berg and Oskam (NLR 7301 two-element section, ECARP
nominal geometry, 2.6 % gap, 20 deg flap, Re 2.51e6, Mach 0.185, natural transition).

- NLR7301MainECARP.dat, NLR7301FlapECARP.dat: profile coordinates (clean chord 1, clockwise).
- polar.csv: measured CL(alpha) 0..16.1 deg (abrupt lift loss between 14.14 and 15.09 deg) and two CD values.
- NLRCP55.csv, NLRCP126.csv: measured Cp on main and flap (about 6 deg and 13.1 deg) and transition marks.

Secondary digitisations, not raw measurements; the multifoil validation record treats them as such.
