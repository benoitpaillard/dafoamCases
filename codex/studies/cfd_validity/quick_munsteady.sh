#!/usr/bin/env bash
# Mantle unsteady check from the base Mantle mesh in the 100 m domain (the +1 Mantle mesh diverges).
STUDY_LIB_ONLY=1 source /root_study/study/run_study.sh
native_unsteady m_uns_d100_o0 m_nat_d100_io "$AOA_REF" 0.4
summarize
say "=== Mantle unsteady (base mesh) finished"
