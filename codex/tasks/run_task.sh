#!/usr/bin/env bash
# Launch the plan's tasks from the terminal with their assigned model/effort.
#
#   tasks/run_task.sh list                 # all tasks with status
#   tasks/run_task.sh next                 # tasks whose dependencies are done
#   tasks/run_task.sh show <id>            # full prompt or command
#   tasks/run_task.sh run  <id> [opts]     # launch it
#   tasks/run_task.sh done <id> [note]     # mark complete (agents do not self-mark)
#   tasks/run_task.sh undo <id>
#   tasks/run_task.sh hosts                # probe the solver hosts (jony1/3/4)
#   tasks/run_task.sh validate <id>        # run the task's completion checks only
#   tasks/run_task.sh advance [opts]       # validate the task in progress, mark it
#                                          # done, start the next ready task
#                                          # (critical path first; --pick <id> to
#                                          # choose; run options are forwarded).
#                                          # A CFD task still running stops here
#                                          # with exit 75 and nothing is marked.
#
# run options:
#   --headless   claude -p (non-interactive, log to logs/tasks/); default is an
#                interactive session you can watch and steer
#   --bg         with --headless: start in the background (claude --bg)
#   --force      ignore unfinished dependencies
#   --model M / --effort E   override the plan for this launch
#   --dry-run    print the command instead of running it
#
# Agent tasks get tasks/plan.json common_instructions as an appended system
# prompt and the task prompt as the opening message. Shell tasks (commit, CFD
# launches) run their recorded command directly; CFD launches return as soon as
# the detached container is confirmed, per the operating rules in AGENTS.md.
set -euo pipefail
case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$case_dir"
plan="tasks/plan.json"
status_file="logs/tasks/status.json"
mkdir -p logs/tasks
[[ -f "$status_file" ]] || printf '{"done": {}}\n' > "$status_file"

find_claude() {
    if [[ -n "${CLAUDE_BIN:-}" ]]; then printf '%s\n' "$CLAUDE_BIN"; return; fi
    if command -v claude >/dev/null 2>&1; then command -v claude; return; fi
    local candidate
    candidate="$(ls -d "$HOME"/.vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude 2>/dev/null | sort -V | tail -n 1 || true)"
    if [[ -n "$candidate" ]]; then printf '%s\n' "$candidate"; return; fi
    echo "Claude Code CLI not found. Install it (https://claude.com/claude-code) or set CLAUDE_BIN." >&2
    exit 3
}

# Query helper: prints task fields as NUL-free lines for bash consumption.
task_field() {  # task_field <id> <field>
    python3 - "$plan" "$1" "$2" <<'PY'
import json, sys
plan, task_id, field = sys.argv[1:]
tasks = {t["id"]: t for t in json.load(open(plan))["tasks"]}
if task_id not in tasks:
    raise SystemExit(f"Unknown task id: {task_id}")
value = tasks[task_id].get(field)
if isinstance(value, list):
    print(" ".join(value))
elif value is None:
    print("")
else:
    print(value)
PY
}

common_instructions() {
    python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["common_instructions"])' "$plan"
}

is_done() { python3 -c 'import json,sys; sys.exit(0 if sys.argv[2] in json.load(open(sys.argv[1]))["done"] else 1)' "$status_file" "$1"; }

cmd_list() {
    python3 - "$plan" "$status_file" "${1:-all}" <<'PY'
import json, sys
plan, status, mode = sys.argv[1:]
tasks = json.load(open(plan))["tasks"]
done = json.load(open(status))["done"]
rows = []
for t in tasks:
    if t["id"] in done:
        state = "done"
    elif all(d in done for d in t["depends_on"]):
        state = "ready"
    else:
        state = "blocked(" + ",".join(d for d in t["depends_on"] if d not in done) + ")"
    if mode == "next" and state != "ready":
        continue
    model = t["model"] or "-"
    effort = t["effort"] or "-"
    rows.append((t["id"], state, t["kind"], model, effort, t["estimate"], t["title"]))
w = [max(len(str(r[i])) for r in rows + [("id", "status", "kind", "model", "effort", "estimate", "title")]) for i in range(7)]
hdr = ("id", "status", "kind", "model", "effort", "estimate", "title")
print("  ".join(h.ljust(w[i]) for i, h in enumerate(hdr)))
for r in rows:
    print("  ".join(str(c).ljust(w[i]) for i, c in enumerate(r)))
PY
}

