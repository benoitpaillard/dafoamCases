# Resume on another computer

Current operating decision: **snappy is the reference for exploration,
validation and recovery**. Alternative-mesher sections below document retained
history and packaging, rather than the active plan. Keep the exact validated
solver image; its existing tag is an environment identifier, not a request to
use every mesher installed in it. See findings sections 15–19 for CL-only
reporting and native primal stopping, with explicit residual, continuity and
adjoint diagnostics. Geometry and restart qualification remain separate.

**Flow model (December 2026).** The default is now incompressible
`DASimpleFoam` (`FLOW_MODEL=incompressible`, findings section 27). Every
archived checkpoint in `handoff/` and `handoff_20261009/`, including the
October 5 reference, is a compressible `DARhoSimpleFoam` state (p in Pa, T,
alphat). Those states can only be restarted or reproduced with
`FLOW_MODEL=compressible`; `runScript.py` refuses them under the default, and
`post/seed_primary_state.py` refuses a cross-model seed whenever a model is
given (`--flow-model` or `FLOW_MODEL`). An incompressible run starts from
`0.orig` or from an incompressible checkpoint.

## Package boundary

The branch `codex/two-element-maxlift-handoff-20260918` contains all project
source, OpenFOAM **0.orig**/system/constant-property templates, analytic
reference profiles, custom C++/Docker build tools, dashboard/tests, handoff
docs and compact scientific evidence. Only this case is committed; unrelated
sibling-case modifications are untouched. Remote master was one commit ahead
at packaging, so no dirty worktree rebase or force push is used.

`handoff/` contains about **46.2 MB**, 2,334 payload files at initial capture,
plus its checksum manifest. Git compression reduces the transfer size. No
single payload exceeds about 6.6 MB. It includes:

- Two complete runnable checkpoint geometries, FFDs, volume meshes and
  primary high_lift fields with strict/primary/adjoint reports.
- All surviving historical compact run summaries, selected geometries/FFDs,
  remaining stage/candidate reports, optimizer histories and debug FFD exports.
- Saved MPI-hang and planned-checkpoint PETSc incidents and the last recovery
  pipeline log, plus a sampled dashboard image and active-mesh metadata.
- Explicit cycle-2 base CAD/FFD, HST, baseline, primary state and original
  fairness reference so the interrupted validation can be replayed.
- Solver image identity and installed version/commit inventory.

Original raw fields from the CL~4.08 branch were removed in earlier storage
cleanup. Their CAD/reports survive; **an exact high-lift branch restart does
not**. Generated root fields, most time directories, decomposition/coloring
caches and large Gmsh intermediates are not copied. Archived `/work/...`
paths in historical reports are provenance, not new-computer filesystem
targets. Portable runnable reports have rewritten relative candidate paths.

## 1. Clone and verify (no CFD)

```bash
git clone --branch codex/two-element-maxlift-handoff-20260918 \
  git@github.com:benoitpaillard/dafoamCases.git
cd dafoamCases/codex
python3 post/restore_handoff.py
```

HTTPS cloning can be used if the new computer has no GitHub SSH key:

```bash
git clone --branch codex/two-element-maxlift-handoff-20260918 \
  https://github.com/benoitpaillard/dafoamCases.git
```

Verification reads only the manifest and checks all file sizes and SHA-256
digests. Without `--restore`, the helper does not modify working state or
launch anything. The manifest deliberately does not checksum itself; Git
protects its version. These are the project's own trusted pickle histories,
not arbitrary downloaded HST files to unpickle.

## 2. Solver environment: transfer exact image, or rebuild

The custom tag is **local**, not published by this project to Docker Hub:

```text
dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh
image ID sha256:9ad739b9ae4c3b75528726ae22302f628b7f76121e83092dbd10cdca0f0c92eb
Linux amd64; approximately 8.32 GB of uncompressed Docker layers
```

Exact inventory at migration: DAFoam 5.1.0, OpenFOAM v2506, Python 3.12.12,
Gmsh 4.12.1, OpenMPI 4.1.6, pyGeo 1.17.0, GeoGrad .9.0, IDWarp 2.6.4,
MPhys 2.0.0, OpenMDAO 3.45.0, pyOptSparse 2.16.0, UNO Python .4.13,
MPI4Py 4.1.1, PETSc4Py 3.21.6. Full package inventory and repository commits
are in `handoff/environment.json`; it is a diagnostic record, **not** a pip
requirements file for recreating the compiled adjoint stack.

### Preferred: export the original image separately

On the old machine, choose an existing directory with ample free space,
outside the repository:

```bash
# Long operation. Optional; it was NOT run during the Git handoff.
bash migration/export_solver_image.sh /path/to/external-storage/dafoam-solver.tar
```

If desired, keep it independent of the session with a user systemd service:

```bash
systemd-run --user --unit dafoam-handoff-image-export \
  "$(pwd)/migration/export_solver_image.sh" \
  /path/to/external-storage/dafoam-solver.tar
journalctl --user -fu dafoam-handoff-image-export
```

Transfer `.tar` and `.tar.sha256` separately (USB, scp or another chosen
channel). On the new machine, from the archive's directory:

```bash
sha256sum -c dafoam-solver.tar.sha256
docker load -i dafoam-solver.tar
docker image inspect dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh
```

This preserves compiled libraries and base packages exactly. It is not done
automatically, not pushed into Git, and not uploaded to a registry. The image
is amd64; ARM emulation is not a comparable performance environment. For ARM,
plan a separately supported native stack and validate it explicitly.

### Alternative: rebuild from checked-in source

On a Linux machine with a working Docker Engine accessible to this user:

```bash
docker pull dafoam/opt-packages:v5.1.0
# Long build; caps original+reverse-AD compile jobs independently of MPI ranks.
DAFOAM_BUILD_JOBS=8 bash migration/build_solver_images.sh
```

Or run the build detached:

```bash
systemd-run --user --unit dafoam-handoff-image-build \
  --setenv DAFOAM_BUILD_JOBS=8 "$(pwd)/migration/build_solver_images.sh"
journalctl --user -fu dafoam-handoff-image-build
```

The script builds GeoGrad from pinned commit
`aad2cf59b469efc7079eb973b1ee1c86febba511`, then compiles the checked-in
`DAFunctionWallShearStressSoftplus` for original and ADR DAFoam libraries,
then adds Gmsh. It deliberately **does not launch CFD**. The original DAFoam
repository commit in the old image is
`9a201f3cdd1d7e44f4d5c2b3f3a54cae66a83be7`, with the documented custom
function/Make/Allmake changes.

Rebuilding against moving apt/base-image tags may not reproduce every binary
or solver iteration exactly. Compare the new inventory against the saved one,
then perform setup/primal/adjoint verification. Avoid treating a new pip-only
DAFoam installation as equivalent. Older
`legacy/finalize_separation_build.sh` automatically launches an optimization; use
the migration builder if setup and CFD must remain separate.

Read-only image inventory, from the cloned `codex/` directory:

```bash
docker run --rm --network none --user dafoamuser \
  --volume "$(pwd):/work:ro" \
  dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh bash -lc \
  'source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1; python /work/post/inspect_solver_environment.py'
```

If Docker, compiled GeoGrad, snappyHexMesh, the stall function or a required dependency
is missing/nonfunctional, stop and have the user make it available. Do not
silently substitute a different clearance/stall model.

## 3. Host postprocessing and lightweight checks

The CFD Python environment lives inside Docker. The dashboard uses host
Python and requires NumPy, SciPy, Matplotlib, Plotly, PyVista and VTK:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements-post.txt
bash migration/check_project.sh
```

Host pins were captured on x86_64 Linux/Python 3.10.12. Other Python/OS
versions may need compatible wheels (especially VTK); do not change the
solver environment to fix a host dashboard dependency. Keep the environment
activated when launching the dashboard; the migration update passes the
absolute host interpreter into its systemd jobs (`DASHBOARD_PYTHON` can also
explicitly select it). Alternatively use the foreground server below. Static tests do not
validate a new machine's primal, mesh or adjoint.

`launch_dashboard.sh` uses `systemd-run --user` and a functional user systemd
session; it is not assumed available on Windows/macOS/minimal containers. The
CFD workflow is designed for Linux Docker. `launch.sh` attempts dashboard
startup but a dashboard failure does not make the CFD solve fail.

## 4. Restore only a known checkpoint

On a fresh clone:

```bash
# Older portable snappy branch, CL 3.39442918; latest control fields are on jony3:
python3 post/restore_handoff.py --checkpoint latest_snappy --restore
```

The other checkpoint remains historical evidence in the immutable bundle.
The helper copies CAD profiles/metadata, FFD,
`constant/polyMesh`, primary `0/`, optional mesh-quality/preview artifacts,
and a portable `logs/validated_result.json`. It never launches a simulation.
It checks for an active optimizer. Existing conflicting working files cause
refusal; explicitly adding `--replace-working-state` moves those exact
targets into `stages/migration_backups/<timestamp>/` before restoring. It
does not erase the `cad/generate_geometry.py` source.

Use snappy for resumed working cases, with the primary state from the selected
snappy checkpoint. The October 5 control on jony3 is the current reference;
the portable restore command above selects its older predecessor. Root
restored state is valid only for that specific archived branch/policy.

### Replay interrupted cycle-2 validation

Retained historical recovery inputs can be materialized without starting CFD:

```bash
python3 post/restore_handoff.py --checkpoint latest_snappy --restore --recovery
```

This materializes `stages/current_joint_run_20260901T091641Z/02_joint/` with
the saved CAD/FFD/base/history and fairness reference, sets staged-run pointers,
and restores the validated branch without starting validation or resuming a
solver's in-flight iteration. The failed cycle-2 CL=3.437627 candidate remains
unaccepted. A later explicitly prepared recovery must target snappy and check
disk, inode/quota and cache provenance first.

## 5. CPU, storage and launch safety

- The old host had 64 logical CPUs and selected 16 core-bound MPI ranks. Do
  not infer maximum logical ranks are fastest. Choose <=new physical cores,
  keep OMP/BLAS threads at one, then benchmark full primal+Jacobian evaluation.
  `N_PROCS=8` is an appropriate override on a smaller machine.
- The bounded baseline launcher defaults to 16 ranks. Generic
  `launch.sh` defaults to all `nproc` CPUs, so explicitly set `N_PROCS` for
  controlled tests. Don't carry the old number as a universal performance fact.
- Require 8 GiB `/dev/shm` (launcher default) plus sufficient RAM for PETSc,
  reverse AD and compile jobs. Root/work files are owned by the launching user's
  UID/GID, with the image's dafoamuser group added.
- Check `df -h .`, `df -i .`, relevant quotas and `docker system df` before
  launch. Large persistent stage/field retention previously filled storage.
  Reserve tens of GB beyond image/archive space for long studies and monitor
  growth; no verified universal run-space bound is available.
- Run only one `dafoam-two-element-maxlift` container for this case. Launchers
  refuse a currently running container and return immediately after starting
  a daemon-owned detached run. Do not stop a live container or overwrite a
  restored lineage without explicit task authority.
- Do not migrate processor decompositions, coloring binaries, caches, PID
  pointers or source snapshots as active state. Repartition on the new host.

```bash
./status.sh
tail -n 60 logs/pipeline.log
docker inspect --format '{{.State.Status}} {{.State.ExitCode}} {{.State.OOMKilled}}' \
  dafoam-two-element-maxlift
