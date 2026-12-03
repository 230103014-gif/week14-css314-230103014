"""Gravitational N-body simulation with pickled and shared state exchange."""

from array import array
import hashlib
import math
from multiprocessing.shared_memory import SharedMemory
import random
import struct
import time
from multiprocessing.connection import wait

from lab_common import CONTEXT, measure, run_task, usage

STEPS = 25
DT = 0.002
GRAVITY = 0.001
SOFTENING_SQ = 0.001


def initial_state(count):
    rng = random.Random(314)
    return array("d", (rng.uniform(-1.0, 1.0) for _ in range(4 * count)))


def advance(state, lo, hi, output, offset):
    count = len(state) // 4
    scale = DT * GRAVITY / count
    for i in range(lo, hi):
        x, y, vx, vy = state[4 * i:4 * i + 4]
        ax = ay = 0.0
        for j in range(count):
            if j == i:
                continue
            dx = state[4 * j] - x
            dy = state[4 * j + 1] - y
            dist_sq = dx * dx + dy * dy + SOFTENING_SQ
            inv_cube = 1.0 / (dist_sq * math.sqrt(dist_sq))
            ax += dx * inv_cube
            ay += dy * inv_cube
        vx += scale * ax
        vy += scale * ay
        index = 4 * (i - offset)
        output[index] = x + DT * vx
        output[index + 1] = y + DT * vy
        output[index + 2] = vx
        output[index + 3] = vy


def pool_ready(ready, first_step):
    global FIRST_STEP
    FIRST_STEP = first_step
    ready.wait(timeout=120)


def pool_step(job):
    state, lo, hi, step = job
    if step == 0:
        FIRST_STEP.wait(timeout=120)
    local = array("d", [0.0]) * (4 * (hi - lo))
    advance(state, lo, hi, local, lo)
    return local, usage()


def pool_evolution(state, bounds):
    ready = CONTEXT.Barrier(len(bounds) + 1)
    first_step = CONTEXT.Barrier(len(bounds))
    all_workers = {}
    pool = CONTEXT.Pool(len(bounds), initializer=pool_ready, initargs=(ready, first_step))
    try:
        ready.wait(timeout=120)
        setup_end = time.perf_counter_ns()
        for step in range(STEPS):
            jobs = [(state, lo, hi, step) for lo, hi in bounds]
            parts = pool.map(pool_step, jobs, chunksize=1)
            state = array("d")
            for chunk, counters in parts:
                state.extend(chunk)
                all_workers[counters["pid"]] = counters
        parallel_end = time.perf_counter_ns()
        pool.close()
    except BaseException:
        pool.terminate()
        raise
    finally:
        pool.join()
    return state, setup_end, parallel_end, list(all_workers.values())


def shared_worker(names, bounds, state_bytes, gate, ready, channel):
    blocks = [SharedMemory(name=name) for name in names]
    views = [block.buf[:state_bytes].cast("d") for block in blocks]
    try:
        channel.send(None)
        if not ready.wait(timeout=120):
            raise TimeoutError("Parent did not start shared-memory workers")
        for step in range(STEPS):
            current = views[step % 2]
            following = views[1 - step % 2]
            advance(current, *bounds, following, 0)
            # Every worker finishes reading and writing before the buffers swap.
            gate.wait(timeout=180)
        channel.send(usage())
    finally:
        for view in views:
            view.release()
        for block in blocks:
            block.close()
        channel.close()


def recv_all(channels, timeout):
    pending = set(channels)
    deadline = time.monotonic() + timeout
    result = []
    while pending:
        active = wait(pending, timeout=max(0, deadline - time.monotonic()))
        if not active:
            raise TimeoutError("Shared-memory worker did not respond")
        for channel in active:
            result.append(channel.recv())
            pending.remove(channel)
    return result


def shared_evolution(state, bounds):
    blocks = []
    processes = []
    readers = []
    state_bytes = len(state) * state.itemsize
    try:
        for _ in range(2):
            blocks.append(SharedMemory(create=True, size=state_bytes))
        blocks[0].buf[:state_bytes] = state.tobytes()
        names = tuple(block.name for block in blocks)
        ready = CONTEXT.Event()
        gate = CONTEXT.Barrier(len(bounds))
        for interval in bounds:
            reader, writer = CONTEXT.Pipe(duplex=False)
            readers.append(reader)
            with writer:
                process = CONTEXT.Process(
                    target=shared_worker, args=(names, interval, state_bytes, gate, ready, writer)
                )
                process.start()
                processes.append(process)

        recv_all(readers, timeout=120)
        setup_end = time.perf_counter_ns()
        ready.set()
        counters = recv_all(readers, timeout=3600)
        parallel_end = time.perf_counter_ns()
        final = array("d")
        final.frombytes(blocks[STEPS % 2].buf[:state_bytes])
        for process in processes:
            process.join(timeout=30)
            if process.exitcode != 0:
                raise RuntimeError(f"Shared-memory worker {process.pid} failed")
        return final, setup_end, parallel_end, counters
    finally:
        for reader in readers:
            reader.close()
        for process in processes:
            if process.is_alive():
                process.terminate()
            process.join()
        for block in blocks:
            block.close()
            block.unlink()


def run(p, base, mode):
    start = time.perf_counter_ns()
    count = round(math.sqrt(p) * base)
    # Compute ordered pair interactions with self-interactions excluded.
    interactions = STEPS * count * (count - 1)
    state = initial_state(count)
    bounds = [(count * i // p, count * (i + 1) // p) for i in range(p)]
    evolve = pool_evolution if mode == "pool" else shared_evolution
    final, setup_end, parallel_end, counters = evolve(state, bounds)
    canonical = struct.pack(f"<{len(final)}d", *final)
    digest = hashlib.sha256(canonical).hexdigest()
    return measure(
        start, setup_end, parallel_end, digest, counters,
        work=interactions, work_ratio=interactions / (STEPS * base * (base - 1)),
        particles=count, steps=STEPS,
    )


if __name__ == "__main__":
    run_task(4, run, modes=("pool", "shared_memory"), trials=1, probe=325,
             quick_base=24, target=163, window=(155, 175), max_base=10_000)
