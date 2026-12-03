#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

case "${1-}" in
  "") run_args=(); verify_args=(); directory=logs; report=RESULTS.txt ;;
  --limited) run_args=(--limited); verify_args=(--limited); directory=limited_logs; report=RESULTS_LIMITED.txt ;;
  *) echo "Usage: bash run_karp.sh [--limited]" >&2; exit 2 ;;
esac

git rev-parse --verify HEAD >/dev/null
git ls-files --error-unmatch -- run_karp.sh >/dev/null
python3 -c 'from multiprocessing.shared_memory import SharedMemory; block = SharedMemory(create=True, size=8); block.close(); block.unlink()'

commit_files() {
    git add -- "$@"
    if ! git diff --cached --quiet -- "$@"; then
        git commit --only -m "$commit_message" -- "$@"
    fi
}

task=0
for script in task1_gil.py task2_ipc.py task3_shm.py task4_granularity.py; do
    task=$((task + 1))
    python3 "$script" ${run_args[@]+"${run_args[@]}"}
    commit_message="Record Karp-Flatt task $task ($directory)"
    files=("$directory/task$task.jsonl")
    if [[ -f "$directory/calibration_task$task.jsonl" ]]; then
        files+=("$directory/calibration_task$task.jsonl")
    fi
    commit_files "${files[@]}"
done

python3 verify_lab.py ${verify_args[@]+"${verify_args[@]}"} | tee "$report.tmp"
mv "$report.tmp" "$report"
commit_message="Verify Karp-Flatt benchmark ($directory)"
commit_files "$report"
