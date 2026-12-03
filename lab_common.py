"""Timing, calibration and JSONL logging shared by the four benchmarks."""

import argparse
import hashlib
import json
import multiprocessing as mp
import os
from pathlib import Path
import pwd
import resource
import statistics
import sys
import time

WORKERS = (1, 2, 4, 8)
CONTEXT = mp.get_context("spawn")
ROOT = Path(__file__).resolve().parent


def worker_seed(worker_id):
    try:
        login = os.getlogin()
    except OSError:
        login = pwd.getpwuid(os.getuid()).pw_name
    identity = f"{os.uname().nodename}:{login}:{worker_id}"
    return int(hashlib.sha256(identity.encode()).hexdigest(), 16)


def usage():
    counters = resource.getrusage(resource.RUSAGE_SELF)
    rss_scale = 1 if sys.platform == "darwin" else 1024
    return {
        "pid": os.getpid(),
        "ru_utime": counters.ru_utime,
        "ru_stime": counters.ru_stime,
        "ru_maxrss": counters.ru_maxrss,
        "peak_rss_bytes": counters.ru_maxrss * rss_scale,
        "ru_nvcsw": counters.ru_nvcsw,
        "ru_nivcsw": counters.ru_nivcsw,
    }


def measure(start, setup_end, parallel_end, digest, worker_usage, **details):
    end = time.perf_counter_ns()
    return {
        "start_ns": start,
        "end_ns": end,
        "Tsetup": (setup_end - start) / 1e9,
        "Tparallel": (parallel_end - setup_end) / 1e9,
        "Treduce": (end - parallel_end) / 1e9,
        "Tp": (end - start) / 1e9,
        "parent": usage(),
        "workers": sorted(worker_usage, key=lambda row: row["pid"]),
        "sha256": digest,
        **details,
    }


def calibrate(run, mode, probe, target, window, max_base):
    base = probe
    for _ in range(8):
        print(f"Calibration | base={base:,}", flush=True)
        elapsed = run(1, base, mode)["Tp"]
        print(f"Calibration | {elapsed:.2f} s", flush=True)
        if window[0] <= elapsed <= window[1]:
            return base, elapsed

        estimate = base * (target / elapsed) ** (0.5 if mode == "pool" else 1)
        updated = min(max_base, max(2, round(min(estimate, 16 * base))))
        if updated == base:
            break
        base = updated

    raise SystemExit(
        f"Could not calibrate to {window[0]}–{window[1]} s. "
        "See the calibration notes in README.md."
    )


def append_log(path, row):
    # Persist each trial as it finishes, even if a later trial is interrupted.
    with path.open("a", encoding="utf-8") as log:
        log.write(json.dumps(row, sort_keys=True, allow_nan=False) + "\n")
        log.flush()
        os.fsync(log.fileno())


def run_task(task, run, *, trials, probe, quick_base, target, window, max_base,
             modes=("default",)):
    parser = argparse.ArgumentParser()
    parser.add_argument("--resume", action="store_true", help="Continue an existing trial log")
    parser.add_argument("--quick", action="store_true", help="Short smoke test")
    parser.add_argument("--base", type=int, help="Override calibration in quick mode")
    args = parser.parse_args()
    if args.base is not None and (not args.quick or not 2 <= args.base <= max_base):
        parser.error("--base requires --quick and a base within the allowed range")

    directory = ROOT / ("quick_logs" if args.quick else "logs")
    directory.mkdir(exist_ok=True)
    path = directory / f"task{task}.jsonl"
    previous = {}
    calibration_seconds = None
    base = args.base or quick_base
    if path.exists():
        if not args.resume:
            parser.error(f"{path.name} already exists in {directory.name}; use --resume")
        try:
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            if not rows:
                raise ValueError("The log has no complete trials")
            expected = [(mode, p, trial) for mode in modes for p in WORKERS
                        for trial in range(1, trials + 1)]
            keys = [(row["mode"], row["p"], row["trial"]) for row in rows]
            base, calibration_seconds = rows[0]["base"], rows[0]["calibration_seconds"]
            if keys != expected[:len(rows)] or any(
                row["base"] != base or row["calibration_seconds"] != calibration_seconds
                or row["task"] != task or row["quick"] != args.quick for row in rows
            ):
                raise ValueError("Trial sequence or workload is inconsistent")
            if args.base is not None and args.base != base:
                raise ValueError("Requested base differs from the saved base")
            previous = dict(zip(keys, rows))
        except (OSError, ValueError, KeyError, TypeError) as error:
            parser.error(f"Cannot resume {path.name}: {error}")
    elif not args.quick:
        base, calibration_seconds = calibrate(run, modes[0], probe, target, window, max_base)
    print(f"Task {task} | base={base:,} | {path}", flush=True)

    for mode in modes:
        baseline_samples = []
        for p in WORKERS:
            for trial in range(1, trials + 1):
                saved = previous.get((mode, p, trial))
                if saved is not None:
                    if p == 1:
                        baseline_samples.append(saved["Tp"])
                    continue
                print(f"Task {task} | {mode} | p={p} | trial {trial}/{trials}", flush=True)
                row = run(p, base, mode)
                elapsed = row["Tp"]
                if p == 1:
                    baseline_samples.append(elapsed)
                baseline = statistics.fmean(baseline_samples)
                alpha = (row["Tsetup"] + row["Treduce"]) / elapsed
                row.update(
                    task=task, mode=mode, p=p, trial=trial, base=base,
                    quick=args.quick, calibration_seconds=calibration_seconds,
                    T1_mean=baseline, alpha=alpha,
                    alpha_reduce=row["Treduce"] / elapsed,
                    Eweak=baseline / elapsed, Sscaled=p - alpha * (p - 1),
                )
                append_log(path, row)
                print(
                    f"  Tp={elapsed:.3f}s  "
                    f"alpha={alpha:.5f}  Eweak={row['Eweak']:.4f}  "
                    f"Sscaled={row['Sscaled']:.4f}",
                    flush=True,
                )
