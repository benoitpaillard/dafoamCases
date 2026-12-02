#!/usr/bin/env python3
"""Fixture harness proving post/workflow_steps.py equals the former heredocs.

Task 4.3 moved every ``python - ... <<'PY'`` heredoc of
robust_validation_workflow.sh and iterative_joint_workflow.sh into a named
step of ``post/workflow_steps.py``.  The pre-refactor scripts are frozen in
``post/fixtures/workflow_steps/before/``; their heredoc bodies are the legacy
reference implementations.

* ``record`` runs every legacy heredoc on the fixture cases and stores exit
  code, stdout, stderr and the SHA-256 of every file left in the case tree in
  ``expected.json``.  It was run once on the unmodified heredocs.
* ``check [--ids ...] [--mode legacy|step|both]`` re-runs the legacy bodies
  and/or the new ``python -m workflow_steps`` steps and lists every case that
  differs from the record; ``post/test_workflow_steps.py`` asserts none does.
* ``prove-rewrite`` shows that the current scripts are exactly the frozen
  scripts with each heredoc replaced by a ``workflow_step`` call carrying the
  same shell arguments (bash control flow untouched).
* ``collect-inputs`` copied the fixture inputs from the local, git-ignored
  ``logs/analysis/*/evidence`` trees (provenance in ``inputs/SOURCES.json``).

Temporary case paths are normalized to ``{TMP}``.  A Python traceback is
compared by its final line only (exception type and message), since the frame
lines necessarily differ between ``<stdin>`` and the module.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

CASE_DIR = Path(__file__).resolve().parent.parent
POST_DIR = CASE_DIR / "post"
FIXTURES = POST_DIR / "fixtures/workflow_steps"
BEFORE = FIXTURES / "before"
INPUTS = FIXTURES / "inputs"
EXPECTED = FIXTURES / "expected.json"
SCRIPTS = ("robust_validation_workflow.sh", "iterative_joint_workflow.sh")
SCRIPT_KEYS = {"robust_validation_workflow.sh": "rvw", "iterative_joint_workflow.sh": "ijw"}

# Every heredoc of the frozen scripts, in order: (line of the <<'PY' marker,
# step name, literal arguments appended after the original shell arguments).
HEREDOC_STEPS = {
    "robust_validation_workflow.sh": (
        (84, "check-validation-controls", ()),
        (132, "baseline-cache-dir", ()),
        (174, "baseline-cache-decision", ()),
        (198, "mark-reused-baseline", ()),
        (405, "record-primary-exit-status", ()),
        (416, "record-mesh-provenance", ()),
        (483, "write-premesh-rejection", ()),
        (502, "write-mesh-rejection", ()),
        (585, "strict-retryable", ()),
        (603, "mark-screening-passed", ()),
        (655, "cold-diagnostic-state", ()),
        (716, "finalize-full-validation", ()),
        (781, "mark-screening-failed", ()),
        (817, "json-field", ("CL",)),
        (843, "validated-base-lift", ()),
        (893, "rank-failed-targets", ()),
        (902, "candidate-optimizer-cl", ()),
        (919, "bisection-fraction", ()),
        (924, "fraction-tag", ()),
        (929, "interpolate-cl", ()),
        (961, "fraction-tag", ()),
        (972, "interpolate-cl", ()),
        (999, "best-candidate-cl", ()),
        (1031, "needs-alternate-recovery", ()),
        (1052, "write-recovery-report", ()),
        (1074, "rank-finalists", ()),
        (1099, "finalist-identity", ()),
        (1130, "select-restartable-candidate", ()),
        (1165, "finalize-selection", ()),
    ),
    "iterative_joint_workflow.sh": (
        (137, "check-fairness-controls", ()),
        (154, "check-trust-controls", ()),
        (169, "check-mesh-violation-limit", ()),
        (405, "record-primary-exit-status", ()),
        (671, "json-field", ("validated_cl",)),
        (677, "json-field", ("candidate_iteration",)),
        (683, "json-field", ("selected_candidate_dir",)),
        (704, "fairness-limit-summary", ()),
        (719, "validated-separation", ()),
        (735, "write-separation-guard", ()),
        (760, "update-trust-windows", ()),
        (800, "json-text-int", ("shape_window_active",)),
        (814, "json-text-int", ("envelope_expanded",)),
        (820, "json-text-field", ("aoa_max",)),
        (826, "json-text-field", ("flap_max",)),
        (832, "cycle-improvement", ()),
        (853, "below-tolerance", ()),
    ),
}

# Digests of the scripts right after the task 4.3 extraction.  While a script
# still has this digest the full-text rewrite proof runs in the unit test;
# after a later intentional edit only the call-site check applies.
EXTRACTED_SHA256 = {
    "robust_validation_workflow.sh": "62714658d3cc34086c4c4f81865397edc2d05f076326da9bd7a98103c752ca0d",
    "iterative_joint_workflow.sh": "646bedb9869d26a1040253dd0fba74c3c705117b33527d7c3342643e7c4fd278",
}

HELPER_ANCHOR = 'cd "$case_dir"'
HELPER_BLOCK = (
    "",
    "# Python steps formerly embedded here as heredocs: post/workflow_steps.py.",
    "workflow_step() {",
    '    PYTHONPATH="$case_dir/post" python -m workflow_steps "$@"',
    "}",
)
MARKER = "<<'PY'"
INVOCATION = re.compile(r"(PYTHONPATH=post )?python -(?=\s|$)")


@dataclass(frozen=True)
class Heredoc:
    script: str
    heredoc_id: str
    marker_line: int          # 1-based line of the <<'PY' marker
    step: str
    extra_args: tuple
    pythonpath_post: bool
    body: str
    shell_args: tuple         # shlex tokens of the original arguments


def _command_start(lines, marker):
    start = marker
    while start > 0 and lines[start - 1].endswith("\\"):
        start -= 1
    return start


def _invocation(lines, start, marker):
    found = []
    for index in range(start, marker + 1):
        found.extend((index, match) for match in INVOCATION.finditer(lines[index]))
    if len(found) != 1:
        raise ValueError(f"expected one python invocation before line {marker + 1}, found {len(found)}")
    return found[0]


def extract_heredocs(script, text=None):
    """Return the ordered heredocs of a frozen script, checked against the map."""
    if text is None:
        text = (BEFORE / f"{script}.before").read_text(encoding="utf-8")
    lines = text.split("\n")
    markers = [index for index, line in enumerate(lines) if MARKER in line]
    expected = HEREDOC_STEPS[script]
    if [index + 1 for index in markers] != [line for line, _, _ in expected]:
        raise ValueError(f"{script}: heredoc markers moved: {[index + 1 for index in markers]}")
    heredocs = []
    for marker, (line, step, extra) in zip(markers, expected):
        end = marker + 1
        while lines[end] != "PY":
            end += 1
        start = _command_start(lines, marker)
        row, match = _invocation(lines, start, marker)
        command = " ".join(
            [lines[row][match.end():].rstrip("\\")]
            + [item.rstrip("\\") for item in lines[row + 1:marker + 1]]
        )
        command = command.split(MARKER, 1)[0]
        heredocs.append(Heredoc(
            script=script,
            heredoc_id=f"{SCRIPT_KEYS[script]}-{line:04d}",
            marker_line=line,
            step=step,
            extra_args=tuple(extra),
            pythonpath_post=bool(match.group(1)),
            body="\n".join(lines[marker + 1:end]) + "\n",
            shell_args=tuple(shlex.split(command)),
        ))
    return heredocs


def all_heredocs():
    return {item.heredoc_id: item for script in SCRIPTS for item in extract_heredocs(script)}


def rewrite_script(script, text=None, replace_ids=None):
    """Mechanically replace heredocs by ``workflow_step`` calls.

    The command text before the invocation and every shell argument stay
    verbatim; ``python -`` becomes ``workflow_step STEP``, the marker becomes
    the literal extra arguments, the body and terminator are removed and a
    closing ``)`` line after the terminator joins the command line.
    """
    if text is None:
        text = (BEFORE / f"{script}.before").read_text(encoding="utf-8")
    heredocs = extract_heredocs(script, text)
    lines = text.split("\n")
    markers = [index for index, line in enumerate(lines) if MARKER in line]
    replaced = 0
    for marker, heredoc in reversed(list(zip(markers, heredocs))):
        if replace_ids is not None and heredoc.heredoc_id not in replace_ids:
            continue
        replaced += 1
        end = marker + 1
        while lines[end] != "PY":
            end += 1
        start = _command_start(lines, marker)
        row, match = _invocation(lines, start, marker)
        lines[row] = (lines[row][:match.start()] + f"workflow_step {heredoc.step}"
                      + lines[row][match.end():])
        suffix = "".join(f" {value}" for value in heredoc.extra_args)
        lines[marker] = lines[marker].replace(f" {MARKER}", suffix, 1)
        follow = end + 1
        if follow < len(lines) and lines[follow].lstrip().startswith(")"):
            lines[marker] = lines[marker].rstrip() + lines[follow].lstrip()
            del lines[marker + 1:follow + 1]
        else:
            del lines[marker + 1:end + 1]
    if replaced:
        anchor = lines.index(HELPER_ANCHOR)
        lines[anchor + 1:anchor + 1] = list(HELPER_BLOCK)
    return "\n".join(lines)


CALL = re.compile(r"\bworkflow_step\s+([a-z][a-z-]*)")


def call_sites(text):
    """Ordered (step, argument tokens) of every workflow_step call in a script."""
    logical = text.replace("\\\n", " ")
    sites = []
    for line in logical.split("\n"):
        if line.lstrip().startswith("#") or "workflow_step()" in line:
            continue
        for match in CALL.finditer(line):
            lexer = shlex.shlex(line[match.end():], posix=True, punctuation_chars=True)
            lexer.whitespace_split = True
            arguments = []
            for token in lexer:
                if token and set(token) <= set("();<>|&"):
                    break
                arguments.append(token)
            sites.append((match.group(1), tuple(arguments)))
    return sites


# -- running legacy heredocs and new steps ---------------------------------

def _base_env():
    env = {key: value for key, value in os.environ.items()
           if key not in ("PYTHONPATH", "MESH_REFINEMENT_LEVEL_OFFSET", "PYTHONSAFEPATH")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _materialize(root, setup):
    for action in setup:
        kind, *values = action
        if kind == "copy":
            source, target = values
            target_path = root / target
            target_path.parent.mkdir(parents=True, exist_ok=True)
            source_path = INPUTS / source
            if source_path.is_dir():
                shutil.copytree(source_path, target_path, dirs_exist_ok=True)
            else:
                shutil.copyfile(source_path, target_path)
        elif kind == "write":
            target, content = values
            (root / target).parent.mkdir(parents=True, exist_ok=True)
            (root / target).write_text(content.replace("{TMP}", str(root)), encoding="utf-8")
        elif kind == "mkdir":
            (root / values[0]).mkdir(parents=True, exist_ok=True)
        else:
            raise ValueError(f"unknown setup action {kind}")


def _expand(value, root):
    if value.startswith("@text:"):
        return (INPUTS / value[len("@text:"):]).read_text(encoding="utf-8").rstrip("\n")
    return value.replace("{TMP}", str(root))


def _normalize_text(text, root):
    text = text.replace(str(root), "{TMP}")
    if "Traceback (most recent call last):" in text:
        lines = [line for line in text.splitlines() if line.strip()]
        text = "<traceback> " + lines[-1] + "\n"
    return text


def _tree_digest(root):
    files = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_dir():
            if not any(path.iterdir()):
                files[relative + "/"] = "<empty dir>"
            continue
        data = path.read_bytes().replace(str(root).encode(), b"{TMP}")
        files[relative] = hashlib.sha256(data).hexdigest()
    return files


def run_case(case, heredoc, mode):
    """Run one fixture case with the legacy heredoc or the new step."""
    root = Path(tempfile.mkdtemp(prefix=f"wfstep_{mode}_"))
    try:
        _materialize(root, case["setup"])
        arguments = [_expand(value, root) for value in case["args"]]
        env = _base_env()
        env.update(case.get("env", {}))
        if mode == "legacy":
            command = [sys.executable, "-", *arguments]
            if heredoc.pythonpath_post:
                env["PYTHONPATH"] = "post"
            stdin = heredoc.body
        elif mode == "step":
            command = [sys.executable, "-m", "workflow_steps", heredoc.step,
                       *arguments, *heredoc.extra_args]
            env["PYTHONPATH"] = str(POST_DIR)
            stdin = ""
        else:
            raise ValueError(mode)
        result = subprocess.run(command, input=stdin, cwd=CASE_DIR, env=env,
                                capture_output=True, text=True, timeout=120)
        return {
            "heredoc": heredoc.heredoc_id,
            "exit_code": result.returncode,
            "stdout": _normalize_text(result.stdout, root),
            "stderr": _normalize_text(result.stderr, root),
            "files": _tree_digest(root),
        }
    finally:
        shutil.rmtree(root, ignore_errors=True)


def load_expected():
    return json.loads(EXPECTED.read_text(encoding="utf-8"))


def record(force=False):
    from workflow_steps_cases import build_cases

    if EXPECTED.exists() and not force:
        raise SystemExit(f"{EXPECTED} exists; the record is made once from the legacy heredocs (--force to redo)")
    heredocs = all_heredocs()
    cases = build_cases()
    results = {}
    for case in cases:
        results[case["id"]] = run_case(case, heredocs[case["heredoc"]], "legacy")
    missing = sorted(set(heredocs) - {case["heredoc"] for case in cases})
    if missing:
        raise SystemExit(f"heredocs without fixture cases: {missing}")
    payload = {
        "description": "Outputs of the pre-refactor heredocs on the fixture cases (task 4.3).",
        "python": sys.version.split()[0],
        "before_sha256": {
            script: hashlib.sha256((BEFORE / f"{script}.before").read_bytes()).hexdigest()
            for script in SCRIPTS
        },
        "cases": results,
    }
    EXPECTED.write_text(json.dumps(payload, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"recorded {len(results)} cases over {len(heredocs)} heredocs")


def _differences(result, expected):
    fields = [name for name in ("exit_code", "stdout", "stderr") if result[name] != expected[name]]
    changed = sorted(path for path in set(result["files"]) | set(expected["files"])
                     if result["files"].get(path) != expected["files"].get(path))
    return fields + [f"file:{path}" for path in changed]


def check(heredoc_ids=None, modes=("legacy", "step"), workers=None):
    """Compare legacy heredocs and/or new steps with the record.

    Returns ``[(case id, mode, differing fields)]``; empty means byte-identical.
    """
    from workflow_steps_cases import build_cases

    expected = load_expected()["cases"]
    heredocs = all_heredocs()
    cases = build_cases()
    problems = []
    if heredoc_ids is None:
        missing = sorted(set(expected) - {case["id"] for case in cases})
        added = sorted({case["id"] for case in cases} - set(expected))
        problems += [(case_id, "record", ["case removed"]) for case_id in missing]
        problems += [(case_id, "record", ["case not recorded"]) for case_id in added]
    else:
        unknown = set(heredoc_ids) - set(heredocs)
        if unknown:
            raise ValueError(f"unknown heredoc ids: {sorted(unknown)}")
        cases = [case for case in cases if case["heredoc"] in heredoc_ids]
    jobs = [(case, mode) for case in cases if case["id"] in expected for mode in modes]
    workers = workers or min(8, os.cpu_count() or 1)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = pool.map(lambda job: run_case(job[0], heredocs[job[0]["heredoc"]], job[1]), jobs)
        for (case, mode), result in zip(jobs, results):
            differences = _differences(result, expected[case["id"]])
            if differences:
                problems.append((case["id"], mode, differences))
    return problems


def prove_rewrite(replace_ids=None):
    """Return a list of scripts whose text differs from the mechanical rewrite."""
    differences = []
    for script in SCRIPTS:
        expected = rewrite_script(script, replace_ids=replace_ids)
        current = (CASE_DIR / script).read_text(encoding="utf-8")
        if expected != current:
            differences.append(script)
    return differences


# -- evidence collection (needs the local, git-ignored logs/analysis trees) --

EVIDENCE = CASE_DIR / "logs/analysis"


def collect_inputs():
    from workflow_steps_cases import EVIDENCE_FILES, DERIVED_FILES

    sources = {}
    for target, source in EVIDENCE_FILES.items():
        source_path = EVIDENCE / source
        target_path = INPUTS / target
        target_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_path, target_path)
        sources[target] = {"evidence": f"logs/analysis/{source}",
                           "sha256": hashlib.sha256(source_path.read_bytes()).hexdigest()}
    for target, (source, pattern) in DERIVED_FILES.items():
        source_path = EVIDENCE / source
        kept = [line for line in source_path.read_text(encoding="utf-8").splitlines()
                if re.search(pattern, line)]
        (INPUTS / target).parent.mkdir(parents=True, exist_ok=True)
        (INPUTS / target).write_text("\n".join(kept) + "\n", encoding="utf-8")
        sources[target] = {"evidence": f"logs/analysis/{source}", "derived": f"lines matching {pattern!r}",
                           "sha256": hashlib.sha256(source_path.read_bytes()).hexdigest()}
    (INPUTS / "SOURCES.json").write_text(json.dumps(sources, indent=1, sort_keys=True) + "\n",
                                         encoding="utf-8")
    print(f"collected {len(sources)} fixture inputs")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("collect-inputs")
    record_parser = sub.add_parser("record")
    record_parser.add_argument("--force", action="store_true")
    proof = sub.add_parser("prove-rewrite")
    proof.add_argument("--ids", nargs="*", help="only these heredoc ids were extracted so far")
    check_parser = sub.add_parser("check")
    check_parser.add_argument("--ids", nargs="*", help="heredoc ids (default: all cases)")
    check_parser.add_argument("--mode", choices=("legacy", "step", "both"), default="both")
    sub.add_parser("list")
    args = parser.parse_args(argv)
    if args.command == "collect-inputs":
        collect_inputs()
    elif args.command == "record":
        record(force=args.force)
    elif args.command == "prove-rewrite":
        differences = prove_rewrite(set(args.ids) if args.ids is not None else None)
        if differences:
            raise SystemExit(f"not a mechanical heredoc rewrite: {differences}")
        print("current scripts == frozen scripts with heredocs replaced by workflow_step calls")
    elif args.command == "check":
        modes = ("legacy", "step") if args.mode == "both" else (args.mode,)
        problems = check(set(args.ids) if args.ids else None, modes)
        for case_id, mode, differences in problems:
            print(f"MISMATCH {mode} {case_id}: {', '.join(differences)}")
        if problems:
            raise SystemExit(f"{len(problems)} mismatches")
        print("all cases byte-identical to the record for: " + ", ".join(modes))
    elif args.command == "list":
        for heredoc in all_heredocs().values():
            print(heredoc.heredoc_id, heredoc.step, " ".join(heredoc.shell_args),
                  "PYTHONPATH=post" if heredoc.pythonpath_post else "")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
