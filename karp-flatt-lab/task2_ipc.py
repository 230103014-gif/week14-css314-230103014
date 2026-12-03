"""Advance a 2D periodic stencil through pickled Pool.map tile messages."""

import hashlib
import time

from lab_common import (
    CTX, benchmark, calibrate, configuration, finish, prior_size, snapshot, standard_specs,
)
from stencil import STEPS, WIDTH, initial_grid, partitions, update_rows


def initialize(ready, first):
    global FIRST
    FIRST = first
    ready.wait(timeout=120)


def update_tile(job):
    tile, count, step = job
    if step == 0:
        FIRST.wait(timeout=120)
    out = bytearray(count * WIDTH)
    update_rows(tile, out, 1, count + 1, 0)
    return out, snapshot()


def run(p, size, mode):
    start = time.perf_counter_ns()
    parent = snapshot()
    grid = initial_grid(size)
    bounds = partitions(size, p)
    ready = CTX.Barrier(p + 1)
    first = CTX.Barrier(p)
    counters = {}
    with CTX.Pool(p, initializer=initialize, initargs=(ready, first)) as pool:
        ready.wait(timeout=120)
        for step in range(STEPS):
            jobs = []
            for lo, hi in bounds:
                upper = (lo - 1) % size * WIDTH
                lower = hi % size * WIDTH
                tile = grid[upper:upper + WIDTH] + grid[lo * WIDTH:hi * WIDTH] + grid[lower:lower + WIDTH]
                jobs.append((tile, hi - lo, step))
            result = pool.map(update_tile, jobs, chunksize=1)
            grid = b"".join(part for part, _ in result)
            counters.update((row["pid"], row) for _, row in result)
    digest = hashlib.sha256(grid).hexdigest()
    return finish(start, parent, digest, list(counters.values()),
                  rows=size, columns=WIDTH, steps=STEPS)


def main():
    level, directory = configuration()
    size = prior_size(directory, 2)
    first = None
    if size is None:
        if level == "quick":
            size = 8
        else:
            target, tolerance = (300, 35) if level == "full" else (20, 5)
            size, first = calibrate(run, "pool", 128, target, tolerance, 131_072,
                                    directory / "calibration_task2.jsonl")
    benchmark(2, run, standard_specs("pool", level), size, directory, level, first_row=first)


if __name__ == "__main__":
    main()
