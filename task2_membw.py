"""Private 64-bit arrays with forty deterministic read-modify-write passes."""

from array import array
import hashlib
import math
import random
import time

from lab_common import CONTEXT, measure, run_task, usage, worker_seed

MASK = (1 << 64) - 1
MIX = 0x9E3779B97F4A7C15
PASSES = 40


def transform(job):
    worker_id, count = job
    gate = START_GATE
    rng = random.Random(worker_seed(worker_id))
    buf = array("Q", [rng.getrandbits(64)]) * count
    gate.wait(timeout=120)
    for _ in range(PASSES):
        stride = rng.randrange(1, min(count, 128))
        while math.gcd(stride, count) != 1:
            stride = rng.randrange(1, min(count, 128))
        index = rng.randrange(count)
        salt = rng.getrandbits(64)
        for _ in range(count):
            value = buf[index]
            buf[index] = ((value ^ salt ^ index) * MIX) & MASK
            index += stride
            if index >= count:
                index -= count

    # Canonicalize the byte order used for the digest.
    import sys
    if sys.byteorder != "little":
        buf.byteswap()
    return hashlib.sha256(buf).digest(), usage()


def init_gate(gate):
    global START_GATE
    START_GATE = gate


def run(p, base, mode):
    start = time.perf_counter_ns()
    gate = CONTEXT.Barrier(p + 1)
    with CONTEXT.Pool(p, initializer=init_gate, initargs=(gate,)) as pool:
        jobs = [pool.apply_async(transform, ((i, base),)) for i in range(p)]
        gate.wait(timeout=120)
        setup_end = time.perf_counter_ns()
        parts = [job.get() for job in jobs]
        parallel_end = time.perf_counter_ns()

    digest = hashlib.sha256()
    for result, _ in parts:
        digest.update(result)
    return measure(
        start, setup_end, parallel_end, digest.hexdigest(),
        [item[1] for item in parts], work=p * base, work_ratio=p,
        sweeps=PASSES, bytes_per_worker=base * array("Q").itemsize,
        total_buffer_bytes=p * base * array("Q").itemsize,
    )


if __name__ == "__main__":
    run_task(2, run, trials=2, probe=275_000, quick_base=2000, target=153,
             window=(145, 163), max_base=24_000_000)
