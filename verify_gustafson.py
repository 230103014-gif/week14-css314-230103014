"""Validate raw telemetry and print the per-trial weak-scaling summary."""

import argparse
from collections import Counter, defaultdict
from itertools import product
import json
import math
import re
import statistics

from lab_common import ROOT, WORKERS

SPECS = {
    1: (("default",), 3, (180, 210)),
    2: (("default",), 2, (145, 163)),
    3: (("default",), 2, (145, 163)),
    4: (("pool", "shared_memory"), 1, (155, 175)),
}
USAGE_FIELDS = (
    "ru_utime", "ru_stime", "ru_maxrss", "peak_rss_bytes", "ru_nvcsw", "ru_nivcsw"
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_trial(row, *, task, quick, base, calibration):
    p = row["p"]
    name = f"Task {task} [{row['mode']}, p={p}, trial={row['trial']}]"
    require(row["task"] == task and row["quick"] == quick, f"{name}: wrong task or run type")
    require(row["base"] == base and row["calibration_seconds"] == calibration,
            f"{name}: calibration changed between trials")
    phases = [row[key] for key in ("Tsetup", "Tparallel", "Treduce")]
    elapsed = row["Tp"]
    require(all(math.isfinite(x) and x >= 0 for x in phases), f"{name}: bad phase timing")
    start, end = row["start_ns"], row["end_ns"]
    require(type(start) is int and type(end) is int and end > start >= 0
            and math.isfinite(elapsed) and elapsed > 0, f"{name}: bad wall-clock timing")
    require(math.isclose(elapsed, (end - start) / 1e9)
            and math.isclose(elapsed, sum(phases)), f"{name}: inconsistent phase timing")
    workers = row["workers"]
    pids = [worker["pid"] for worker in workers]
    require(len(pids) == len(set(pids)) == p and row["parent"]["pid"] not in pids,
            f"{name}: missing worker PID or duplicate PID")
    for counters in [row["parent"], *workers]:
        require(type(counters["pid"]) is int and counters["pid"] > 0
                and all(math.isfinite(counters[k]) and counters[k] >= 0 for k in USAGE_FIELDS)
                and counters["peak_rss_bytes"] > 0, f"{name}: invalid process telemetry")
    require(re.fullmatch(r"[0-9a-f]{64}", row["sha256"]), f"{name}: invalid digest")
    alpha = (phases[0] + phases[2]) / elapsed
    require(math.isclose(row["alpha"], alpha)
            and math.isclose(row["alpha_reduce"], phases[2] / elapsed)
            and math.isclose(row["Sscaled"], p - alpha * (p - 1)),
            f"{name}: alpha or scaled speedup mismatch")

    expected_work, ratio = base * p, p
    if task == 1:
        require(row["trajectories"] == 2 * expected_work
                and math.isfinite(row["price"]) and row["price"] >= 0
                and math.isfinite(row["standard_error"]) and row["standard_error"] >= 0,
                f"{name}: invalid Monte Carlo result")
    elif task == 2:
        require(row["sweeps"] == 40 and row["bytes_per_worker"] == base * 8
                and row["total_buffer_bytes"] == p * base * 8,
                f"{name}: wrong sweep count or memory footprint")
    elif task == 3:
        require(0 <= row["distinct_candidates"] <= row["candidate_count"] <= expected_work
                and row["cross_correlation"] >= 0, f"{name}: invalid aggregation counts")
    else:
        particles = round(math.sqrt(p) * base)
        expected_work = 25 * particles * (particles - 1)
        ratio = expected_work / (25 * base * (base - 1))
        require(row["particles"] == particles and row["steps"] == 25,
                f"{name}: wrong particle or timestep count")
    require(row["work"] == expected_work and math.isclose(row["work_ratio"], ratio),
            f"{name}: invalid workload")


def verify(directory, quick):
    entries = []
    previous_end = 0
    for task, (modes, trials, window) in SPECS.items():
        path = directory / f"task{task}.jsonl"
        with path.open(encoding="utf-8") as stream:
            rows = [json.loads(line) for line in stream]
        expected = list(product(modes, WORKERS, range(1, trials + 1)))
        actual = [(row["mode"], row["p"], row["trial"]) for row in rows]
        require(actual == expected, f"{path.name}: wrong trial order, modes or counts")
        base = rows[0]["base"]
        calibration = rows[0]["calibration_seconds"]
        require(type(base) is int and base >= 2, f"{path.name}: invalid calibration base")
        require((quick and calibration is None)
                or (not quick and window[0] <= calibration <= window[1]),
                f"{path.name}: invalid calibration timing")
        baselines = defaultdict(list)
        hashes = defaultdict(set)
        for row in rows:
            verify_trial(row, task=task, quick=quick, base=base, calibration=calibration)
            require(row["start_ns"] >= previous_end, f"{path.name}: trials overlap or are out of order")
            previous_end = row["end_ns"]
            mode, p = row["mode"], row["p"]
            if p == 1:
                baselines[mode].append(row["Tp"])
            baseline = statistics.fmean(baselines[mode])
            require(math.isclose(row["T1_mean"], baseline)
                    and math.isclose(row["Eweak"], baseline / row["Tp"]),
                    f"{path.name}: baseline or efficiency mismatch")
            # Group by p alone so the N-body outputs must also match between modes.
            hashes[p].add(row["sha256"])
        require(all(len(values) == 1 for values in hashes.values()),
                f"{path.name}: deterministic hashes differ for the same p")
        for row in rows:
            mode = row["mode"]
            final_baseline = statistics.fmean(baselines[mode])
            row["Eweak"] = final_baseline / row["Tp"]
        entries.extend(rows)
    require(Counter(row["task"] for row in entries) == {1: 12, 2: 8, 3: 8, 4: 8},
            "Expected 36 trials")
    return entries


def print_summary(rows, quick):
    header = (
        f"{'Task':>4}  {'Mode':<13} {'p':>2} {'Trial':>5} {'W(p)/W1':>9} "
        f"{'Tp (s)':>10} {'alpha':>9} {'Eweak':>9} {'Sscaled':>9}"
    )
    print(header)
    print("-" * len(header))
    for r in rows:
        print(f"{r['task']:>4}  {r['mode']:<13} {r['p']:>2} {r['trial']:>5} "
              f"{r['work_ratio']:9.4f} {r['Tp']:10.3f} {r['alpha']:9.5f} "
              f"{r['Eweak']:9.4f} {r['Sscaled']:9.4f}")
    total = math.fsum(row["Tp"] for row in rows)
    print(f"\nTask 4: Pool.map and SharedMemory SHA-256 digests match for p=1, 2, 4, 8.")
    print(f"Total measured trial time: {total:.3f} s ({total / 60:.2f} min)")
    if quick:
        print("Quick-mode verification passed.")
    else:
        require(total >= 5700, "Total measured trial time is below 5700 seconds.")
        print("Full verification passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="Verify short smoke-test logs")
    args = parser.parse_args()
    try:
        rows = verify(ROOT / ("quick_logs" if args.quick else "logs"), args.quick)
        print_summary(rows, args.quick)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SystemExit(f"Verification failed: {error}") from error