```

These checks are non-mutating. A live old HST/dashboard may remain unchanged
during a validation solve; read workflow/container state before calling it a
hang. Watchdog JSON and archived stop reports distinguish a planned checkpoint
from a true crash. Do not promote arbitrary nonzero exits.

## 6. Dashboard: consistent refresh and archived evidence

During a new run:

```bash
./launch_dashboard.sh
cat logs/dashboard_url
```

Default requested port is 8765, with a fallback search for a free port; the
old machine used 8766. **Read the new URL rather than assume either port.**
The watcher refreshes every 20 seconds while a relevant container is running.
After completion, regenerate consistently with:

```bash
bash post/refresh_dashboard.sh
```

This incrementally renders accepted U fields/mesh images, then rebuilds HTML.
If just the graph/geometry is wanted, use `python3 post/plot_optimization.py`.
U snapshots need actual archived field/mesh states; old cleaned branches
cannot regenerate missing U from geometry alone.

The portable evidence can be viewed without copying archived histories into
the active root case:

```bash
python3 post/plot_optimization.py \
  --history handoff/recovery/current_joint_run_20260901T091641Z/02_joint/OptView.hst
python3 -m http.server 8765 --bind 127.0.0.1 --directory logs
```

This displays that explicit history; it does not automatically reconstruct all
old remesh galleries into `stages/`. Use the compact report/geometry evidence
directly, or materialize the intended recovery first. Read `--help` for
postprocessing options. When host systemd is unavailable, the foreground
HTTP server above can serve a manually refreshed page. For remote access use
an SSH tunnel; do not expose the dashboard publicly by default.

## 7. Regenerating a future handoff

Stop long-running work before snapshotting. `post/package_handoff.py` curates
the reports/checkpoints available in the September 1 lineage and refuses to
overwrite an existing output directory. For a later lineage, explicitly
update its selected-report/run constants and scientific labels rather than
silently keep the old defaults. Use a new output directory and check integrity
before replacing an earlier handoff. Its manifest includes generated evidence,
not source-code hashes; Git versions the source.

When handing control back after a long launch, report the container/stage,
monitor command, evidence path and provisional versus validated CL, then stop.
The user will resume Codex when the script finishes.

### Single-checkpoint bundle of the October 5 snappy control (task 4.2)

The active reference checkpoint (`snappy_control_20261005`, CL=3.3946931488)
exists only in the jony3 snapshot, so the Git `handoff/` (September 18) does
not hold it. To package it without touching `handoff/`:

```bash
python3 post/package_handoff.py --snappy-control            # -> handoff_<UTC date>/
python3 post/package_handoff.py --snappy-control --host jony3 --output handoff_X
```

It needs no Docker and no local `stages/`. It reads the remote path from
`migration/hosts.json` (`seed_paths`) and streams `tar` over SSH (read-only)
into a hidden staging directory next to the output; that directory is renamed
to `handoff_<date>/` only after every check passes. Fetched: `cad/`, `FFD/`,
`case_state/polyMesh` and `case_state/0`, the candidate `validation.json`,
`strict.json`, `primary.json`, `primary_capture.json`, `profile_regularity.json`,
`mesh.log`, `mesh_provenance.json`, `strict.log`, `primary.log`, `adjoint.log`,
plus the stage-level `remesh_validation/validation.json` (the restartable
report that `restore` writes to `logs/validated_result.json`). Left out:
decomposition logs, `scenario_states`, `cold_start_seed`. Checks before the
rename: mesh digest and every `primary_fields` size/SHA-256 equal
`logs/analysis/snappy_control_20261005/restart_checkpoint.json`, validated CL
equal, restartable with a completed adjoint. The new `manifest.json` has
`"paths_relative_to": "bundle"`, the per-file size/SHA-256 list, and for the
checkpoint its `mesh_digest` and field hashes. The bundle is ~2.6 MB (37
files). It is **not committed** unless the user says so; the existing refusal
to overwrite an existing bundle still applies.

Restore (to the working case, or to a scratch tree for a round-trip check):

```bash
python3 post/restore_handoff.py --bundle handoff_<date>           # verify only
python3 post/restore_handoff.py --bundle handoff_<date> \
  --checkpoint snappy_control_20261005 --restore --target-root /tmp/check
```

`--checkpoint` accepts any name in the selected bundle's manifest (default
`latest_snappy`, else the bundle's only checkpoint). With `--target-root` the
working case and the active-solve check are skipped; `restore` re-hashes the
restored mesh and fields against the manifest. Without `--target-root` the
usual rules apply (`--replace-working-state` backs up conflicts).

## 7b. Solver hosts: jony1, jony3, jony4 (October 8)

`migration/hosts.json` registers the three solver hosts with their ssh
targets/options (jony4 uses the `jony4-anywhere` ssh alias; the plain `jony4`
entry in `~/.ssh/config` is a stale LAN address; between the hosts the plain
names resolve via Tailscale MagicDNS), physical cores, run roots and known
seed paths. Task validation and every launcher take their ssh arguments from
this registry.
`migration/solver_hosts.py probe` (or `tasks/run_task.sh hosts`) reports, per
host: reachability, physical cores, available RAM, free disk/inodes, load,
whether the **exact** handoff image is installed, user systemd, running
containers and whether the seed checkpoint is present.

`solver_hosts.py select --cores 16 --ram-gib 16 --seed snappy_control_20261005`
chooses a host that meets every requirement and is not running this case;
containers from other projects make a host "shared" (excluded unless
`--allow-shared`, never timing-comparable). The reference host (jony3) is
preferred when eligible so wall times stay comparable with the October 5
control. The container memory cap is derived from available RAM
(`floor(0.75 x available)`, at most 48 GiB, at least 16 GiB): 48 GiB on
jony3, about 21 GiB on jony4, about 45 GiB on jony1. `launch_remote_control.sh`
uses this selection by default (`REMOTE_HOST=auto`); `REMOTE_HOST=jony4` pins
a host under the same checks, `PREFER_HOST` only orders ties, and
`ALLOW_SHARED_HOST=1` permits sharing. The launch record stores the host,
selection facts and `timing_comparable`.

**Detached runs need a user manager that outlives the SSH session.** The
resource monitor is a user-systemd unit whose `ExecStopPost` stops the
container. Without linger, the user manager exits when the launcher's last
SSH session closes. That kills the monitor and therefore the run, which is
what happened to the first task 3.1 launch on jony4, 56 s in. A persistent
seat login (jony3's desktop on tty2) keeps it alive by accident. The probe
reports `systemd` as `linger`, `seat` or `session-only`, and selection
rejects `session-only` hosts. Fix once per host: `ssh <host> loginctl
enable-linger` (polkit allows it for one's own user).

Preparing a host: the exact image moves host-to-host with
`migration/transfer_solver_image.sh jony3 jony4` (detached user unit on the
source, `--status` to follow; ~8.3 GB uncompressed, so slow links take an
hour); the seed checkpoint lives at
`<runs_root>/seeds/snappy_control_20261005/shape_baseline/case_state` on
non-reference hosts and is verified against `restart_checkpoint.json` before
every launch. Host facts at registration: jony3 32 cores/125 GiB (reference,
original snapshot), jony4 64 cores/31 GiB over a ~1 MB/s Wi-Fi link, jony1 12
cores/62 GiB with the disk near full (clean old images before loading the
solver image). Only one job of this case runs at a time across all hosts.

## 8. Bounded remote baseline audit (October 5 source update)

`migration/launch_baseline_audit.sh` is a host launcher for a **fresh, isolated
source copy**, with the exact saved image already installed. It refuses hosts
with less than 64 GiB available RAM, 32 GiB free disk or 200000 free inodes. Use
jony3; do not run it in the existing working case or on the local workstation.
No solver installation, image rebuild or download is needed on jony3.

```bash
# From a fresh source snapshot on jony3:
bash migration/launch_baseline_audit.sh snappy
```

The launcher verifies/restores `latest_snappy` plus cycle-2 recovery inputs,
starts `joint-validation-recover` with `VALIDATION_BASELINE_ONLY=1`, and launches
a user systemd resource monitor. It revalidates the unchanged baseline through
fresh meshing, mapped strict primal, stall/separation checks, primary capture
and objective adjoint. It starts no optimizer. Source snapshot checksums belong
in `logs/source_snapshot.json`; the portable handoff manifest is unchanged.

Limits: 16 core-bound ranks, 48 GiB container memory, no container swap, 8 GiB
shared memory, two hours from Docker launch. The monitor stops the specific
container ID if disk falls below 20 GiB, free inodes below 100000, or case size
exceeds 20 GiB. It preserves all evidence. RAM/storage samples are appended to
`logs/resource_usage.csv`; `logs/resource_watchdog.json` reports running,
finished, OOM or a resource stop. Docker enforces RAM even between samples.

Monitor from the snapshot directory:

```bash
tail -n 60 logs/pipeline.log
cat logs/staged_status.txt logs/resource_watchdog.json
docker inspect --format '{{.State.Status}} {{.State.ExitCode}} {{.State.OOMKilled}}' \
  "$(cat logs/container.id)"
journalctl --user -u "$(cat logs/resource_watchdog_unit)" -n 30
```

Output is `stages/current_joint_run_20260901T091641Z/02_joint/remesh_validation/`.
`baseline_cache_decision.json` records proven source versus target provenance.
`candidates/shape_baseline/` contains mesh and solve/primary/adjoint evidence;
a successful `validation.json` has `baseline_only=true`. The old optimizer lift
and snappy lift are provenance, not a target-mesh improvement. After failure,
start the next experiment from an explicit archived checkpoint in another fresh
copy, rather than the audit's generated root fields. The launcher intentionally
does not start the host dashboard; mesh previews and JSON/log evidence remain
available for review after the run.

The audit uses the separate container name `dafoam-two-element-baseline-audit`,
preserving the old exited optimization container. `DAFOAM_CONTAINER_NAME` can
select a name for other isolated cases. Run only one solver job at a time.
For controlled launches, `DAFOAM_MEMORY_LIMIT` now passes Docker's memory cap
and defaults the total memory-plus-swap limit to the same value. Override
`DAFOAM_MEMORY_SWAP_LIMIT` explicitly only when swap is intended. Existing
launches without a specified cap preserve their earlier behavior.

The October 5 Gmsh audit finished in 590.63 s with a primal-policy rejection
(exit 4, no OOM). Sampled peak RAM was 4.048 GiB; primary capture and adjoint
were not reached, so this does not benchmark optimizer/adjoint memory. The
snappy baseline control launched at **17:19:53 UTC October 5** in a **different
fresh snapshot**, using the same launcher and bounds. Its snapshot is
`/home/jony/dafoamRuns/multi-element-snappy-control-20261005T170812Z` on jony3;
it finished at **17:23:53 UTC**, exit 0, with restartable CL=3.3946931488.
Both strict scenarios, primary capture and the lift-objective adjoint passed.
Sampled peak RAM was 5.265 GiB, including the adjoint, with no OOM/resource stop.
See HANDOFF.md and findings sections 13–19 for the current reference and
convergence reporting policy. The audit launcher now defaults to snappy when no backend argument
is supplied. Future working cases use snappy throughout.

`post/analyze_baseline_audit.py` reproduces the completed Gmsh analysis from
`logs/analysis/baseline_audit_20261005/evidence/`, verifies its manifest and
exports JSON plus PNG/PDF figures. This is local postprocessing only. Compact
remote evidence is `logs/analysis_evidence.tar.gz`; it contains reports/logs,
mesh preview, CAD/FFD and boundary metadata, with no volume mesh or flow fields.

The analyzer now handles snappy evidence directly from its mesher/checkMesh
log and archived boundary, and can overlay a second verified audit with
`--comparison`. Reproduce the control analysis using the commands in
HANDOFF.md. Control evidence is local `logs/analysis/snappy_control_20261005/`
and remote `logs/snappy_control_analysis_evidence.tar.gz`; all 42 payload files
are checksummed. `verify_reports.py` independently compares primal/capture
reports, objective-adjoint completion and source snapshot equality, and
regresses the previous Gmsh analysis. No local CFD is involved.

### CL-only convergence reports

Classify a saved primal log locally without launching CFD:

```bash
python3 post/analyze_cl_convergence.py \
  --log path/to/primal.log --output logs/cl_convergence.json