cmd_show() {
    local id="$1"
    echo "[$id] $(task_field "$id" title)"
    echo "kind=$(task_field "$id" kind) model=$(task_field "$id" model) effort=$(task_field "$id" effort) depends_on=$(task_field "$id" depends_on)"
    echo
    case "$(task_field "$id" kind)" in
        shell) echo "command: $(task_field "$id" command)" ;;
        *) echo "--- common instructions ---"; common_instructions; echo; echo "--- task prompt ---"; task_field "$id" prompt ;;
    esac
}

cmd_run() {
    local id="$1"; shift
    local headless=0 bg=0 force=0 dry=0 model effort
    model="$(task_field "$id" model)"; effort="$(task_field "$id" effort)"
    while (($#)); do
        case "$1" in
            --headless) headless=1 ;;
            --bg) bg=1 ;;
            --force) force=1 ;;
            --dry-run) dry=1 ;;
            --model) model="$2"; shift ;;
            --effort) effort="$2"; shift ;;
            *) echo "Unknown option: $1" >&2; exit 2 ;;
        esac
        shift
    done
    local kind title deps
    kind="$(task_field "$id" kind)"; title="$(task_field "$id" title)"; deps="$(task_field "$id" depends_on)"
    if is_done "$id"; then echo "Task $id is already marked done; use 'undo' first." >&2; exit 4; fi
    local missing=()
    for dep in $deps; do is_done "$dep" || missing+=("$dep"); done
    if ((${#missing[@]})) && ((force == 0)); then
        echo "Task $id is blocked by unfinished dependencies: ${missing[*]} (use --force to override)." >&2
        exit 4
    fi
    local stamp log
    stamp="$(date -u +%Y%m%dT%H%M%SZ)"
    log="logs/tasks/${id}-${stamp}.log"
    echo "== [$id] $title  (kind=$kind model=${model:--} effort=${effort:--})"
    ((dry)) || python3 tasks/taskplan.py set-current "$id"
    case "$kind" in
        shell)
            local command
            command="$(task_field "$id" command)"
            echo "command: $command"
            ((dry)) && return 0
            bash -c "$command" 2>&1 | tee "$log"
            echo "Finished; log: $log. For CFD launches, wait for the monitor to report 'finished', then: tasks/run_task.sh done $id"
            ;;
        agent|decision)
            local claude prompt common
            claude="$(find_claude)"
            prompt="$(task_field "$id" prompt)"
            common="$(common_instructions)"
            local args=(--model "$model" --effort "$effort" --name "codex task $id" --append-system-prompt "$common")
            if [[ "$kind" == "decision" ]] && ((headless)); then
                echo "Decision tasks are interactive; ignoring --headless." >&2
                headless=0
            fi
            if ((headless)); then
                local tools="${CLAUDE_ALLOWED_TOOLS:-Read Edit Write Grep Glob Bash(python3 *) Bash(bash *) Bash(git *) Bash(ssh jony3 *) Bash(scp *) Bash(ls *) Bash(tar *) Bash(sha256sum *) Bash(tail *) Bash(cat *) Bash(wc *)}"
                # shellcheck disable=SC2206
                args+=(-p --permission-mode "${CLAUDE_PERMISSION_MODE:-acceptEdits}" --allowedTools $tools)
                ((bg)) && args+=(--bg)
            fi
            if ((dry)); then
                printf '%q ' "$claude" "${args[@]}" "<prompt>"; echo
                return 0
            fi
            printf '%s\n' "$prompt" > "logs/tasks/${id}-${stamp}.prompt.txt"
            if ((headless)); then
                "$claude" "${args[@]}" "$prompt" 2>&1 | tee "$log"
                echo "Headless run finished; log: $log. Review logs/tasks/$id.md, then: tasks/run_task.sh done $id"
            else
                "$claude" "${args[@]}" "$prompt"
                echo "Session ended. Review logs/tasks/$id.md, then: tasks/run_task.sh done $id"
            fi
            ;;
        *) echo "Unknown task kind: $kind" >&2; exit 2 ;;
    esac
}

