"""Advance the Task 2 stencil through zero-copy double-buffered state."""

import hashlib
from multiprocessing.connection import wait
from multiprocessing.shared_memory import SharedMemory
import statistics
import time

from lab_common import (
    CTX, benchmark, configuration, finish, metrics, read_jsonl, snapshot, standard_specs,
)
from stencil import STEPS, WIDTH, initial_grid, partitions, update_rows


def advance(names, lo, hi, grid_bytes, phase, ready, channel):
    blocks = [SharedMemory(name=name) for name in names]
    try:
        channel.send(None)
        if not ready.wait(timeout=120):
            raise TimeoutError("Parent did not start the stencil workers")
        for step in range(STEPS):
            with blocks[step % 2].buf[:grid_bytes] as src, \
                 blocks[1 - step % 2].buf[:grid_bytes] as dst:
                update_rows(src, dst, lo, hi, lo)
            phase.wait(timeout=180)
        channel.send(snapshot())
    finally:
        for block in blocks:
            block.close()
        channel.close()


def receive_all(channels, timeout):
    pending = set(channels)
    deadline = time.monotonic() + timeout
    rows = []
    while pending:
        available = wait(pending, timeout=max(0, deadline - time.monotonic()))
        if not available:
            raise TimeoutError("A shared-memory worker stopped responding")
        for channel in available:
            rows.append(channel.recv())
            pending.remove(channel)
    return rows


def run(p, size, mode):
    start = time.perf_counter_ns()
    parent = snapshot()
    blocks, processes, readers = [], [], []
    grid_bytes = size * WIDTH
    try:
        for _ in range(2):
            blocks.append(SharedMemory(create=True, size=grid_bytes))
        blocks[0].buf[:grid_bytes] = initial_grid(size)
        names = tuple(block.name for block in blocks)
        ready, phase = CTX.Event(), CTX.Barrier(p)
        for lo, hi in partitions(size, p):
            reader, writer = CTX.Pipe(duplex=False)
            readers.append(reader)
            with writer:
                proc = CTX.Process(target=advance, args=(names, lo, hi, grid_bytes, phase, ready, writer))
                proc.start()
                processes.append(proc)
        receive_all(readers, timeout=120)
        ready.set()
        counters = receive_all(readers, timeout=7200)
        for proc in processes:
            proc.join(timeout=20)
            if proc.exitcode != 0:
                raise RuntimeError(f"Stencil worker {proc.pid} failed")
        digest = hashlib.sha256(blocks[STEPS % 2].buf[:grid_bytes]).hexdigest()
    finally:
        for reader in readers:
            reader.close()
        for proc in processes:
            if proc.is_alive():
                proc.terminate()
            proc.join()
        for block in blocks:
            block.close()
            block.unlink()
    return finish(start, parent, digest, counters, rows=size, columns=WIDTH, steps=STEPS)


def main():
    level, directory = configuration()
    pool = read_jsonl(directory / "task2.jsonl")
    expected = standard_specs("pool", level)
    if [(r["mode"], r["p"], r["trial"]) for r in pool] != expected:
        raise SystemExit("Complete Task 2 in the same run mode before Task 3")
    size = pool[0]["workload"]
    expected_hash = pool[0]["sha256"]
    if any(row["sha256"] != expected_hash or row["workload"] != size for row in pool):
        raise SystemExit("Task 2 output or workload changed between trials")

    def check_run(p, workload, mode):
        row = run(p, workload, mode)
        if row["sha256"] != expected_hash:
            raise ValueError("Shared-memory stencil differs from Task 2")
        return row

    shared = benchmark(3, check_run, standard_specs("shared", level), size, directory, level)
    print("p   mean e(p) pool  mean e(p) shared")
    for p in (2, 4, 8):
        summaries = []
        for rows in (pool, shared):
            t1 = statistics.fmean(r["Tp"] for r in rows if r["p"] == 1)
            summaries.append(statistics.fmean(
                metrics(t1, r["Tp"], p)["karp_flatt"] for r in rows if r["p"] == p
            ))
        print(f"{p:<3} {summaries[0]:>14.6f} {summaries[1]:>17.6f}")


if __name__ == "__main__":
    main()
