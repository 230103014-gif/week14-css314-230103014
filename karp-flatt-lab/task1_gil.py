"""Compare fixed-size CPU-bound Python workloads with threads and processes."""

from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
import hashlib
import struct
import threading
import time

from lab_common import (
    CTX, WORKERS, benchmark, calibrate, configuration, finish, machine_seed,
    physical_cores, prior_size, snapshot,
)

MASK = (1 << 64) - 1
MODULUS = (1 << 127) - 1


def trial_primes():
    primes = []
    for n in range(2, 1002):
        if all(n % p for p in primes if p * p <= n):
            primes.append(n)
    return primes


SMALL_PRIMES = trial_primes()


def prime_gap(low):
    high = low + 64
    sieve = bytearray(b"\x01") * (high - low)
    for prime in SMALL_PRIMES:
        if prime * prime >= high:
            break
        first = max(prime * prime, (low + prime - 1) // prime * prime)
        if first < high:
            sieve[first - low::prime] = bytes(1 + (high - 1 - first) // prime)
    previous = largest = 0
    for i, marked in enumerate(sieve):
        if marked:
            n = low + i
            if previous:
                largest = max(largest, n - previous)
            previous = n
    return largest


def initialize(gate, stop):
    global GATE, STOP
    GATE, STOP = gate, stop


def work(bounds, seed):
    GATE.wait(timeout=120)
    salt = int.from_bytes(seed[:8], "little")
    gaps = total = exclusive = 0
    for index in range(*bounds):
        if index % 64 == 0:
            if STOP is not None and STOP.is_set():
                break
            gaps += prime_gap(2 + ((index ^ salt) % 1_000_000))
        state = hashlib.sha256(seed + struct.pack("<Q", index)).digest()
        number = pow(int.from_bytes(state[:16], "little"), 65537, MODULUS)
        value = number & MASK
        total = (total + value) & MASK
        exclusive ^= value
    return total, exclusive, gaps, snapshot()


def run(p, size, mode):
    start = time.perf_counter_ns()
    parent = snapshot()
    seed = machine_seed()
    gate = threading.Barrier(p) if mode == "threads" else CTX.Barrier(p)
    stop = threading.Event() if mode == "threads" else None
    if mode == "threads":
        pool = ThreadPoolExecutor(max_workers=p, initializer=initialize, initargs=(gate, stop))
    else:
        pool = ProcessPoolExecutor(max_workers=p, mp_context=CTX,
                                   initializer=initialize, initargs=(gate, stop))
    with pool:
        jobs = [pool.submit(work, (size * i // p, size * (i + 1) // p), seed)
                for i in range(p)]
        try:
            parts = [job.result() for job in jobs]
        except KeyboardInterrupt:
            if stop is not None:
                stop.set()
            raise

    total = sum(row[0] for row in parts) & MASK
    exclusive = 0
    for row in parts:
        exclusive ^= row[1]
    gaps = sum(row[2] for row in parts)
    digest = hashlib.sha256(struct.pack("<QQQ", total, exclusive, gaps)).hexdigest()
    return finish(start, parent, digest, [row[3] for row in parts])


def schedule(level):
    repeats = range(1, 4 if level == "full" else 2)
    return ([("processes", 1, i) for i in repeats]
            + [(mode, p, i) for mode in ("threads", "processes")
               for p in WORKERS[1:] for i in repeats])


def main():
    level, directory = configuration()
    cores = physical_cores()
    size = prior_size(directory, 1)
    first = None
    if size is None:
        if level == "quick":
            size = 2048
        else:
            target, tolerance = (810, 90) if level == "full" else (25, 6)
            size, first = calibrate(
                run, "processes", 25_000, target, tolerance, 1_000_000_000,
                directory / "calibration_task1.jsonl",
            )
            if level == "full" and cores < 8:
                size = max(2, size // 4)
                first = None
    benchmark(1, run, schedule(level), size, directory, level, first_row=first,
              extra={"physical_cores": cores})


if __name__ == "__main__":
    main()
