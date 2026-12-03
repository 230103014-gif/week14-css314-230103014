"""Measure static and dynamic granularity on a skewed Mandelbrot workload."""

import hashlib
import math
import struct
import time

from lab_common import CTX, benchmark, calibrate, configuration, finish, prior_size, snapshot

MAX_STEPS = 2048


def initialize(rows, gate):
    global ROWS, FIRST
    ROWS, FIRST = rows, gate


def escape_time(index, rows):
    # Sorting points by real component clusters the expensive interior points.
    x = -2.1 + 3.0 * (index // rows) / rows
    y = -1.15 + 2.55 * (index % rows) / rows
    r = i = 0.0
    steps = 0
    while r * r + i * i <= 4.0 and steps < MAX_STEPS:
        r, i = r * r - i * i + x, 2.0 * r * i + y
        steps += 1
    return steps


def static_block(bounds):
    FIRST.wait(timeout=120)
    lo, hi = bounds
    start = time.perf_counter_ns()
    values = [escape_time(i, ROWS) for i in range(lo, hi)]
    return values, snapshot(), time.perf_counter_ns() - start


def dispatch_item(index):
    return escape_time(index, ROWS)


def dynamic_worker(rows, input_queue, output_queue):
    initialize(rows, None)
    counters = snapshot()
    while True:
        job = input_queue.get()
        if job is None:
            break
        index, lo, hi = job
        result = bytearray()
        for k in range(lo, hi):
            result.extend(struct.pack("<H", dispatch_item(k)))
        output_queue.put((index, result))
    output_queue.put(("done", counters, snapshot()))


def dynamic_evolution(p, rows, count, chunksize):
    # One feeder thread keeps chunks available while the parent drains results.
    from threading import Thread
    input_queue, output_queue = CTX.Queue(maxsize=4 * p), CTX.Queue(maxsize=4 * p)
    chunks = (count + chunksize - 1) // chunksize
    processes = []
    partial = [None] * chunks
    counters = []
    try:
        for _ in range(p):
            proc = CTX.Process(target=dynamic_worker,
                               args=(rows, input_queue, output_queue))
            proc.start()
            processes.append(proc)

        def feed():
            for index in range(chunks):
                lo = index * chunksize
                input_queue.put((index, lo, min(count, lo + chunksize)))
            for _ in range(p):
                input_queue.put(None)

        feeder = Thread(target=feed, daemon=True)
        feeder.start()
        from queue import Empty
        while len(counters) < p:
            try:
                message = output_queue.get(timeout=30)
            except Empty:
                if any(proc.exitcode not in (None, 0) for proc in processes):
                    raise RuntimeError("Dynamic Mandelbrot worker failed")
                continue
            if message[0] == "done":
                _, start, end = message
                end["worker_cpu_delta_ns"] = end["process_time_ns"] - start["process_time_ns"]
                counters.append(end)
            else:
                partial[message[0]] = message[1]
        feeder.join()
        for proc in processes:
            proc.join(timeout=20)
            if proc.exitcode != 0:
                raise RuntimeError(f"Mandelbrot worker {proc.pid} failed")
        return b"".join(partial), counters
    finally:
        for proc in processes:
            if proc.is_alive():
                proc.terminate()
            proc.join()
        for queue in (input_queue, output_queue):
            queue.cancel_join_thread()
            queue.close()


def run(p, size, mode):
    start = time.perf_counter_ns()
    parent = snapshot()
    rows = max(2, 1 + math.isqrt(size - 1))
    counts = []
    if mode in ("baseline", "static"):
        gate = CTX.Barrier(p)
        bounds = [(size * i // p, size * (i + 1) // p) for i in range(p)]
        with CTX.Pool(p, initializer=initialize, initargs=(rows, gate)) as pool:
            parts = pool.map(static_block, bounds, chunksize=1)
        state = b"".join(struct.pack(f"<{len(part)}H", *part) for part, _, _ in parts)
        counters = [row for _, row, _ in parts]
        counts = [elapsed for _, _, elapsed in parts]
        chunksize = size // p
    else:
        chunksize = max(1, size // (8 * p)) if mode == "medium" else 1
        state, counters = dynamic_evolution(p, rows, size, chunksize)
    digest = hashlib.sha256(state).hexdigest()
    return finish(start, parent, digest, counters, chunksize=chunksize,
                  static_chunk_times_ns=counts)


def schedule(level):
    return ([("baseline", 1, 1)] + [
        (mode, p, trial) for p in (4, 8) for mode in ("static", "medium", "fine")
        for trial in range(1, 3 if level == "full" and p == 8 else 2)
    ])


def main():
    level, directory = configuration()
    size = prior_size(directory, 4)
    first = None
    if size is None:
        if level == "quick":
            size = 128
        else:
            target, tolerance = (240, 28) if level == "full" else (20, 5)
            size, first = calibrate(run, "baseline", 4096, target, tolerance, 16_000_000,
                                    directory / "calibration_task4.jsonl")
    benchmark(4, run, schedule(level), size, directory, level, first_row=first)


if __name__ == "__main__":
    main()
