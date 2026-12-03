"""Parallel candidate extraction and parent-only global aggregation."""

from collections import Counter, defaultdict
import hashlib
import heapq
import struct
import time

from lab_common import CONTEXT, measure, run_task, usage, worker_seed

HASH_ROUNDS = 96
SORT_RUN = 4096


def init_gate(gate):
    global START_GATE
    START_GATE = gate


def extract(job):
    worker_id, count = job
    seed = worker_seed(worker_id).to_bytes(32, "big")
    candidates = []
    START_GATE.wait(timeout=120)
    for index in range(count):
        state = seed + index.to_bytes(8, "little")
        for _ in range(HASH_ROUNDS):
            state = hashlib.sha256(state).digest()
        # Keep 1/16 of tuples. Matching 16-bit prefixes are candidate collisions.
        if state[2] < 16:
            prefix = int.from_bytes(state[:2], "little")
            fingerprint = int.from_bytes(state[3:11], "little")
            candidates.append((prefix, fingerprint))
    return candidates, usage()


def aggregate(parts):
    origins = defaultdict(int)
    local_counts = [Counter() for _ in parts]
    for worker_id, (candidates, _) in enumerate(parts):
        for prefix, fingerprint in candidates:
            key = (prefix, fingerprint)
            origin = 1 << worker_id
            if not origins[key] & origin:
                local_counts[worker_id][prefix] += 1
            origins[key] |= origin

    # Zero-lag cross-correlation of worker prefix histograms.
    cross_correlation = 0
    for i, left in enumerate(local_counts):
        for right in local_counts[i + 1:]:
            cross_correlation += sum(n * right[prefix] for prefix, n in left.items())

    # Form sorted runs and perform a deterministic merge in the parent.
    runs = []
    chunk = []
    for record in origins:
        chunk.append(record)
        if len(chunk) == SORT_RUN:
            runs.append(sorted(chunk))
            chunk = []
    if chunk:
        runs.append(sorted(chunk))

    digest = hashlib.sha256(struct.pack("<QQ", len(origins), cross_correlation))
    for prefix, fingerprint in heapq.merge(*runs):
        digest.update(struct.pack("<HQB", prefix, fingerprint, origins[prefix, fingerprint]))
    return digest.hexdigest(), len(origins), cross_correlation


def run(p, base, mode):
    start = time.perf_counter_ns()
    gate = CONTEXT.Barrier(p + 1)
    with CONTEXT.Pool(p, initializer=init_gate, initargs=(gate,)) as pool:
        jobs = [pool.apply_async(extract, ((i, base),)) for i in range(p)]
        gate.wait(timeout=120)
        setup_end = time.perf_counter_ns()
        parts = [job.get() for job in jobs]
        parallel_end = time.perf_counter_ns()

    digest, distinct, cross_correlation = aggregate(parts)
    return measure(
        start, setup_end, parallel_end, digest, [item[1] for item in parts],
        work=p * base, work_ratio=p, candidate_count=sum(len(part[0]) for part in parts),
        distinct_candidates=distinct, cross_correlation=cross_correlation,
        hash_rounds=HASH_ROUNDS,
    )


if __name__ == "__main__":
    run_task(3, run, trials=2, probe=120_000, quick_base=300, target=153,
             window=(145, 163), max_base=12_000_000)
