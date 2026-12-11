#!/usr/bin/env bash
# Stall-limited lift optimization on the fixed-connectivity Mantle mesh,
# inside the solver image. Maximize CL with incidence, flap position and both
# shapes free, the two Cf-margin responses bounded by the calibrated caps of
# /campaign/caps.json. Environment comes from the chain plan (docker --env).
set -o pipefail
# The vendor environment script returns nonzero probes: source before errexit.
source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1
set -u
command -v mpirun >/dev/null || exit 9
root=/campaign
status() { printf '{"stage":"%s","time":"%s"}\n' "$1" "$(date -u +%FT%TZ)" > "$root/opt/status.json"; }
cd "$root/opt/case"
mkdir -p logs
read -r main flap < <(python3 -c "import json; c = json.load(open('$root/caps.json'))['caps']; print(c['main'], c['flap'])")
[[ -n "${main:-}" && -n "${flap:-}" ]] || { status no_caps; exit 3; }
export CF_MARGIN_MAIN_CAP="$main" CF_MARGIN_FLAP_CAP="$flap"
if [[ -f OptView.hst ]]; then
    # Never continue silently into an existing history: a new attempt needs a fresh case copy.
    status history_exists_refusing
    exit 4
fi
status running
# Stagnation stop (user rule, 9 December 2026): end the run when the best
# feasible lift has not improved over OPT_STAGNATION_EVALUATIONS distinct
# evaluations, accepted or rejected. The watcher reads the committed history
# and terminates the MPI job; completed evaluations are preserved.
(
    cd post && exec python3 watch_lift_convergence.py --history ../OptView.hst \
        --pid-dir ../logs/optimizer_pids --optimizer-log ../opt_Uno.txt \
        --state-file ../logs/lift_convergence.json --stop-file ../logs/lift_convergence_stop.json \
        --stagnation-evaluations "${OPT_STAGNATION_EVALUATIONS:-6}" \
        --improvement-tol "${OPT_IMPROVEMENT_TOL:-5e-4}" --feasibility-tol "${OPT_FEASIBILITY_TOL:-2e-3}" \
        --min-major 1000000 --expected-pids "${N_PROCS:?}" --termination-mode terminate --poll-seconds 30
) > logs/lift_watch.log 2>&1 &
watcher=$!
code=0
timeout --signal=TERM --kill-after=120 "${OPT_TIMEOUT_S:?}" \
    mpirun --use-hwthread-cpus --bind-to none -np "${N_PROCS:?}" python3 runScript.py -task run_driver -optimizer Uno \
    > logs/run_driver.log 2>&1 </dev/null || code=$?
kill "$watcher" 2>/dev/null || true
printf '{"exit_code":%s,"main_cap":%s,"flap_cap":%s,"time":"%s"}\n' "$code" "$main" "$flap" "$(date -u +%FT%TZ)" \
    > "$root/opt/exit.json"
rm -f dRdWColoring_* 2>/dev/null || true
if [[ -f logs/lift_convergence_stop.json ]]; then
    status stopped_no_improvement   # planned stop by the stagnation rule, not a failure
    exit 0
fi
if [[ $code == 0 ]]; then status completed; else status "ended_exit_$code"; fi
exit $code
