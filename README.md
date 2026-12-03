# Gustafson's Law and weak scaling

Python 3.10+ and Git on macOS or Linux. The code uses the Python standard library. Run the full benchmark from the machine and terminal where you want to measure performance. On macOS, use the Terminal app. The OS must allow POSIX shared memory.

## Run the lab

From an extracted copy of this directory:

```bash
git init -b main
git add .
git commit -m "Implement Gustafson weak-scaling benchmarks"
```

Optional smoke test. The short trial outputs go to an ignored directory.

```bash
python3 task1_mc.py --quick &&
python3 task2_membw.py --quick &&
python3 task3_serial_dom.py --quick &&
python3 task4_nbody_weak.py --quick &&
python3 verify_gustafson.py --quick
```

Start the full run on macOS with the laptop plugged in and the lid open.

```bash
caffeinate -i bash run_lab.sh
```

On Linux run `bash run_lab.sh`. The runner calibrates and runs each task in sequence, commits its raw JSONL immediately, and captures and commits `RESULTS.txt` after successful verification. The calibrated targets model about 100 minutes of timed trials before calibration and any multicore slowdown. Allow more than 100 minutes of wall-clock time. Full verification checks exactly 36 trials with at least 5,700 measured seconds, excluding calibration, and matching Task 4 hashes.

To publish, first create an empty repository on your Git host, then paste its actual URL in Terminal.

```bash
git status --short
git log --reverse --date=iso --format='%h %ad %s'
git remote add origin https://github.com/YOUR-USERNAME/gustafson-scaling-lab.git
git push -u origin main
```

Use the repository URL as the submitted link. If Git asks for your identity before the first commit, set `git config user.name "Your Name"` and `git config user.email "your-email@example.com"` in this project and retry the commit.

## Experiments and workload

| Task | Measured trials | Kernel | Calibration target |
| --- | ---: | --- | ---: |
| 1 | 12 | Seeded, randomly shifted low-discrepancy sequences integrate a 64-step Asian call payoff. Each sample evaluates an antithetic pair of paths. Four independent shifts per worker estimate the integration standard error in a full run. | 197 s, accepted 180–210 s |
| 2 | 8 | Each worker performs 40 pseudorandom stride read-modify-write sweeps over its private `array('Q')`. Coprime strides visit every element once per sweep. | 153 s, accepted 145–163 s |
| 3 | 8 | Workers hash and filter candidates. The parent deduplicates tuples, cross-correlates worker histograms by hash prefix and merge-sorts the global tuples for the digest. | 153 s, accepted 145–163 s |
| 4 | 8 | Both modes advance the same initial state for 25 steps using all-pairs gravitational forces. Pool.map pickles a full state per chunk; SharedMemory uses two buffers and a barrier. Each mode runs once per p. | 163 s in Pool.map, accepted 155–175 s |

For Tasks 1–3, total workload is exactly `p × base`. Task 4 records the exact ratio of directed pair interactions, `N(p)(N(p)-1) / (N1(N1-1))`, after rounding `N(p) = round(sqrt(p) × N1)`.

## Read the results

`Tp = Tsetup + Tparallel + Treduce`. Setup includes process startup and, for Task 2, private-buffer allocation. Pool transport and Task 4's per-step reconstruction or barriers are part of the parallel interval. Reduction includes pool shutdown and final processing. The logs include both `alpha = (Tsetup + Treduce) / Tp` and the separately observable `alpha_reduce = Treduce / Tp`.

`Eweak = mean(T1) / Tp` and `Sscaled = p - alpha × (p - 1)`. During the p=1 trials, the script logs the running p=1 mean. The verifier uses the completed p=1 mean for every displayed row. Task 4 uses a distinct p=1 baseline for each IPC mode. Raw `ru_maxrss` is kept alongside `peak_rss_bytes`, which accounts for macOS reporting bytes and Linux reporting KiB. Resource counters are process-lifetime snapshots at the point of collection.

- **Task 1.** Compare the wall times, efficiency and serial fraction at p=1 and p=8. Ideal weak scaling gives a flat wall time and efficiency near 1. Growth in time with a small serial fraction indicates overhead or resource contention can matter even when Gustafson's estimated speedup stays close to p.
- **Task 2.** Confirm that `bytes_per_worker` exceeds the cache size relevant to the machine. Compare `Tparallel` and efficiency as the total footprint grows. The logical read/write rate is `16 × 40 × p × M1 / Tparallel` bytes/s. It includes Python overhead and is a workload-throughput proxy. Cache behavior and DRAM bandwidth are potential contributors alongside CPU and scheduling effects.
- **Task 3.** Compare `Treduce`, `alpha_reduce`, `alpha` and the gap `p - Sscaled` across worker counts. Deduplication, histogram comparisons and the parent sort operate on more candidates as p rises, so they can account for a larger share of total time.
- **Task 4.** At each p compare wall times for the two modes and check the equality of SHA-256 digests. Any observed difference reflects transport, synchronization and process scheduling together. The kernel still performs quadratic work in particle count, so a small timing difference is plausible in pure Python.

## Recover from an interrupted run

Task scripts keep completed trials on disk and refuse to overwrite an existing log. If a task stops before completion, move its partial log outside the repository and re-run that task to produce a complete replacement. Keep earlier completed logs and commits. After each remaining task, immediately run `git add logs/taskN.jsonl` and `git commit -m "Record Task N trials"`, replacing N with the task number. Use the task script names from `run_lab.sh`. If only a commit failed, fix Git and commit the completed log before starting the next task. After Task 4:

```bash
set -o pipefail
python3 verify_gustafson.py | tee RESULTS.txt &&
git add RESULTS.txt &&
git commit -m "Verify all 36 Gustafson scaling trials"
```

If calibration cannot land in its accepted window, check for background workloads and re-run that task from Terminal. The default Task 2 ceiling is 24 million 64-bit elements per worker, at most about 1.54 GB of array buffers across eight workers. Only increase it if the machine has sufficient available memory. Keep the calibration target and full run requirements if you change the ceiling.
