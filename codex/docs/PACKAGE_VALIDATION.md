# Handoff packaging checks (2026-09-18)

No optimization, primal/adjoint CFD run, image build, install or multi-gigabyte
image export was started during packaging.

Passed checks:

- Python syntax compilation for the driver, CAD, postprocessing and all mesh
  prototype modules; shell syntax for root/mesh/Docker/migration scripts.
- All 14 lightweight `post/test_*.py` regression scripts (53 unittest cases
  plus the standalone validation-policy assertions).
- Size/SHA-256 verification of all 2,334 generated payload files.
- Checkout of only the Git-indexed project into a fresh temporary directory:
  verify the bundle, restore the latest snappy checkpoint, materialize its
  interrupted-cycle recovery inputs, then switch to the body-fitted checkpoint
  using timestamped non-destructive working-state backup.
- Confirmed CAD generation source survives restoration, and CAD/FFD/0/polyMesh/
  recovery HST/backup directories exist in the temporary checkout.
- Read-only installed Docker-image inventory; GitHub remote read access.
- Scoped staging: every staged path is under `codex/`; `0.orig` templates are
  included. Root caches, stage/processor/log directories and unrelated sibling
  modifications are not staged. Scientific payloads retain original bytes;
  their whitespace is not reformatted to satisfy source-code lint checks.

Reproduce static/regression/integrity checks with:

```bash
bash migration/check_project.sh
```

This validates packaging/tool mechanics, **not** the accuracy of CFD results,
new-host solver behavior or completion of the repaired hybrid workflow.
