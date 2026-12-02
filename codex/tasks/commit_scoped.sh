#!/usr/bin/env bash
# Task 0.1: stage and commit only this case's project files (source, tests,
# docs, compact JSON records), never caches, tarballs or working-case state.
# Shows the staged summary and asks for confirmation before committing.
set -euo pipefail
case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$case_dir"
branch="$(git rev-parse --abbrev-ref HEAD)"
echo "Branch: $branch"
if [[ "$branch" == "master" || "$branch" == "main" ]]; then
    echo "Refusing to commit on the default branch; switch to the handoff branch first." >&2
    exit 2
fi
bash migration/check_project.sh >/dev/null

# Tracked modifications inside the case, plus the new tooling/docs. Compact
# JSON analysis records are allowed; evidence tarballs and extracted evidence
# trees stay out of Git (handoff/ holds the curated bundle).
git add -u -- .
git add -- migration/*.sh migration/*.py post/*.py tasks/ docs/ HANDOFF.md AGENTS.md README.md 2>/dev/null || true
for record in logs/remote_*.json logs/*_source_snapshot.json logs/analysis/*/analysis.json \
              logs/analysis/*/restart_checkpoint.json logs/analysis/*/comparison.json \
              logs/analysis/*/verification.json logs/analysis/*/evidence_manifest.json; do
    [[ -f "$record" ]] && git add -f -- "$record"
done
git reset -q -- 'logs/analysis/*/evidence' 'logs/analysis/*/*.tar.gz' 2>/dev/null || true

echo "--- staged ---"
git diff --cached --stat -- . | tail -n 40
staged_outside="$(git diff --cached --name-only | grep -v '^codex/' || true)"
if [[ -n "$staged_outside" ]]; then
    echo "Files outside codex/ are staged; unstaging them:" >&2
    printf '  %s\n' $staged_outside >&2
    git reset -q -- $staged_outside
fi
if git diff --cached --quiet; then echo "Nothing to commit."; exit 0; fi
read -r -p "Commit these files? [y/N] " answer
[[ "$answer" =~ ^[Yy]$ ]] || { echo "Aborted; files remain staged."; exit 0; }
git commit -q -F - <<'MSG'
Snappy reference, native CL stopping pilot and remote run tooling

- October 5: cache-provenance fix, cross-backend gain arithmetic, bounded
  remote baseline audit launcher and resource monitor; Gmsh audit rejected,
  fresh snappy control validated (CL=3.3946931488) and selected as reference.
- October 7: CL-only convergence reporting and native residual_or_cl primal
  stopping; pilot run shows the probe falsely converging (findings 17), so the
  rule must be recalibrated before optimization.
- Tooling: checksummed source snapshot push, hash-verified primary seed
  overlay, remote control launcher, task plan runner (tasks/).

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>
MSG
git log --oneline -1
echo "Committed on $branch. Push when ready: git push origin $branch"