cmd_done() {
    local id="$1"; local note="${2:-}"
    task_field "$id" title >/dev/null
    python3 - "$status_file" "$id" "$note" <<'PY'
import json, sys
from datetime import datetime, timezone
path, task_id, note = sys.argv[1:]
state = json.load(open(path))
state["done"][task_id] = {"at": datetime.now(timezone.utc).isoformat(), "note": note}
if state.get("current", {}).get("id") == task_id:
    state.pop("current")
open(path, "w").write(json.dumps(state, indent=2) + "\n")
print(f"Marked {task_id} done.")
PY
}

cmd_validate() {
    local id="$1"
    echo "== validating [$id] $(task_field "$id" title)"
    python3 tasks/taskplan.py validate "$id"
}

cmd_advance() {
    local pick="" dry=0 current rc next
    local -a run_opts=()
    while (($#)); do
        case "$1" in
            --pick) pick="$2"; shift ;;
            --dry-run) dry=1; run_opts+=(--dry-run) ;;
            *) run_opts+=("$1") ;;
        esac
        shift
    done
    current="$(python3 tasks/taskplan.py current)"
    if [[ -n "$current" ]]; then
        cmd_validate "$current" && rc=0 || rc=$?
        if ((rc == 75)); then
            echo "Task $current is still running; nothing marked, nothing started. Retry later."
            return 75
        fi
        if ((rc == 76)); then
            echo "The launch for $current never completed (see $(ls -t logs/tasks/"$current"-*.log 2>/dev/null | head -n 1)); re-launching it."
            cmd_run "$current" "${run_opts[@]}"
            return
        fi
        if ((rc != 0)); then
            echo "Validation failed for $current. Fix it, or mark it manually: tasks/run_task.sh done $current \"reason\"" >&2
            return 1
        fi
        if ((dry)); then
            echo "(dry run) would mark $current done"
            run_opts+=(--force)  # the next task's dependency on $current is not recorded in a dry run
        else
            cmd_done "$current" "auto-validated by advance"
        fi
    else
        echo "No task in progress."
    fi
    if [[ -n "$pick" ]]; then
        next="$pick"
    elif ((dry)) && [[ -n "$current" ]]; then
        next="$(python3 tasks/taskplan.py pick-next --assume-done "$current")"
    else
        next="$(python3 tasks/taskplan.py pick-next)"
    fi
    if [[ -z "$next" ]]; then
        echo "No ready task remains (blocked tasks need their dependencies first)."
        return 0
    fi
    echo "== starting next task [$next] $(task_field "$next" title)"
    cmd_run "$next" "${run_opts[@]}"
}

cmd_undo() {
    python3 - "$status_file" "$1" <<'PY'
import json, sys
path, task_id = sys.argv[1:]
state = json.load(open(path))
state["done"].pop(task_id, None)
open(path, "w").write(json.dumps(state, indent=2) + "\n")
print(f"Unmarked {task_id}.")
PY
}

case "${1:-list}" in
    list) cmd_list all ;;
    next) cmd_list next ;;
    show) cmd_show "${2:?task id}" ;;
    run) shift; cmd_run "${1:?task id}" "${@:2}" ;;
    done) cmd_done "${2:?task id}" "${3:-}" ;;
    undo) cmd_undo "${2:?task id}" ;;
    validate) cmd_validate "${2:?task id}" ;;
    hosts) python3 migration/solver_hosts.py probe --seed snappy_control_20261005 ;;
    advance) shift; cmd_advance "$@" ;;
    -h|--help|help) sed -n '2,25p' "$0" ;;
    *) echo "Unknown command: $1" >&2; exit 2 ;;
esac