```

Add `--required-scenarios 2` for a combined high-lift/stall-probe log. Provide
`--adjoint-log path/to/adjoint.log` when its evidence is available, or
`--adjoint-not-run` when you know it was skipped. Omitting both reports the
adjoint as `not_checked`. JSON and console summaries explicitly state
`CL-only converged`, `CL not converged` or `CL-only inconclusive` and each
non-required diagnostic outcome.

**Two named methods (adaptive-topology T05).** Every report carries
`diagnostic_method`; `--method` selects it.
- `iteration_window_v2` (default, report `schema_version` 2, version 2.0.0) uses
  actual iteration positions, cumulative over all native invocations of one solve
  (`post/primal_log.py` groups invocations from the continuation records; each
  invocation restarts its clock at 1). The declared window is
  **500 solver iterations** (`--min-window-iterations`), needing >=8 printed
  samples with no gap above 500/7 = 71.4 iterations (`--min-samples`). The
  decision uses the relative standard deviation (<=1e-4) and the absolute relative
  slope per iteration (<=1e-7), both normalized by abs(mean(CL)): the production
  native-stop limits. The relative range is reported against the legacy 5e-4
  reference but is never decisive, because it depends on which peaks the printing
  hit. These are provisional engineering choices, not calibrated error bounds.
  Evidence kinds are kept apart: `native_rolling` (the solver's own std/slope on
  the last printed row; window = max(2, round(fraction x last-invocation
  iteration)), resolved only when >=500) and `sampled_estimate` (trapezoid-weighted
  statistics of the printed samples in the window). Instability in any resolved
  evidence gives `not_converged`; otherwise resolved stable evidence gives
  `converged`; if nothing resolves the window (sparse printing, a solve shorter
  than the window, statistics not printed) the label is `inconclusive` with the
  reasons in `scenarios[].cl_window.reasons`. `converged` is true only for
  `converged`. `window_sensitivity` (0.5x/2x windows) and `marginal` expose
  labels that depend on the window. Residual, continuity, adjoint and CD stay
  `required: false` and neither veto nor rescue the label; the runtime stop
  acceptance fields (`runtime_stop_accepted`, `native_CL_stopping`,
  `terminating_criterion`, `criterion_violations`) are unchanged and remain what
  `analyze_validation` uses for production acceptance.
- `legacy_printed_tail` (schema 1, `legacy: true`) is the October 5 definition
  (last eight printed samples, per-sample slope). It depends on the print
  interval by construction and stays available so historical reports remain
  reproducible. Saved reports are never reclassified; v2 reports include
  `legacy_comparison`.

At the default print interval of 100 iterations the sampled evidence cannot
resolve the 500-iteration window; a decisive label then needs the native window
to reach 500 iterations (elapsed >=2000 at fraction 0.25) or
`PRIMAL_HISTORY_INTERVAL <= 50`. A warm solve that a native stop ends after about
100 iterations is `inconclusive` by this definition; that says nothing against its
runtime acceptance.

`post/analyze_validation.py --cl-diagnostic-method legacy_printed_tail` restores
the old report. The replays, before/after tables and frozen fixtures are in
`logs/analysis/adaptive_topology/cl_reporting/summary.json` (reproduce with
`python3 -I logs/analysis/adaptive_topology/cl_reporting/replay_summary.py`;
fixtures `post/fixtures/cl_reporting/`, rebuilt from the saved histories by
`python3 post/cl_reporting_replay.py freeze`).

New `post/analyze_validation.py` reports include the same independent
`cl_only_convergence` object. Full workflow reports also include
`adjoint_status` and `adjoint_restart_verified`; an optional skipped adjoint
is not reported as successful. New native CL stopping is described below;
historical reports retain their original policy. Initial reporting verification
is `logs/cl_only_checks.log` and `logs/cl_only_examples/verification.json`.

### Native CL stopping

`runScript.py` and `launch.sh` default to `PRIMAL_STOP_POLICY=residual_or_cl`
with the **task 1.4 rule (a)+(c)** recorded in findings section 18. No image
rebuild is needed. Native settings are distinct from the printed-tail CLI:

| Control | Default | Meaning |
| --- | --- | --- |
| `PRIMAL_STOP_POLICY` | `residual_or_cl` | `residual` = residual only (exact, no savings); `legacy` = pre-October-7 thresholds |
| `PRIMAL_CL_STD_TOL` | `1e-4` | Standard deviation divided by abs(mean(CL)) |
| `PRIMAL_CL_SLOPE_TOL` | `1e-7` (was `1e-6` before task 1.5) | Absolute relative slope per solver iteration |
| `PRIMAL_CL_WINDOW_FRACTION` | `0.25` | Trailing fraction of elapsed iterations |
| `PRIMAL_CL_MIN_ITERS` | `100` | Warm minimum; cold starts retain 1500 |
| `PRIMAL_ANGLE_CHANGE_RULE` | `residual` | `residual`: a solve whose inlet angle differs from the state's angle must end on the 1e-7 residual criterion. `none` restores "either criterion anywhere" (the October 7 pilot behavior; not recommended) |
| `PRIMAL_CL_CONTINUITY_MAX` | unset (off) | Optional co-requirement: last printed `sum local` continuity error a native CL stop must not exceed |
| `PRIMAL_CL_FIELD_RESIDUAL_MAX` | unset (off) | Optional co-requirement: largest last printed U0/U1/he/p/nuTilda `initRes` a native CL stop must not exceed |
| `PRIMAL_HISTORY_INTERVAL` | `0` (off) | When N>0 sets DAFoam `printInterval`/`printIntervalUnsteady` so CL, CD, std/slope, continuity and initial residuals print every N iterations (default print is every 100). Does not change stopping. |

**How the rule is enforced.** `DASolver` caches the CL tolerances and minimum in
its constructor, so a per-scenario rule cannot be set through DAFoam options.
`PrimalStoppingBoundary` (`post/primal_stopping.py`) therefore works at the
Python boundary of each `solvePrimal` call:

1. Rank 0 tees file descriptor 1 through `tee` (live log preserved) and parses
   the solver's final statistics: `Time = t` followed by `Minimal residual …`
   (criterion `residual`), `Functions max std … / max abs(slope) …` (`cl`), or
   nothing at `t >= endTime` (`iteration_cap`). The result is broadcast so all
   ranks decide alike. Missing, nonfinite, inconsistent (iteration differs from
   `getPrevPrimalSolTime`) or wrong-tolerance statistics are rejected; the
   criterion is never inferred from the policy name. A criterion that coincides
   with `endTime` is recorded as `iteration_cap`.
2. It tracks the explicit context of the solver's state and classifies each
   solve as a **transition** or a **true unchanged warm solve** (policy schema 3,
   see "Transition state and iteration budget" below). Schema 2 tracked the
   angle only, seeded from the `0/U` angle; that seed angle is now informational.
3. **Warm solve:** residual or CL stops are accepted if the optional
   co-requirements hold. **Transition solve:** a residual stop is accepted;
   a CL stop is *not* accepted: the boundary announces
   `Primal stopping continuation: {...}`, deletes the superseded time
   directory (as `pyDAFoam.deletePrevPrimalSolTime` would) and calls
   `solvePrimal` again from the in-memory state, while an in-budget stop is
   still possible and fewer than `max_invocations`
   (`ceil(endTime/(min_iterations+1))`) have run; otherwise it is rejected.
4. **Rejection** (`accepted=false`, return status 1, `basis=not_converged`,
   `rejection_reason`) is identical for the iteration cap, an unverifiable stop,
   a failed co-requirement and an unfinished transition solve; an over-budget
   solve uses `basis=over_budget`. Co-requirements
   are enforced only on native CL stops (residual stops meet 1e-7 by
   construction) and are *reported* on every stop. A required floor whose value
   cannot be read is `not_checked` and rejects. The floors are off by default
   because calibration showed they miss slow drift.

Native calls used: `solvePrimal`, `getPrevPrimalSolTime`, `getTimeOpFuncVal`
(all present in the primal and reverse-AD modules, `logs/cl_stopping_source/compiled_api_check.json`;
`post/test_primal_stopping.py` asserts it) plus `setSolverInput`, which
pyDAFoam already calls and the boundary only observes and forwards. Schema 3
also observes, and forwards unchanged, `getOFFields`/`updateOFFields`
(`pyDAFoam.getStates`/`setStates`) and `updateOFMesh` (`setVolCoords`). The
image was not rebuilt.

**What is recorded.** `logs/primal_stops.jsonl` (also printed as
`Primal stopping guard: …` and copied per task to
`<task log>.stops.jsonl` by `robust_validation_workflow.sh`) has one record per
solve: `criterion` (`residual`, `cl` or `iteration_cap`; `null` if not
established), `basis` (`residual`, `cl_only` or `not_converged`), `accepted`,
`rejection_reason`, final `iteration`/`cumulative_iterations`, `invocations`
with `invocation_log`, `angle_change` (requested and state angle, whether it
differs, `rule_applied`), `co_requirements` (limit, value, status, enforced per
floor) and `final_statistics` (residual, std, slope, tolerances). The policy
file also records `seed_angle_deg` and its source. The model/primary result
JSON carries `primal_stops`, and `primary_capture.json` (from
`validate_primary_capture.py`) reports `terminating_criteria`.

#### Transition state and iteration budget (policy schema 3, adaptive-topology T03)

**Transition rule.** A solve may end on native CL only if *all* of these hold;
otherwise it must end on residual (`transition.reasons` lists every failure):

| Context | Source | Transition reason |
| --- | --- | --- |
| State known and accepted | Last solve in this process accepted, or a certified seed | `state_unknown`, `seed_uncertified`, `predecessor_not_accepted` |
| Same inlet angle (±`angle_tolerance_deg`) | `setSolverInput("patchV")` vs state | `angle_unknown`, `angle_changed` |
| Same other operating inputs (exact, e.g. inlet speed) | every non-`volCoord` solver input | `operating_condition_unknown`, `operating_condition_changed` |
| Same volume coordinates as passed to DAFoam | rank-ordered SHA-256 of the `volCoord` input / `updateOFMesh`, allgathered | `mesh_coordinates_unknown`, `mesh_coordinates_changed` |
| Same owning scenario | first path segment of the calling OpenMDAO system (`scenario_owner_from_stack`) | `owner_unknown`, `scenario_owner_changed` |
| No unidentified field write | `updateOFFields` with fields not read back from a known state; `setPrimalInitialConditions` etc. | `fields_replaced` |

The in-memory coordinates are compared, not the on-disk mesh hash: an IDWarp
deformation at the same angle is a transition even though `constant/polyMesh`
is unchanged. Fields written back by `setStates` after `getStates` (mphys
`linearize`) restore that state's context. Decisions use collectively gathered
inputs and the root's broadcast, so every MPI rank takes the same path.
`PRIMAL_ANGLE_CHANGE_RULE=none` (`transition_rule` in the policy) still lets any
criterion end any solve.

**Seed certificate (cross-process state).** A new process starts from an
*uncertified* seed (transition) unless `logs/primal_seed_certificate.json`
matches the root `0/` files and `constant/polyMesh` (points and connectivity
hashed separately) byte for byte. Each runScript process writes
`logs/primal_state_provenance.json` (the state its last solve left).
`robust_validation_workflow.sh` binds run_primary's accepted `high_lift` state
to the archived `case_state` (`python post/primal_stopping.py
bind-seed-certificate … --require-owner high_lift --require-task run_primary`,
writing `<candidate>/primal_seed_certificate.json`), and installs that
certificate only for the adjoint task that restores exactly that state.
mapFields, remeshing, a cold seed or any other restoration therefore cannot be
classified as warm, whatever the `0/U` angle (findings section 21: the +3 mm
mapped CL stop at iteration 198 was 3.6e-3 high). A missing or failed
certificate only forces residual stops. `iterative_joint_workflow.sh` does not
bind certificates. `python post/primal_stopping.py seed-state` classifies a case.

**Cumulative budget.** `endTime` (production 4000) caps the sum over all
invocations of one solve. The pinned image resets `runTime` to 0 in every
`solvePrimal` and exposes only `getEndTime` (`logs/analysis/adaptive_topology/stopping_contract/api_probe.json`),
so a continuation cannot be stopped exactly at the remaining budget. The
boundary therefore continues a CL stop only if `cumulative + min_iterations +
1 < endTime`, and a solve is budget-eligible only if `cumulative < endTime` (an
exact-cap stop is ineligible, like a native stop at `endTime`). A criterion that
fires beyond the budget is still reported (`solver_convergence`), but the solve
is rejected: `accepted=false`, `basis=over_budget`,
`rejection_reason=iteration_budget_exceeded`, `budget.overshoot`. Overshoot is
bounded by `endTime - min_iterations - 2` (3898 for production). The section 23
synthetic 3900 CL + 500 residual case is now refused at 3900 without a second
invocation.

**New record fields (schema 3).** `transition` (rule, `residual_required`,
`reasons`, requested and state context), `solver_convergence` (`criterion`,
`converged`, `residual_converged`: what fired, independent of transition and
budget), `budget` (`cumulative_cap`, `cumulative_iterations`, `remaining`,
`eligible`, `overshoot`, `continuations`, `continuation_refused`,
`exact_interruption_available`). `angle_change` keeps its schema 2 keys;
`rule_applied` now reflects the full transition decision and `differs` the
angle comparison. `rejection_reason` `angle_change_requires_residual` (schema 2)
is `transition_requires_residual`. The policy adds `transition_rule`,
`iteration_budget` and `seed_state` (source, reasons, certificate path/hash).
Schema 1/2 logs and reports keep their meaning; the CL-only label
(`analyze_cl_convergence`) is unchanged and not vetoed by these fields. The
frozen contract, case replays and source hashes are in
`logs/analysis/adaptive_topology/stopping_contract.json`.

`post/analyze_validation.py` reports per scenario `scenario_terminating_criteria`,
`scenario_co_requirements`, `scenario_angle_change` and
`scenario_criterion_violations`. `convergence_basis` is `residual` (all
scenarios ended on residual), `cl_only` (all on CL) or `mixed_residual_cl`
according to those criteria. A scenario fails if the runtime record is missing,
disagrees with the log, shows a CL stop on an angle-change solve or a failed
co-requirement. Multi-invocation solves are merged into one scenario using the
continuation lines. **Historical reports and logs without a runtime `criterion`
(schema version 1 policy) keep their original log-marker interpretation.**

Expected effect (one geometry/mesh/seed, findings section 18): stall margin and
recapture identical to residual-only, high-lift CL within 3.6e-5 of the
residual-converged value, about 19.9% fewer validation primal iterations
(~24 s), and about no saving during optimization because every optimizer
primal is an angle-change solve. **Confirmed in the solver (task 1.6/1.7,
findings section 19):** the continuation path and `tee` capture continued every
CL-stopped angle-change solve to a residual stop with no rejection, and all
acceptance limits passed. Measured saving was 8.8% of primal iterations, not
19.9%. Mapped validation candidates keep the template `0/U` `inletValue`
(0 degrees), so their seeded high-lift solve was classified as an angle change
and ended on residual (conservative). Since schema 3 this is explicit: an
uncertified mapped seed is a transition whatever its angle. Each re-invocation adds at least 101
iterations. `PRIMAL_STOP_POLICY=residual` remains the exact fallback.
Cold starts read the angle of `0/U` (uniform freestream: 0 degrees), so a cold
solve at the operating angle is an angle change and must end on residual;
the 1500-iteration cold minimum still applies.

The solver stops after its minimum when residual **or** CL criteria pass. The
policy ensures at least eight native iteration samples. `PRIMAL_MODE` still
selects cold/strict initialization; it no longer disables CL stopping.

For an explicitly prepared future launch, `PRIMAL_STOP_POLICY=residual` chooses
residual-only stopping, while `PRIMAL_STOP_POLICY=legacy` restores the old
cold/warm thresholds (cold iteration-cap protection remains). These controls
are forwarded into Docker. Policy and per-solve evidence are saved in
`logs/primal_stopping_policy.json`, `logs/primal_stops.jsonl`, model/optimizer
reports and the task logs. Full restart qualification remains separate.

With `PRIMAL_HISTORY_INTERVAL` set, `robust_validation_workflow.sh` runs
`post/extract_primal_history.py` after each solve and writes
`<candidate>/history/<solve>.csv` (columns `scenario,iteration,CL,CD,native_std,
native_slope,continuity,p_initRes,U_initRes,nuTilda_initRes`; scenarios
`high_lift` then `stall_probe`; continuity is OpenFOAM's `sum local`, `U_initRes`
the larger of the in-plane U0/U1 initial residuals; stop-iteration rows have no
residuals). No volume fields or snapshots are written. The extractor also works
on existing logs, though without the control they only hold every 100th iteration.

Offline calibration (no CFD): `python3 post/calibrate_primal_stopping.py`
replays the native criterion and candidate rules on residual-only history CSVs.
The default input is the October 7 residual control in
`logs/analysis/residual_history_control_20261007/`, and the output goes to
`logs/analysis/primal_stopping_calibration_20261007/` (table, JSON, PNG).
Use `--control <candidate dir>` for another run, and `--skip-grid` for the
named rules only (the full run takes about 4 minutes). Findings section 18
holds the result. It is a single-geometry calibration and does not change
the defaults above (calibration "native default" pins slope 1e-6 so it keeps
reproducing the pilot).

Checks: `logs/cl_stopping_checks.log`, `logs/cl_stopping_source/compiled_api_check.json`
and `logs/cl_stopping_examples/verification.json`. No CFD run tested the new
policy yet; the next control should use the October 5 primary checkpoint on
jony3 with the same RAM/disk/time bounds before optimization proceeds.

The new restartable control is the remote candidate `shape_baseline/` in the
snapshot above. Use its verified primary `case_state/` with its CAD/FFD and
selected validation report for a subsequent explicitly prepared snappy run.
`logs/analysis/snappy_control_20261005/restart_checkpoint.json` records exact
paths and field hashes. Do not replace the immutable `handoff/` checkpoint
or treat the compact analysis package as runnable fields. Keep the remote
snapshot until a separate portable checkpoint is deliberately prepared.

### Model identity and acceptance certificates (adaptive-topology T04)

Code and tests only: `post/topology/identity.py` (pure; no SSH, Docker or
solver), adapters in `post/validation_recovery.py` and
`post/workflow_steps.py`, tests in `post/test_topology_identity.py`. No CFD,
mesh job or optimization ran.

**Two records, never confused.**
- A **seed** is an initial field (`case_state/0` plus its `polyMesh`). It can start
  a solve under any numerical model and certifies nothing.
- An **acceptance certificate** (`acceptance_certificate.json`, sealed by a
  SHA-256 of its body) binds a validated, restartable result to the exact
  identity under which it was obtained: CAD, FFD, mesh (coordinates, connectivity
  and boundary hashes plus the byte-exact restart digest), effective snappy recipe,
  solver image, flow settings, acceptance policy and reference. A change of any of
  these invalidates the certificate and leaves the seed usable
  (`acceptance.seed.usable`, `qualification: seed_only`). Primary restart
  qualification and the adjoint outcome are separate fields of the certificate.

**What is hashed.**
- Mesh part hashes use decompressed bodies, so header `location` lines and `.gz`
  packaging do not matter. The directory digest equals
  `validation_recovery.content_digest`, so existing checkpoint digests such as
  `0bdba560…` are unchanged.
- The recipe is the effective `snappyHexMeshDict` hash (the mesher's own
  `mesh_refinement.json` when archived, else derived from the template and
  offset) plus `blockMeshDict`, `surfaceFeatureExtractDict`, `createPatchDict`
  and `extrudeMeshDict`. At offset 0 the effective dictionary is the template, so
  editing the template with the offset still 0 now changes the recipe. The
  offset-only check could not see that.
- The solver is `SOLVER_IMAGE_ID` when the launcher exports it (`basis: observed`),
  otherwise the recorded expected image of `handoff/environment.json`
  (`basis: recorded_expected`, an expectation, not an observation).
- The flow settings are the OpenFOAM dictionaries and `0.orig`. The policy is the
  primal stopping contract, the frozen study policy and `PRIMARY_CAPTURE_CL_TOLERANCE`.
  The reference is `reference/analytic_cad` plus the frozen anchor.
  `decomposeParDict` is recorded, but not matched, since it follows the host's rank
  count.
- An unknown value is `None`, is listed in `unknown` and never matches. A
  body-fitted backend has no recipe digest yet, so its certificate is unknown
  and rejected.

**Cache qualification.** `baseline_cache_decision(..., target_identity=` or
`active_case_dir=)` adds an `acceptance` block (seed, certificate decision per
component, coloring, family) and requires a valid certificate. Called as before, the
decision and its keys are unchanged. `robust_validation_workflow.sh` exports
`ACCEPTANCE_CERTIFICATE_POLICY=required` (override only for diagnosis), so the
`baseline-cache-decision` step is strict there. Certificate-less caches, such as
every cache made before T04, are seeds only: the first validation after
this change is fresh. The workflow now also writes `model_identity.json` for the
primary state (pointer in `primary_capture.json`), issues the certificate after a
full validation (pointer in `validation.json`) and binds/invalidates the coloring cache.

**Coloring.** DAFoam names `dRdWColoring_<np>.bin` by MPI size only. A sidecar
`dRdWColoring_identity.json` binds it to a connectivity hash. Status is `absent`,
`valid`, `unbound` (provenance unknown) or `invalid` (topology or files changed).
Only the first two may be reused; the workflow deletes the others after restoring a
mesh. `generate_mesh.sh` still deletes the cache at every remesh.

**Family diagnostics are not identity.** `family_fingerprint` collects wall faces,
cell counts and types, layer coverage, quality, explicit-feature refinement passes,
local face length near the main TE, flap TE and slot, and CAD-to-wall
deviation (each `None` when not available). `classify_family` labels the
2-D wall faces A/B/C/D (main 417 vs ≈232–236; flap 97–99 vs 149–150; offset 0
only; findings 20–21). A label flags a possible topology switch. It does not prove
that two meshes are equivalent (`equivalence_proven` is true only for equal exact
digests) and never proves accuracy (`accuracy_proven` is always false). Equal cell
and wall-face counts with different connectivity are reported as such. A coordinate
change of at most `COORDINATE_DRIFT_TOLERANCE_M = 1e-9 m` is "negligible" for family
diagnostics only (a 1e-12 m ASCII round-off is ~1e-9 of the finest cell). It
never matches an exact restart digest, and certificates compare exact hashes.

Frozen fixtures: `post/fixtures/topology_identity/mesh_families.json` (29 mesher-log
excerpts with the SHA-256 of each full log, plus the exact control mesh hashes),
regenerated by `python3 post/topology/build_family_fixtures.py` from the local
evidence.

## 9. Bounded remote joint continuation (task 2.1, October 8)

`migration/launch_remote_continuation.sh` is the remote counterpart of
`migration/launch_remote_control.sh` for the actual optimization
continuation. It runs from the local case and returns once the detached run
is confirmed:

```bash
# Rehearsal: no Docker, no systemd; writes logs/remote_<label>_dry_run.json
migration/launch_remote_continuation.sh --dry-run joint_continuation_c1 "<purpose>"
# Real launch (task 2.2): writes logs/remote_<label>.json
migration/launch_remote_continuation.sh joint_continuation_c1 "<purpose>"
```

Locally it refuses a modified `reference/analytic_cad` or `handoff/`, an
existing `logs/remote_<label>.json`, a running `dafoam-two-element*` container
and, unless `ALLOW_SHARED_HOST=1`, any other running container. It runs
`migration/check_project.sh`, pushes a fresh checksummed snapshot
(`migration/push_source_snapshot.py`) to
`/home/jony/dafoamRuns/multi-element-<label>-<stamp>` and copies the seed
record (default `logs/analysis/snappy_control_20261005/restart_checkpoint.json`,
override with `SEED_RECORD`). It then runs the host-side
`migration/launch_continuation.sh` in that snapshot. This script:

1. Writes `logs/continuation_host_preflight.json`. It checks the exact handoff
   image, that the container name is unused, that no case container is
   running, at least 64 GiB available RAM (`CONTINUATION_MIN_AVAILABLE_RAM_GIB`,
   minimum 48), 32 GiB free disk, 200000 inodes and at least 16 physical
   cores. A failure is fatal for a launch and only reported in a dry run.
2. Restores `latest_snappy` with recovery inputs (`post/restore_handoff.py`).
3. Overlays the recorded primary checkpoint's `case_state` onto the root
   `constant/polyMesh` and `0/` (`post/seed_primary_state.py --record`). All
   paths come from the record, so the seed is October 5's
   `.../02_joint/remesh_validation/candidates/shape_baseline`.
4. Copies that checkpoint's selected validation stage
   (`stages/current_joint_run_20260901T091641Z/02_joint/remesh_validation/`, 12 MB)
   to the same relative path. Its `validation.json` becomes
   `logs/validated_result.json` byte-for-byte, so `selected_candidate_dir` is
   valid as written. The restored lineage has no `remesh_validation/`, and the
   script refuses to overwrite one.
5. Runs `post/check_continuation_seed.py` (`logs/continuation_seed_check.json`,
   fatal on failure). It checks that:
   - the report is the selected October 5 report: restartable, full tier,
     adjoint succeeded, CL 3.3946931488;
   - the root mesh digest equals the record, the candidate `case_state` and
     the report's mesh provenance;
   - root fields match the record hashes and the candidate state;
   - root CAD/FFD are byte-identical to the candidate and to `handoff`
     `latest_snappy`;
   - the `cad/geometry.json` angle equals the report and record angles;
   - cumulative `shape_reference` thickness/volume ratios (50/36/1/1 entries,
     not all ones) and the optimization lineage are carried unchanged;
   - `PROFILE_FAIRNESS_ROOT_DIR` resolves to `reference/analytic_cad`, its
     hashes match `reference.json` and the lineage's archived reference;
   - recomputed cumulative curvature ratios against that reference equal the
     archived `profile_regularity.json` (not reset to 1).

   It also reports the seed `0/U` inlet angle, so the first recapture's
   stop-rule class is known in advance.
6. Records the exact launch environment in `logs/continuation_launch_env.json`.
   A dry run stops here.
7. Starts `./launch.sh joint-remesh-continue` and the user systemd monitor
   `dafoam-continuation-<label>-<stamp>` (`migration/watch_run_resources.py`
   with `ExecStopPost` docker stop).

Pinned launch settings (the local launcher rejects `VAR=value` overrides of
them):

| Setting | Value |
| --- | --- |
| Mesh backends | `MESH_BACKEND`, `EXPLORATION_MESH_BACKEND`, `VALIDATION_MESH_BACKEND`, `RECOVERY_VALIDATION_MESH_BACKEND` = `snappy` (or all `mantle` with `CONTINUATION_MESH_BACKEND=mantle` and a Mantle seed, section 15); no cross-mesh audit |
| Optimizer cycle | `JOINT_START_MODE=current`, `REMESH_MAX_MAJOR=3`, `VALIDATION_BASELINE_ONLY=0` |
| MPI | `N_PROCS=16`, `MPI_BIND_TO_CORES=1` |
| Container | `DAFOAM_MEMORY_LIMIT=48g` = swap limit (no swap), 8 GiB shm, name `dafoam-two-element-continuation-<label>`, `AUTO_DASHBOARD=0` |
| Stopping | Production rule: `residual_or_cl`, std 1e-4, slope 1e-7, window 25%, >100 iterations, angle-change rule `residual`, floors off |
| Fairness | `PROFILE_FAIRNESS_ROOT_DIR=reference/analytic_cad` |
| Monitor | 12-hour wall cap from Docker start; stop below 20 GiB free disk or 100000 inodes, or above 20 GiB case size |

`JOINT_MAX_REMESH_CYCLES` defaults to **1** (one cycle of three optimizer
majors plus fresh-mesh validation), so the wall cap never cuts a cycle in
half. It can be overridden, like `PRIMAL_HISTORY_INTERVAL`.

What the run does with this state: `current` mode recaptures the primary
state from the seeded root fields at the CAD angle and requires CL within
0.002 and angle within 0.001° of `validated_result.json`. The seed's inlet
angle is the operating angle, so this is a same-angle solve. It then archives
the report as `00_initial/pre_restart/validated_result.json`, remeshes
(snappy, geometry preserved) and maps fields. Robust validation can reuse the
copied `shape_baseline` as its baseline cache only when the cache-provenance
rules prove byte-identical CAD/FFD and mesh on snappy.

**Dry run on jony3, October 8 (task 2.1; no Docker, no CFD).**
- Snapshot:
  `/home/jony/dafoamRuns/multi-element-joint-continuation-c1-dry-run-20261008T160839Z`
  (73 MB, kept as evidence).
- Records: `logs/remote_joint_continuation_c1_dry_run.json` and
  `logs/joint_continuation_c1_dry_run_launch/`.
- All 15 seed checks passed:
  - mesh `0bdba560…`;
  - report sha `84f05655…` = October 5 selected report;
  - seed inlet angle 14.82286084°, so the recapture is a same-angle solve;
  - curvature ratios 1.59/1.98/1.07/1.39 vs the analytic reference, identical
    to the archived validation;
  - main volume ratio 1.1087, five lineage entries.
- Host preflight failed only on available RAM: 55.1 GiB < 64 GiB, because
  another project's container (`wingopt-dafoam-record_…`) was running. The
  real launch refuses until RAM is available, or until the threshold is
  deliberately lowered with `CONTINUATION_MIN_AVAILABLE_RAM_GIB=48` plus
  `ALLOW_SHARED_HOST=1` (then `timing_comparable=false`).
- No container or unit was created.

## 10. Controlled geometry perturbations (task 3.1, October 8)

`migration/launch_remote_control.sh` accepts an optional
`PRE_LAUNCH_HOOK="<repo-relative script> [args]"`. On the host,
`launch_baseline_audit.sh` runs it after the handoff restore and the
primary-seed overlay, before Docker. It must write
`logs/pre_launch_hook.json`; any failure stops the launch. The launcher
fetches that record into `logs/<label>_launch/` and copies its perturbation
into `logs/remote_<label>.json`. It also now refuses an existing
`logs/remote_<label>.json`.

Perturbation packages live in `perturbations/<label>/`. They are pushed with
the snapshot; `logs/` is not.

1. `post/make_ffd_perturbation.py deform` runs inside the exact solver image,
   because the local pyGeo is built against NumPy 1.x. It sets one
   shape-function DV, e.g. `mainShape[k]=±0.003` m, with the optimizer's own
   FFD and shape functions (`post/export_shapes.build_geometry`).
   - Only the DV-induced displacement is applied to the original points.
     Untouched points and the flap therefore stay byte-identical; pyGeo's
     embedding round trip alone would move them by about 1e-12 m.
   - Cumulative `shape_reference` thickness/volume ratios are multiplied by
     the local pyGeo ratios, never reset.
   - A lineage entry and a `controlled_perturbation` record are added.
2. `post/make_ffd_perturbation.py package` runs locally.
   - It canonicalises the CAD with `cad/generate_geometry.py
     --preserve-profiles`, as the validation mesher will, and requires a
     fixed point. The October 5 CAD/FFD is itself a fixed point.
   - It regenerates the FFD and runs `post/check_profile_regularity.py`
     against `reference/analytic_cad`.
   - It computes the first-order ΔCL from the October 5 CL adjoint
     (`compute_totals`, physical units: dCL per metre).
   - It refuses to package a candidate that fails either check. It writes
     `perturbation.json` with base and perturbed digests.
3. `migration/apply_ffd_perturbation.py <package>` is the hook (standard
   library only). It verifies the package digests. It also verifies that
   **both** the root `cad/`+`FFD/` and the recovery cycle's `base/` still
   hold the recorded checkpoint. It then copies the package into both.
   `robust_validation_workflow.sh` copies `base/` over the root before
   meshing, so the baseline-only validation meshes and validates the
   perturbed shape. Seeded fields are mapped onto the new snappy mesh.

```bash
PRE_LAUNCH_HOOK="migration/apply_ffd_perturbation.py perturbations/topology_perturb_main_p3mm" \
  migration/launch_remote_control.sh topology_perturb_main_p3mm "<purpose>" PRIMAL_HISTORY_INTERVAL=1
