"""Audit observations and write an ASCII strong-scaling summary."""

import argparse
import math
import re
import statistics

from lab_common import ROOT, metrics, read_jsonl, standard_specs
from task1_gil import schedule as gil_schedule
from task4_granularity import schedule as granularity_schedule


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_trial(row, task, level, baselines):
    p = row["p"]
    require(row["task"] == task and row["level"] == level, f"Task {task}: wrong run mode")
    start, end = row["perf_counter_start_ns"], row["perf_counter_end_ns"]
    tp = row["Tp"]
    require(type(start) is int and type(end) is int and end > start > 0
            and math.isfinite(tp) and math.isclose(tp, (end - start) / 1e9),
            f"Task {task}: invalid timing")
    require(re.fullmatch("[a-f0-9]{64}", row["sha256"]), f"Task {task}: invalid SHA-256")
    workers = row["workers"]
    parent_pid = row["parent_end"]["pid"]
    pids = {w["pid"] for w in workers}
    if row["mode"] == "threads":
        require(pids == {parent_pid} and len({w["thread_id"] for w in workers}) == p,
                "Thread telemetry must report p threads in the parent process")
    else:
        require(len(pids) == p and parent_pid not in pids,
                f"Task {task}: wrong worker process count")
    for snap in [row["parent_start"], row["parent_end"], *workers]:
        require(all(type(snap[k]) is int and snap[k] >= 0 for k in (
            "pid", "thread_id", "process_time_ns", "ru_maxrss", "ru_nvcsw", "ru_nivcsw"
        )), f"Task {task}: invalid resource counters")
    if p == 1:
        baselines.append(tp)
    require(baselines, f"Task {task}: baseline missing")
    for key, result in metrics(statistics.fmean(baselines), tp, p).items():
        actual = row[key]
        require((result is None and actual is None)
                or (result is not None and math.isclose(actual, result)),
                f"Task {task}: incorrect {key}")


def verify(directory, level, partial):
    expected = {
        1: gil_schedule(level),
        2: standard_specs("pool", level),
        3: standard_specs("shared", level),
        4: granularity_schedule(level),
    }
    all_rows = []
    workload = {}
    digests = {}
    for task, specs in expected.items():
        rows = read_jsonl(directory / f"task{task}.jsonl")
        received = [(r["mode"], r["p"], r["trial"]) for r in rows]
        require(received == (specs[:len(rows)] if partial else specs),
                f"Task {task}: expected {len(specs)} ordered trials, found {len(rows)}")
        print(f"Task {task}: {len(rows)}/{len(specs)} timed trials")
        for probe in read_jsonl(directory / f"calibration_task{task}.jsonl"):
            start, end = probe["perf_counter_start_ns"], probe["perf_counter_end_ns"]
            require(end > start and math.isclose(probe["Tp"], (end - start) / 1e9),
                    f"Task {task}: invalid calibration timing")
            print(f"  Calibration: workload={probe['workload']:,} Tp={probe['Tp']:.3f} s")
        if not rows:
            continue
        workload[task], digests[task] = rows[0]["workload"], rows[0]["sha256"]
        baselines = []
        previous_end = 0
        for row in rows:
            check_trial(row, task, level, baselines)
            require(row["workload"] == workload[task] and row["sha256"] == digests[task],
                    f"Task {task}: workload or hash differs from baseline")
            require(row["perf_counter_start_ns"] >= previous_end,
                    f"Task {task}: trial timings overlap or are out of order")
            previous_end = row["perf_counter_end_ns"]
            if task in (2, 3):
                require(row["steps"] == 500 and row["columns"] == 256
                        and row["rows"] == row["workload"], f"Task {task}: invalid stencil size")
            if task == 4:
                p = row["p"]
                sizes = {"baseline": row["workload"], "static": row["workload"] // p,
                         "medium": max(1, row["workload"] // (8 * p)), "fine": 1}
                require(row["chunksize"] == sizes[row["mode"]], "Task 4: wrong chunk size")
        t1 = statistics.fmean(baselines)
        all_rows.extend(row | metrics(t1, row["Tp"], row["p"]) for row in rows)
    if 2 in digests and 3 in digests:
        require(workload[2] == workload[3] and digests[2] == digests[3],
                "Pool and SharedMemory outputs differ")
        print("Stencil SHA-256: Task 2 and Task 3 match bit-for-bit.")
    return all_rows


def print_summary(rows, level, partial):
    head = f"{'Task':>4}  {'Mode':<10} {'p':>2} {'Trial':>5} {'T1(s)':>10} {'Tp(s)':>10} {'S(p)':>9} {'E(p)':>9} {'e(p)':>10}"
    print(head)
    print("-" * len(head))
    for r in rows:
        e = "n/a" if r["karp_flatt"] is None else f"{r['karp_flatt']:.5f}"
        print(f"{r['task']:>4}  {r['mode']:<10} {r['p']:>2} {r['trial']:>5} {r['T1']:>10.3f} "
              f"{r['Tp']:>10.3f} {r['speedup']:>9.4f} {r['efficiency']:>9.4f} {e:>10}")
    total = math.fsum(r["Tp"] for r in rows)
    print(f"\nTotal measured benchmark trials: {total:.3f} s")
    if partial:
        print(f"Partial {level} run. The 7,000-second full-lab requirement is not certified.")
    elif level == "full":
        require(total >= 7000, "Measured trial time is below 7,000 seconds")
        print("Full verification passed.")
    else:
        print(f"{level.title()} verification passed. The 7,000-second requirement applies to full runs.")


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--quick", action="store_true")
    mode.add_argument("--limited", action="store_true")
    parser.add_argument("--partial", action="store_true", help="Summarize only completed trials")
    args = parser.parse_args()
    level, directory = ("quick", "quick_logs") if args.quick else (
        ("limited", "limited_logs") if args.limited else ("full", "logs")
    )
    try:
        rows = verify(ROOT / directory, level, args.partial)
        print_summary(rows, level, args.partial)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SystemExit(f"Verification failed: {error}") from error


if __name__ == "__main__":
    main()
