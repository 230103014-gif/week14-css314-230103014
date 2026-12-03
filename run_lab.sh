#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

git rev-parse --verify HEAD >/dev/null
resume_args=()
case "${1-}" in
    "") ;;
    --resume) resume_args=(--resume) ;;
    *) echo "Usage: bash run_lab.sh [--resume]" >&2; exit 2 ;;
esac
if [[ -e RESULTS.txt ]]; then
    echo "RESULTS.txt already exists. Use verify_gustafson.py to review the run."
    exit 1
fi
if [[ "${1-}" != --resume ]] && [[ -e logs/task1.jsonl || -e logs/task2.jsonl ||
    -e logs/task3.jsonl || -e logs/task4.jsonl ]]; then
    echo "Existing results found. Use bash run_lab.sh --resume." >&2
    exit 1
fi

# Check the eventual N-body transport before starting any remaining long trials.
python3 -c 'from multiprocessing.shared_memory import SharedMemory; block = SharedMemory(create=True, size=8); block.close(); block.unlink()'

commit_result() {
    local path="$1"
    local message="$2"
    git add -- "$path"
    if ! git diff --cached --quiet -- "$path"; then
        git commit --only -m "$message" -- "$path"
    fi
}

python3 task1_mc.py ${resume_args[@]+"${resume_args[@]}"}
commit_result logs/task1.jsonl "Record Task 1 Monte Carlo trials"

python3 task2_membw.py ${resume_args[@]+"${resume_args[@]}"}
commit_result logs/task2.jsonl "Record Task 2 memory scaling trials"

python3 task3_serial_dom.py ${resume_args[@]+"${resume_args[@]}"}
commit_result logs/task3.jsonl "Record Task 3 serial aggregation trials"

python3 task4_nbody_weak.py ${resume_args[@]+"${resume_args[@]}"}
commit_result logs/task4.jsonl "Record Task 4 N-body IPC and shared memory trials"

python3 verify_gustafson.py | tee RESULTS.txt.tmp
mv RESULTS.txt.tmp RESULTS.txt
commit_result RESULTS.txt "Verify all 36 Gustafson scaling trials"
