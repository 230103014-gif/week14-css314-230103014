"""Run and record strong-scaling benchmarks on macOS or Linux."""

import argparse
import hashlib
import json
import multiprocessing as mp
import os
from pathlib import Path
import pwd
import resource
import statistics
import threading
import time

CTX = mp.get_context("spawn")
ROOT = Path(__file__).resolve().parent
WORKERS = (1, 2, 4, 8)


def machine_seed():
    try:
        username = os.getlogin()
    except OSError:
        username = pwd.getpwuid(os.getuid()).pw_name
    material = f"{os.uname().nodename}:{username}".encode()
    return hashlib.sha256(material).digest()


def physical_cores():
    if os.uname().sysname == "Darwin":
        import subprocess
        try:
            output = subprocess.check_output(
                ["sysctl", "-n", "hw.physicalcpu"], text=True, stderr=subprocess.DEVNULL
            )
            return int(output)
        except (OSError, ValueError, subprocess.CalledProcessError):
            return os.cpu_count() or 1
    try:
        fields = Path("/proc/cpuinfo").read_text().split("\n\n")
        pairs = set()
        for cpu in fields:
            values = dict((a.strip(), b.strip()) for a, b in
                          (line.split(":", 1) for line in cpu.splitlines() if ":" in line))
            if "physical id" in values and "core id" in values:
                pairs.add((values["physical id"], values["core id"]))
        if pairs:
            return len(pairs)
    except OSError:
        pass
    return os.cpu_count() or 1


def snapshot():
    counts = resource.getrusage(resource.RUSAGE_SELF)
    return {
        "pid": os.getpid(),
        "thread_id": threading.get_native_id(),
        "process_time_ns": time.process_time_ns(),
        "thread_time_ns": time.thread_time_ns(),
        "ru_nvcsw": counts.ru_nvcsw,
        "ru_nivcsw": counts.ru_nivcsw,
        "ru_maxrss": counts.ru_maxrss,
    }


def finish(start, parent_start, digest, worker_stats, **data):
    end = time.perf_counter_ns()
    return {
        "perf_counter_start_ns": start, "perf_counter_end_ns": end,
        "Tp": (end - start) / 1e9,
        "parent_start": parent_start, "parent_end": snapshot(),
        "workers": sorted(worker_stats, key=lambda s: (s["pid"], s["thread_id"])),
        "sha256": digest, **data,
    }


def read_jsonl(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def write_row(path, row):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as out:
        out.write(json.dumps(row, sort_keys=True, allow_nan=False) + "\n")
        out.flush()
        os.fsync(out.fileno())


def metrics(t1, tp, p):
    speedup = t1 / tp
    return {
        "T1": t1, "speedup": speedup, "efficiency": speedup / p,
        "karp_flatt": None if p == 1 else (p * tp - t1) / (t1 * (p - 1)),
    }


def calibrate(run, mode, probe, target, tolerance, max_base, path):
    size = probe
    for _ in range(9):
        print(f"Calibration | {mode} | workload={size:,}", flush=True)
        row = run(1, size, mode)
        elapsed = row["Tp"]
        accepted = abs(elapsed - target) <= tolerance
        write_row(path, dict(row, workload=size, mode=mode, accepted=accepted))
        print(f"Calibration | {elapsed:.3f} s", flush=True)
        if accepted:
            return size, row
        estimate = round(size * target / elapsed)
        new_size = max(2, min(max_base, size * 32, estimate))
        if new_size == size:
            break
        size = new_size
    raise SystemExit(f"Calibration could not reach {target} ± {tolerance} seconds")


def configuration():
    args = argparse.ArgumentParser()
    kind = args.add_mutually_exclusive_group()
    kind.add_argument("--quick", action="store_true", help="Short smoke test")
    kind.add_argument("--limited", action="store_true", help="Real shortened run for a deadline")
    opts = args.parse_args()
    if opts.quick:
        return "quick", ROOT / "quick_logs"
    if opts.limited:
        return "limited", ROOT / "limited_logs"
    return "full", ROOT / "logs"


def benchmark(task, run, specs, size, directory, level, *, first_row=None, extra=None):
    path = directory / f"task{task}.jsonl"
    rows = read_jsonl(path)
    expected_prefix = specs[:len(rows)]
    actual_prefix = [(r["mode"], r["p"], r["trial"]) for r in rows]
    if (actual_prefix != expected_prefix or any(
        r["workload"] != size or r["level"] != level for r in rows
    )):
        raise SystemExit(f"Inconsistent existing log: {path}")
    times = [r["Tp"] for r in rows if r["p"] == 1]
    for mode, p, trial in specs[len(rows):]:
        print(f"Task {task} | {mode} | p={p} | trial={trial} | workload={size:,}", flush=True)
        row = first_row if not rows and first_row is not None else run(p, size, mode)
        if p == 1:
            times.append(row["Tp"])
        baseline = statistics.fmean(times)
        row.update(task=task, mode=mode, p=p, trial=trial, level=level,
                   workload=size, **metrics(baseline, row["Tp"], p), **(extra or {}))
        write_row(path, row)
        rows.append(row)
        print(f"  Tp={row['Tp']:.3f}s | S={row['speedup']:.4f} | "
              f"E={row['efficiency']:.4f} | e={row['karp_flatt']}", flush=True)
    return rows


def prior_size(directory, task):
    rows = read_jsonl(directory / f"task{task}.jsonl")
    return rows[0]["workload"] if rows else None


def standard_specs(mode, level):
    return [(mode, p, i) for p in WORKERS
            for i in range(1, 4 if level == "full" else 2)]
