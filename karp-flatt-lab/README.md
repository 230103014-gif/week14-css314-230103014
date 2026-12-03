# Karp–Flatt strong-scaling practice

This folder belongs inside the existing Gustafson Git repository. Both suites keep their own code, results and logs. Run one suite at a time for performance measurements.

## Run from the VS Code terminal

From the repository root, first commit the new source folder as a single change.

```bash
git add karp-flatt-lab &&
git commit --only -m "Add Karp-Flatt scalability benchmarks" -- karp-flatt-lab
```

On macOS, keep the lid open and choose a run:

| Run | Command | Output |
| --- | --- | --- |
| Full PDF run | `caffeinate -i bash karp-flatt-lab/run_karp.sh` | `karp-flatt-lab/logs/` and `karp-flatt-lab/RESULTS.txt` |
| Shortened deadline run | `caffeinate -i bash karp-flatt-lab/run_karp.sh --limited` | `karp-flatt-lab/limited_logs/` and `karp-flatt-lab/RESULTS_LIMITED.txt` |

On Linux, omit `caffeinate -i`. Python 3.10+ and the standard library are sufficient. At startup the shell script checks that POSIX SharedMemory works. It commits each completed task and its calibration log immediately. Measured trial time excludes calibration probes except when the accepted calibration reading is reused as the first p=1 trial. Such a reading appears once in the measured-trial total.

The full Task 1 calibrates to 720–900 seconds at p=1. On machines with fewer than eight physical cores, all measured Task 1 comparisons use the same N/4 workload. With eight or more cores the three full-size threaded repetitions per p can take much longer than the handout's estimated 35 minutes for Task 1. The full run keeps the prescribed workload and three repetitions, with an overall 7,000-second gate.

The shortened mode uses smaller calibrated workloads and one trial per worker configuration. It records actual results under a separate run label. It checks matching output and telemetry and is explicitly reported as a shortened run. A shortened run does not satisfy the full PDF's 7,000-second threshold.

## Stop at the deadline

Press Control+C in the benchmark terminal. Trials are written and synced as they finish. To summarize a stopped shortened run from the repository root:

```bash
set -o pipefail
python3 karp-flatt-lab/verify_lab.py --limited --partial | tee karp-flatt-lab/RESULTS_PARTIAL.txt &&
git add -- karp-flatt-lab/limited_logs karp-flatt-lab/RESULTS_PARTIAL.txt &&
git commit -m "Record completed Karp-Flatt trials at cutoff"
```

For a full-mode attempt stopped early, omit `--limited` and replace `limited_logs` with `logs`. If the terminal stopped during calibration, completed calibration probes may be the only measurement records. If no log directory exists yet, add just the partial report with the progress it records.

## Interpretation

Strong scaling holds the workload fixed. For every task, `T1` is the mean of its completed single-worker baseline trials, `S(p) = T1 / Tp`, `E(p) = S(p) / p`, and `e(p) = (p × Tp - T1) / (T1 × (p - 1))`. Karp–Flatt is undefined at p=1. Negative values can occur when speedup is superlinear. Values above 1 can occur when the parallel run is slower than the single-worker run. Both are retained as measured. During baseline collection the raw logs use the running mean. The report uses the final recorded mean for all displayed trials.

| Task | Fixed workload and runs | What to discuss using the measured rows |
| --- | --- | --- |
| 1 | Repeated SHA-256 challenges, modular exponentiation and segmented prime-gap sieving. One common p=1 process baseline and thread/process comparisons at p=2, 4, 8. Full schedule has 21 trials. | Compare threaded and process speedup at the same p. If threads stay near S=1 and e=1 on a standard GIL-enabled build while processes improve, that pattern is consistent with GIL serialization. Process startup, core type and scheduling can also affect results. |
| 2 | A byte-grid 2D periodic stencil with 500 steps and one-row halos. Pool.map transports each tile and its halo rows at every step. Full schedule has 12 trials. | Compare how e(p) changes with p. Tile copying, pickle framing, repeated joins and scheduling can increase the effective serial fraction. |
| 3 | The same grid, update equation, initial seed and 500 steps, with double-buffered SharedMemory and a barrier between steps. Full schedule has 12 trials. | Confirm both SHA-256 hashes match and compare e(p) with Task 2 at the same p. Remaining costs include barrier waits, cache behavior and memory traffic. |
| 4 | One fixed Mandelbrot grid. Contiguous static blocks, medium dynamic chunks and a dynamic queue with one item per chunk, at p=4 and p=8. Full schedule has ten trials, with repeats at p=8. | Compare total time by chunk size. Static worker timings expose stragglers. Medium chunks can reduce imbalance, while fine chunks can make queue and pickle overhead dominate. |

The experiment values must come from your own run. Both PDFs use Git as the deliverable, with result interpretation grounded in saved data. If the run ends at a deadline, state which trials actually finished.