```

First +3 mm launch (jony4, 19:29:59 UTC): the hook, the regularity check,
the fresh mesh (17,097 cells, reference family) and `mapFields` completed.
Then the host's user manager stopped (see 7b), and the container was stopped
before solver iteration 1. The record is
`logs/remote_topology_perturb_main_p3mm_aborted1.json`. Relaunch the same
label as plan task 3.1a; the mirror is 3.1b.

Fixed in passing: both remote launchers passed ssh options as
`--ssh-option -o`, which argparse rejects. They now use `--ssh-option=-o`.
Hosts with ssh options (jony4) had never been launched to before.

## 11. Snappy mesh-refinement study (task 3.2, October 8–9)

`MESH_REFINEMENT_LEVEL_OFFSET` (default `0`; allowed `-1`, `0`, `+1`) is read
by `mesh/generate_mesh.sh` and forwarded into Docker by `launch.sh`.
`mesh/snappy_refinement.py` shifts every snappy refinement level by the offset:

| Entry | Template (offset 0) | -1 | +1 |
| --- | --- | --- | --- |
| Explicit feature edges `main.eMesh`/`flap.eMesh` | 6 | 5 | 7 |
| `refinementSurfaces` main/flap (min max) | (5 6) | (4 5) | (6 7) |
| `refinementRegions` nearBody / wake | 4 / 3 | 3 / 2 | 5 / 4 |
| blockMesh background (0.25 m, level 0) | unchanged | unchanged | unchanged |

- **Offset 0 meshes from the unchanged `system/snappyHexMeshDict`** (no
  `-dict` argument), so the reference recipe is byte-identical. A non-zero
  offset writes `logs/mesh_refinement/snappyHexMeshDict` (header names the
  template SHA-256) and runs `snappyHexMesh -dict` on it. Every mesh writes
  `logs/mesh_refinement.json` (offset, effective levels, template and
  effective dict hashes, layer policy). The first line of `logs/mesh.log`
  names the offset and dict.
- **Layers scale consistently without being edited.** `addLayersControls`
  uses `relativeSizes true`, so `finalLayerThickness 0.30`, `minThickness 0.03`
  are fractions of the local surface cell, and `nSurfaceLayers 3` and
  `expansionRatio 1.25` are dimensionless. The layer stack, first-cell height
  and y+ scale by 2^-offset with the surface cells. `nCellsBetweenLevels 3` is
  counted in cells, so the transition buffers scale too. This gives a
  self-similar family near the body. Only the level-0 far field (outside the
  nearBody/wake boxes) stays fixed. The generator refuses a template without
  `relativeSizes true` or with an unexpected number of refinement entries.
- **y+ consequence.** The October 5 mean y+ is 56.6 (min 3.6, max 351). Expect
  roughly 2x that at -1 and 1/2 at +1. The walls use
  `nutUSpaldingWallFunction`, which is valid across the buffer layer, so the
  +1 mesh (min y+ ≈ 2) does not leave the wall-function model's range. The
  near-wall modelling still changes with resolution; report CL per mesh, not
  an extrapolated "mesh-independent" value, unless the three levels are in
  the asymptotic range.
- **Validation candidates** archive `mesh_refinement.json`, and
  `mesh_provenance.json` records `mesh_refinement_level_offset`.
  `baseline_cache_decision` never reuses a cached baseline meshed at another
  offset (`refinement_matches`), even with byte-identical CAD/FFD. Before this
  change, the snappy cache test compared only the root (seed) mesh and could
  have accepted a level-0 cache for a ±1 run.
- `migration/launch_continuation.sh` pins `MESH_REFINEMENT_LEVEL_OFFSET=0`,
  and the remote continuation launcher refuses an override. Continuations
  stay in the reference family.

**Seed/mesh mismatch is explicit.** The seed overlay
(`post/seed_primary_state.py`) still verifies the seed's own mesh digest and
field hashes against the restart record; that is never relaxed. The October 5
seed was meshed at offset 0 (records without `mesh_refinement_level_offset`
count as 0). At offset ±1 the fresh validation mesh cannot match the seed's
digest or family, and the seed fields are only interpolated onto it by
`mapFields cellPointInterpolate`. That makes it a mapped initial condition, not
a same-mesh restart. `launch_baseline_audit.sh` therefore refuses an offset
≠ 0 before Docker (the seed overlay exits 1, or the launcher exits 7 when there is no seed)
unless `AUDIT_ALLOW_SEED_MESH_MISMATCH=1`. With the flag it records the
mismatch in `logs/audit_primary_seed.json` (`mesh_refinement`: `status:
mismatch_recorded`, seed/requested offsets, consequence) and in
`logs/audit_mesh_refinement.json`. `launch_remote_control.sh` fetches the
latter into `logs/remote_<label>.json` (`mesh_refinement`). The mapped
high-lift solve is an angle-change solve (template `0/U` angle), so under
any policy it must end on the residual criterion.

**Mesh-only dry check (no solve):**

```bash
migration/refinement_mesh_check.sh launch    # selection (jony3 preferred), fresh snapshot, detached user unit
migration/refinement_mesh_check.sh status
migration/refinement_mesh_check.sh collect   # -> logs/analysis/refinement_meshes_<UTC date>/
```

On the host, `migration/refinement_mesh_host.sh` restores `latest_snappy`. It
byte-checks root CAD/FFD against the seed candidate's `cad/`/`FFD/` before
and after each mesh. It then runs
`MESH_REFINEMENT_LEVEL_OFFSET=k MESH_GEOMETRY_MODE=preserve N_PROCS=1 ./launch.sh mesh`
for k = -1, 0, +1 in the exact image (container
`dafoam-two-element-refinement-mesh`, 8 GiB, no swap) and keeps each mesh
log, record and polyMesh. `launch.sh` now forwards `MESH_GEOMETRY_MODE`
(default `analytic`, as before); without `preserve`, `./launch.sh mesh`
would regenerate the analytic NACA geometry instead of the seed's.
`post/analyze_refinement_meshes.py` reports, per level:
- the final checkMesh statistics (cells and types, max non-orthogonality,
  skewness, aspect ratio, minimum volume, determinant and concave-cell
  failures, every `***` line);
- snappy layer coverage;
- the 2-D main/flap wall-face fingerprint;
- the wall-cell centre distance and a y+ *estimate* scaled from October 5;
- whether the mesh digest equals the reference `0bdba560…`.

It also renders `mesh_preview_offset_{m1,0,p1}.png` (near body, slot/main
trailing edge, domain).

**Recorded iteration cap (user decision, October 9).** `PRIMAL_ITERATION_CAP`
(integer 1000–20000, unset by default) is honoured only by
`migration/launch_baseline_audit.sh`. Before Docker, it rewrites the single
`endTime` entry of the fresh snapshot's `system/controlDict`
(`post/primal_stopping.set_control_end_time`), and it records the value, the
from/to change and the controlDict SHA-256 in `logs/audit_primal_policy.json`.
That file is copied into `logs/remote_<label>.json` → `primal_policy`. The
stopping guard and `post/analyze_validation.py` read the cap from
`system/controlDict`, so cap rejections and "reached endTime" markers follow
the recorded value. The template, `launch.sh` and all other launchers keep
4000. The refinement controls use 8000 at every level.

The prepared residual-only baseline controls (labels `refine_m1`,
`refine_0`, `refine_p1`) are in `logs/tasks/3.2.md`; none has been launched.

## 12. Run registry and retention plan (task 4.1, October 9)

`migration/run_registry.py` indexes the `multi-element-*` snapshots under a
solver host's `runs_root` (default: the reference host jony3,
`/home/jony/dafoamRuns`). It makes one read-only SSH call that runs a stdlib
collector on the host, then prints a table:

```bash
python3 migration/run_registry.py                      # table
python3 migration/run_registry.py --json               # full index
python3 migration/run_registry.py --update-remote --write-local logs/run_registry_index.json
python3 migration/run_registry.py --retention-plan     # proposal only
python3 migration/run_registry.py --host jony4         # another registered host
```

Per snapshot: created time (from the directory name), `experiment` and
commit from `logs/source_snapshot.json`, container exit state
(`logs/final_docker_inspect*.json`, else `docker inspect` of
`logs/container.id` if the container still exists, else the watchdog's
`exit_code`; `unknown` when none exist, e.g. mesh-only or dry-run snapshots),
`logs/resource_watchdog.json` status, `validated_cl` from
`remesh_validation/validation.json` (a candidate's file if the stage file is
absent; a failed validation is printed as "not validated"), `du -s` size, and
whether `logs/analysis/<slug>*` evidence exists locally.
`--update-remote` is the only write: it replaces `<runs_root>/index.json`.
The index as of October 9 is in `logs/run_registry_index.json`: the two
baseline audits (081454Z: no watchdog, container removed, state unknown;
082018Z: exit 4, not validated), the snappy control (CL 3.394693), the clstop
pilot (3.394719), the residual-history control, the clstop confirmation, the
c1 joint continuation (3.404307, a probe, not promoted), the c1 dry run and
the refinement-mesh snapshot.

`--retention-plan` **never deletes**. It marks a snapshot a candidate only
when its container finished (exit 0, not OOM-killed) *and* compact evidence is
already under `logs/analysis/`; otherwise it says `keep` and why. For
candidates it lists `processor*`, `dRdWColoring_*`, `cold_start_seed`,
`incoming_branch_source` and `branch_source` (grouped, with sizes). Always
kept: `case_state`, CAD/FFD, reports and logs. Today every snapshot is small
(70-140 MiB; the big fields were already reduced), so the reclaimable total is
about 30 MiB; the plan matters for future runs that keep `processor*` and
`dRdWColoring_*`. Any actual removal needs a separate, explicit user decision.
Unit tests: `post/test_run_registry.py` (fixture JSON plus the collector on a
temporary tree).

**Policy (decided October 9):**

- Container states are explicit: `finished` (exit 0), `rejected` (exit 4, the
  workflow's policy rejection of a remeshed baseline, e.g. the -3 mm
  perturbation), `failed` (other exits), `oom`, `running`, `removed` (a
  container id is recorded but Docker no longer has it and no exit was
  recorded, e.g. the first baseline audit stopped by its monitor hook and the
  aborted +3 mm attempt), `no_container` (nothing was launched: dry runs and
  mesh-only steps). `unknown` is reserved for inconsistent records.
- Evidence is attributed by the exact snapshot name found in a
  `logs/analysis/<dir>` JSON record, never by a slug prefix, so an aborted
  attempt's evidence is not credited to its relaunch.
- `--host all` indexes jony1, jony3 and jony4 in one combined index
  (`logs/run_registry_index.json`); `--update-remote` writes each host its
  own `<runs_root>/index.json`. One job of this case at a time still applies.
- Retention: proposals only. A snapshot is a candidate when its state is
  `finished` or `rejected` **and** compact evidence naming it is already under
  `logs/analysis/`. Snapshots holding a registered seed checkpoint
  (`migration/hosts.json` `seed_paths`, i.e. the October 5 control) are
  `protected` and never listed. Removal remains a separate, explicit user
  action per snapshot; there is no bulk-delete tool. At present the plan is
  worth about 30 MiB and no action is taken.

## 13. Bounded topology study launcher (adaptive-topology T06, October 10)

**November 10 operating decision:** computations are pinned to **jony3** by
`migration/hosts.json:compute_host`. Host selection refuses other hosts even when preferred,
and refuses to fall back when jony3 is ineligible. Other registered hosts remain available
for read-only checks and historical evidence. User linger was enabled on jony3 so detached
user services survive SSH disconnection. The last free-disk check failed the 32 GiB
registry floor; no storage threshold was lowered and no files were deleted.

The user withdrew a temporary jony4 selection and requested waiting until
jony3 disk cleanup is done. T08 remains unlaunched. No RAM revision or indexer
stop occurred: the original 32 GiB available-RAM requirement, 16 GiB minimum
container cap and 75% allocation limit remain intact. Wait for the user's
cleanup confirmation, then re-probe jony3 before launching.

Infrastructure only: no mesh, CFD or optimization was run. `migration/launch_topology_study.py`
launches one frozen study manifest (`studies/adaptive_topology/*.json`) as a **detached driver
unit** on one solver host and returns once the monitor confirms it. The driver runs the ordered
cases independently of any chat session or SSH connection. Code: `migration/topology/launch.py`
(workstation), `migration/topology/study.py` (stdlib-only manifest contract, progress, lease,
resource preflight, driver, collector; piped to `python3 -` over SSH and run from the immutable
snapshot copy on the host). Tests: `post/test_topology_study.py` (doubles for ssh/scp, Docker,
systemd, RAM/disk and the clock; the real agent and the real runner `probe_job` run against a
temporary "remote" filesystem).

```bash
python3 migration/launch_topology_study.py --study studies/adaptive_topology/<name>.json \
    --label <unique-label> --record logs/remote_<unique-label>.json [--dry-run [--probe-hosts]]
python3 migration/launch_topology_study.py --resume-record logs/remote_<label>.json --study <same study>
python3 migration/launch_topology_study.py --collect logs/remote_<label>.json [--collect-dir DIR]
```

Exit codes: 0 confirmed/ok; 2 invalid study or arguments; 3 missing prerequisite or existing
record; 4 no eligible host; 5 failed to start; 6 refused (lease, resume, mismatch, preflight);
7 uncertain launch (reconcile with `--resume-record`). Host selection, ssh arguments, exact image
and seed identity reuse `solver_hosts.py`/`hosts.json`; the snapshot reuses
`push_source_snapshot.py` (fresh remote directory, per-file SHA-256 verified on the host).

**Manifest.** Exactly the keys of `studies/adaptive_topology/launcher_template.json` (unknown keys
are refused). `declared_case_count` must equal the listed cases and not exceed `limits.max_cases`,
which is capped per `role` (provisional launcher ceilings, not scientific limits; role `template`
is dry-run only). Pinned: the frozen policy (and its production/diagnostic iteration caps and
resource floors), solver image ID, seed checkpoint record SHA-256, optional recipe and any
`pinned_files`. Checkpoints must be a registered seed (hash-pinned record) or declared as produced
by an earlier case; mutable working-case paths (`0/`, `constant/`, `processor*`...) are refused.
Cases are `stage` (existing `./launch.sh <stage>`, pinned env) or `command` (a fixed `docker run`
with memory == swap limit, `--shm-size`, one thread per rank, MPI core binding), each with wall
cap, attempts, optional iteration cap (above 4000 only with `diagnostic_cap`, at most 8000;
rewritten into the isolated copy's controlDict and recorded), `prepare` argv lists, outputs and
stop conditions. Budgets are explicit: `sum(case wall x attempts) <= solver_budget_seconds`
and `solver_budget_seconds + overhead_seconds <= job_budget_seconds`; both are enforced at
runtime and carried **cumulatively across resumes** (a resume cannot reset them or add attempts).

**Launch sequence** (each step persists the local record first): validate and pin hashes locally;
write the launch-intent record exclusively (`launch_state: intent`, before any external
mutation; an existing record is never overwritten); select a host; scan the solver lease of
every registered host and acquire the selected host's (atomic `mkdir`; re-scan, earliest lease
wins a cross-host race; an unreachable host fails closed unless `--ignore-unreachable-host` is
passed and recorded); push the snapshot and seed record; verify manifest, tree digest and payload
digest on the host; record `launching`; run the idempotent remote `start` (host preflight, one
launch marker per snapshot, `systemd-run --user` unit with an `ExecStopPost` that stops the live
container and finalises the monitor); confirm; record `confirmed`. A disconnect after
`launching` leaves `uncertain`; `--resume-record` then adopts a live driver (no second launch),
starts one if none was ever started, restarts a crashed driver with `--resume`, refuses a live
driver, an unknown driver state or a modified snapshot, and uses the recorded immutable snapshot
(not the possibly edited working tree). A stale lease (terminal or crashed run, or an expired launch
that never started a driver) is archived under `<runs_root>/.topology_study_lease_history/`, never
deleted, and never by stopping anything.

**Progress and reuse.** `study/cases/<id>/status.json` (pending/running/complete/rejected/failed)
is written atomically with a case input hash covering the frozen hashes, source tree, case and its
dependencies' hashes. Completed or rejected cases are immutable and reused only when the hash and
every evidence file hash still match; otherwise the driver refuses (exit 6) without starting
anything. Each attempt runs in a fresh verified copy of the snapshot (`study/work/<case>-a<N>`);
failed attempts, workdirs and logs are kept and a retry gets a new isolated copy. A produced
checkpoint is registered with a tree digest and re-verified before any case uses it. Nothing in
this tooling deletes a checkpoint, workdir, attempt or container.

T06 completion checks (November 10) fixed automatic retries after OOM, including an OOM
discovered during recovery. The driver persists its deterministic container name before launch
and its returned ID immediately afterward. Docker inspection errors fail closed; only an explicit
"no such object/container" permits treating a container as absent. `ExecStopPost` also stops the
recorded container after a driver error has already made the monitor terminal, preserving that
failure verdict. Running-attempt time is saved in budget heartbeats; recovery conservatively
charges the unaccounted interval (including driver downtime), and exhausted budgets prevent a
new attempt. Attempts and their restart evidence remain available for explicit reconciliation.

**Remote monitor** `logs/study_monitor.json` (`monitor_relative_path` in the record): `status`
`starting|monitoring|finished|resource_stopped`, `exit_code`, explicit boolean `oom_killed`,
`case_dir` (the remote snapshot), `label`, heartbeat, cumulative budgets, per-status counts and the
current case/container (there is no single `container_id`: one unit runs several containers). Exit
0 = all cases complete; **4 = completed diagnostic rejection** (a case ended on its declared
diagnostic exit code; scientific meaning is decided by the following analysis task); 5 = a case or
the driver failed; 124 = wall/job/solver budget, disk, inode or study-size stop (`resource_stopped`);
137 = OOM; 143 = unit stopped. Nonterminal or absent monitors never count as completion; the
runner's own `probe_job` is exercised by the tests.

**Resources recorded** (`logs/study_resources.json`, copied into the launch record): ranks and
core binding (`MPI_BIND_TO_CORES=1`, one OMP/BLAS thread, physical cores >= ranks), selected-host
RAM and the memory cap (smaller of the manifest and 75% of available RAM, >= the manifest floor),
swap disabled for the container (swap limit == memory limit; host `SwapTotal` recorded), 8 GiB
shm, free-disk/inode floors, study-size cap, wall caps, and complete solver versus job budgets.
`launch.sh` receives only an allow-listed host environment, so a stray exported variable cannot
change a study.

**Collector** (`--collect`) is read-only: remote `status`, `list-evidence`, `read-tail` and `scp`
reads only. It copies compact allow-listed evidence (json/csv/log/png/svg, per-file and total
caps, log tails, no symlink out of the study), verifies each SHA-256 after copy, never overwrites
and writes `collection.json` under `logs/analysis/adaptive_topology/<label>/collected/<utc>/`.
Restart meshes and fields stay on the host.

**Not exercised.** The real SSH/Docker/systemd path has not run: tests use doubles, and a
dry run needs a study manifest. The first real launch (T08) is the first end-to-end use. Cases that
need the many `launch.sh` environment defaults must declare them in `env`; `command` cases do not
inherit them. The remote driver needs Python >= 3.8 and `systemd-run --user` with linger or a
persistent login on the host (the host probe already checks this).

An interrupted agent task with no recorded exit can be explicitly reconciled using
`./tasks/run_adaptive_topology.sh reconcile-agent --attempt-id ID --reason TEXT`.
The runner lock excludes an active original runner. All normal signature, result, evidence,
scientific and command gates run; recorded process failures cannot use this path. Completion
keeps the original process exit unknown and writes a checksummed `reconciliation.json` receipt.
It completes only that task, without starting the next one. This is separate from `adopt`,
which handles remote job launch records.

## 14. Fixed-connectivity derivative study (adaptive-topology T07, November 10)

Preparation only: no mesh, CFD, optimization or remote job was run. The study is ready for the T08 job task
(`./tasks/run_adaptive_topology.sh advance` launches it). It verifies the adjoint objective and critical
constraint derivatives by scaled central finite differences on the **October 5 snappy mesh deformed only by
pyGeo + IDWarp**. No snappyHexMesh, blockMesh or mapFields runs anywhere in the study.

| File | Role |
| --- | --- |
| `studies/adaptive_topology/derivatives_design.json` | Frozen scientific contract: directions, physical step ladders, responses, noise model, acceptance (policy numbers unchanged), budget and stop rules. |
| `studies/adaptive_topology/derivatives.json` | T06 launcher manifest generated from the design; do not edit by hand. |
| `post/topology/derivatives.py` | Design/manifest builder, offline FFD mapping, case prepare/run (study steps), DAFoam log parser, policy classification, phase gates and offline analyzer (stdlib only). |
| `runScript.py -task derivative_point / derivative_totals` | Sets physical DVs (checkpoint base + increment), runs both scenarios and records the unscaled responses, applied DVs, the pyGeo FFD displacement and the design-surface motion. The totals task adds the complete optimizer Jacobian in physical units (`driver_scaling=False`). |
| `workflow.sh derivative-point / derivative-totals` | The same `run_mpi` as production: fresh decomposition and MPI core binding. |
| `post/test_topology_derivatives.py` | 39 tests: contract, mapping, log parsing, classification, fake-solver studies and the real T06 driver with doubles. |

**Experiment (47 design evaluations, at most 48; 1 adjoint task; 53 cases).**
- Every evaluation is a fresh process. Host `prepare` restores the October 5 seed (`polyMesh` + `0/`) with
  `post/seed_primary_state.py`, verified against the checkpoint record. It copies the pinned CAD/FFD
  (`handoff/restart/latest_snappy/candidate`, byte-identical to the checkpoint) and records the seed digests.
- Each evaluation runs `high_lift` then `stall_probe` with `PRIMAL_STOP_POLICY=residual` (1e-7).
- Solver cases use the **recorded 8000 diagnostic cap** (rewritten only in each isolated copy). Production
  `endTime` stays 4000.
- The environment repeats the production optimizer cycle settings explicitly: initial trust radii as bounds,
  `PROFILE_FAIRNESS_REFERENCE_DIR=reference/analytic_cad`, and `BASELINE_AOA` = the checkpoint angle.
  Command cases do not inherit `launch.sh` defaults, so these must be declared.
- Order: base; adjoint; `mainShape[10]` ±0.75/1.5/3 mm (smallest pair first); two return-path noise cases;
  gate. Then `flapShape[5]` ±0.5/1/2 mm; AOA ±0.0625/0.125/0.25°; `flapRotation` ±0.125/0.25/0.5°;
  `flapTranslation` x ±0.5/1/2 mm and y ±0.25/0.5/1 mm; the c1 step normalised to unit trust utilisation
  ±0.04/0.08/0.16. Each direction ends with a gate.
- Each noise case solves ±3 mm (identical-start repeat), then x0 again in the same process from that state
  (path-noise sample). The per-solve noise is u_R = max(prior, measured range); a smaller measurement never
  loosens a prior.
- Planned CL signals from the saved October 5 adjoint all exceed the meaningful threshold (noise-to-signal
  0.001–0.065 against the 0.1 maximum). Verification to 5 % additionally needs noise-to-signal ≲ 0.025, so the
  smallest pairs mainly support the result; the two larger levels can verify it.
- Responses: CL; stall-probe margin; main/flap separation; slot GeoGrad KS and perimeter; thickness, volume,
  cumulative fairness and FFD second-difference constraints; mesh-quality KS (monitored).

**Gates within the run.**
- A case is rejected (diagnostic exit 4: a data gap, not a failure) if any of the following holds:
  - a solve is not residual-converged;
  - DAFoam `checkMesh` on the deformed mesh does not print `Mesh OK.`, or its thresholds differ;
  - the domain bounding box changed (farfield or symmetry planes moved);
  - `constant/polyMesh` changed, or remeshing output appears in the log;
  - the applied DVs differ from the request;
  - the pyGeo FFD displacement differs from the expected shape-function or rigid-flap mapping;
  - the design surface moved out of plane;
  - the log does not contain exactly two primal solves per leg.
- Prepare/environment/infrastructure problems fail the case (exit 5), which stops the study.
- The study stops if `base` or `adjoint` is rejected or failed.
- A phase gate exits 4 and stops later phases on clear disagreement of CL or the stall margin, or when every
  evaluation of the phase was rejected. Completed phases are retained.
- The gates are execution controls. **T09** recomputes independently and owns the go/no-go
  (`logs/analysis/adaptive_topology/derivatives/summary.json`).

```bash
python3 post/topology/derivatives.py build-design --check && python3 post/topology/derivatives.py build-manifest --check
python3 migration/launch_topology_study.py --study studies/adaptive_topology/derivatives.json \
    --label <label> --record logs/remote_<label>.json --dry-run          # T08 launches without --dry-run
python3 migration/launch_topology_study.py --resume-record logs/remote_<label>.json \
    --study studies/adaptive_topology/derivatives.json                  # same frozen snapshot only
python3 migration/launch_topology_study.py --collect logs/remote_<label>.json
python3 post/topology/derivatives.py analyze --collected logs/analysis/adaptive_topology/<label>/collected/<utc> \
    --output logs/analysis/adaptive_topology/derivatives/t07_tool_assessment.json
```

**Budget.** The case wall caps total 17,850 s: 43 × 330 s evaluations, 2 × 600 s noise cases, 1,200 s for the
adjoint and 7 × 180 s for the gates. The solver budget is 19,800 s and the job budget 21,600 s (6 h). Each case
has one attempt; a failed case cannot be retried inside the same frozen study. Measured basis: ≤0.018 s per
primal iteration at 16 ranks (T01/task 1.6; October 5 strict solve 1,245 iterations in ~14.5 s on jony3).

**Not exercised.** The new `runScript.py` tasks have not run in the solver image. The OpenMDAO calls were
checked against a real local OpenMDAO 3.43 problem; the image pins 3.45.0 and pyGeo 1.17.0. pyGeo attribute
access (`FFD.coef`, `origFFDCoef`, `DV_listLocal`) is guarded: if unavailable it is flagged as unverified, not
fatal. The offline FFD/shape-function mapping and the pyGeo-produced ±3 mm record agree for `mainShape[10]` =
FFD (6,0,·). T08 is the first real run.

The jony3 free-disk floor (32 GiB, last recorded availability about 19.4 GiB)
blocks launch until space is freed. The user will report when cleanup is done;
wait for that confirmation and re-probe before launching. The temporary jony4
selection was withdrawn; all original RAM requirements remain unchanged.

**T08/T09 outcome (November 10).** T08 stopped after `gate-main10` (exit 4). The cause: under the
production IDWarp setup, the exact-nominal bounding-box gate rejects every deformed case. DAFoam passes
only the wall patches to IDWarp, so the farfield moves by about 1.07× the largest surface displacement. T09
returned a no-go gate. Before any relaunch:
- amend this gate, or pin the farfield, by explicit decision;
- re-prepare the study as a new version (`invalidate T07` through the runner).

The frozen study cannot be resumed with changed gates. Findings section 25 has the details and the
recommended no-CFD derivative-chain check.

**No-CFD chain diagnostic (November 11, scope change).** `post/topology/chain_check.py` runs in the exact
image, in a copy of a prepared case: `mpirun -np 16 python post/topology/chain_check.py --output ...
[--stages A,B,C,D,W]`. It never solves. The launch and collect scripts used on jony3 are in
`logs/analysis/adaptive_topology/chain_check/`. Findings section 26 has the results. Any repair of IDWarp,
the FFD or the scenario context must be re-verified with this tool before the study is re-prepared.
The repaired defaults are `IDWARP_USE_ROTATIONS=0` and `ENABLE_SKEWNESS_CONSTRAINT=0`. The old warp needs
an explicit `IDWARP_USE_ROTATIONS=1`. `cad/generate_geometry.py --ffd-only --cad-dir DIR --ffd-output FILE`
regenerates only a separated FFD.

## 15. Mantle mesh backend (December 5)

`MESH_BACKEND=mantle` is a third production mesher, next to `snappy` (the active reference) and
`body_fitted_full_quad`. It is selected like the others (`MESH_BACKEND`, `EXPLORATION_MESH_BACKEND`,
`VALIDATION_MESH_BACKEND`, `AUDIT_MESH_BACKEND`); `mesh/generate_mesh.sh` hands over to
`mesh/generate_mantle_mesh.sh`. Choosing it for a run is a user decision; the reference stays snappy.

- **Mesher.** The Mantle 2-D prototype `sfhm2d_v7.py` is vendored unmodified in `mesh/mantle/vendor/` with its
  Apache-2.0 `LICENSE`/`NOTICE` and `PROVENANCE.json` (upstream commit `b7e598e`, file SHA-256). The backend
  refuses to run if a vendored digest differs. `mesh/mantle/mesh_mantle.py` replaces geometry input, polyMesh
  writer and square quadtree at run time (port of `studies/mesh_study/mesh_mantle.py` and
  `studies/cfd_validity/mantle_family.py`). It needs numpy and scipy only.
- **Geometry.** Mantle reads `cad/main.dat` and `cad/flap.dat` after `cad/generate_geometry.py`; these are the
  contours snappy receives as STL. With `MESH_GEOMETRY_MODE=preserve` they are the candidate's deformed
  profiles.
- **Domain.** Mantle meshes the reference block −8..12 × ±6 m (5 × 3 roots of 4 m, far-field cell 0.25 m).
  `mesh/mantle/ring_blockmesh.py` builds a graded blockMesh ring out to ±`MESH_DOMAIN_HALF` m (default 100;
  `reference` keeps the block alone). The ring is joined with `stitchMesh -perfect`; a face-count mismatch
  rejects the mesh, because integral stitching crashes on these one-cell meshes. Final patches: `main`, `flap`
  (wall), `sym` (symmetry), `inout` (patch).
- **Refinement.** `MANTLE_REFINEMENT_OFFSET` 0, 1 or 2 divides all near-body sizes by 2^k. The base grade is
  0.18, or 0.20 at +2 so that the outer edge still reaches 0.25 m. −1 is refused (arrowhead cell at the blunt
  main trailing edge). `MANTLE_GRADE` overrides the base grade.
- **Records.** `logs/mesh_refinement.json` holds the offset, all effective settings, the domain, the SHA-256 of
  every backend file and `recipe_sha256`. It is archived with each candidate, like the snappy record. Step
  logs, `mantle_info.json` and `meshinfo.json` are kept in `logs/mantle_mesh_current/`. `mesh.log` concatenates
  all steps and contains the `Mantle : sfhm2d_v7` marker that proves the backend.
- **Provenance and certificates.** `post/validation_recovery.py` proves Mantle from that marker. As for snappy,
  the cache needs the exact active mesh, plus the same `MANTLE_REFINEMENT_OFFSET`. `post/topology/identity.py`
  gives Mantle a real recipe digest: the archived record when present, otherwise one derived from the current
  backend files, offset, `MESH_DOMAIN_HALF` and `MANTLE_GRADE`. Mantle meshes are never labelled with the
  snappy wall-face family table. Snappy records are unchanged.
- **Continuation.** `CONTINUATION_MESH_BACKEND=mantle` (with `CONTINUATION_MANTLE_REFINEMENT_OFFSET`,
  `CONTINUATION_MESH_DOMAIN_HALF`) needs an explicit `SEED_NAME`/`SEED_RECORD` whose record says
  `mesh_backend: mantle`. No such checkpoint exists yet. The seed checks still require the handoff CAD.
- **Verified on jony1** (exact image, one core per mesh, October 5 CAD, `preserve`):

  | Run | Cells | Main/flap wall faces | Time |
  | --- | --- | --- | --- |
  | Base | 30 170 | 422/155 | about 1.2 min |
  | +1 | 63 475 | 843/313 | about 4 min |
  | `preserve` remesh of the +3 mm main perturbation | 30 177 | 422/155 | about 1.2 min |

  The base and +1 counts equal the CFD-validity study meshes `m_d100_o0`/`m_d100_p1`. The base points are
  byte-identical to `m_d100_o0`; face order differs because renumbering now succeeds. Repeated runs give
  identical mesh digests. checkMesh fails the same two checks as snappy and the study: small determinant on
  every cell (2-D extrusion, findings section 22) and concave cells (884 at base). Max non-orthogonality is
  40° at base and 53° at +1; max skewness is 1.74 and 1.44. Evidence:
  `jony1:/home/jony/dafoamRuns/codex_mantle_backend_20261204T234017Z/`.
- **Not established.** This backend has not yet run a DAFoam primal, an adjoint or an IDWarp deformation on a
  Mantle mesh. The study ran the same meshes. In that study, Mantle +1 at 14.82° diverged with the
  compressible model. The T07/T08 derivative study keeps its snappy reference bounding box and does not apply
  to Mantle meshes.
