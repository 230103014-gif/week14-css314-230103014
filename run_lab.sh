#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

git rev-parse --verify HEAD >/dev/null
if [[ -e RESULTS.txt || -e logs/task1.jsonl || -e logs/task2.jsonl ||
      -e logs/task3.jsonl || -e logs/task4.jsonl ]]; then
    echo "Existing results found. See the recovery commands in README.md." >&2
    exit 1
fi

# Check that the terminal supports the Task 4 transport before any long trial.
python3 -c 'from multiprocessing.shared_memory import SharedMemory; block = SharedMemory(create=True, size=8); block.close(); block.unlink()'

python3 task1_mc.py
git add logs/task1.jsonl
git commit -m "Record Task 1 Monte Carlo trials"

python3 task2_membw.py
git add logs/task2.jsonl
git commit -m "Record Task 2 memory scaling trials"

python3 task3_serial_dom.py
git add logs/task3.jsonl
git commit -m "Record Task 3 serial aggregation trials"

python3 task4_nbody_weak.py
git add logs/task4.jsonl
git commit -m "Record Task 4 N-body IPC and shared memory trials"

python3 verify_gustafson.py | tee RESULTS.txt
git add RESULTS.txt
git commit -m "Verify all 36 Gustafson scaling trials"
