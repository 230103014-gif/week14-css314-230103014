"""Price an Asian call with randomized quasi-Monte Carlo path integration."""

from concurrent.futures import ProcessPoolExecutor
import hashlib
import math
import random
import statistics
import struct
import time

from lab_common import CONTEXT, measure, run_task, usage, worker_seed

STEPS = 64
SPOT = 100.0
STRIKE = 100.0
RATE = 0.03
VOLATILITY = 0.20
REPLICATES = 4


def lattice_slopes():
    primes = []
    candidate = 2
    while len(primes) < STEPS:
        if all(candidate % prime for prime in primes if prime * prime <= candidate):
            primes.append(candidate)
        candidate += 1
    return [math.sqrt(prime) % 1.0 for prime in primes]


SLOPES = lattice_slopes()


def integrate(count, shifts):
    # The independent random shift is fixed within each low-discrepancy sequence.
    drift = (RATE - 0.5 * VOLATILITY ** 2) / STEPS
    diffusion = VOLATILITY / math.sqrt(STEPS)
    discount = math.exp(-RATE)
    sum_payoff = 0.0
    for index in range(1, count + 1):
        up = down = SPOT
        sum_up = sum_down = 0.0
        for step in range(0, STEPS, 2):
            u1 = (shifts[step] + index * SLOPES[step]) % 1.0
            u2 = (shifts[step + 1] + index * SLOPES[step + 1]) % 1.0
            radius = diffusion * math.sqrt(-2.0 * math.log(max(u1, 1e-15)))
            angle = math.tau * u2
            for shock in (radius * math.cos(angle), radius * math.sin(angle)):
                up *= math.exp(drift + shock)
                down *= math.exp(drift - shock)
                sum_up += up
                sum_down += down
        sum_payoff += discount * (
            max(sum_up / STEPS - STRIKE, 0.0) + max(sum_down / STEPS - STRIKE, 0.0)
        ) / 2

    return sum_payoff / count


def init_gate(gate):
    global START_GATE
    START_GATE = gate


def simulate_job(worker_id, samples):
    START_GATE.wait(timeout=120)
    rng = random.Random(worker_seed(worker_id))
    replicas = min(REPLICATES, samples)
    per_replica, remainder = divmod(samples, replicas)
    estimates = [
        integrate(per_replica + (i < remainder), [rng.random() for _ in range(STEPS)])
        for i in range(replicas)
    ]
    return estimates, usage()


def run(p, base, mode):
    start = time.perf_counter_ns()
    gate = CONTEXT.Barrier(p + 1)
    with ProcessPoolExecutor(max_workers=p, mp_context=CONTEXT,
                             initializer=init_gate, initargs=(gate,)) as pool:
        jobs = [pool.submit(simulate_job, i, base) for i in range(p)]
        gate.wait(timeout=120)
        setup_end = time.perf_counter_ns()
        parts = [job.result() for job in jobs]
        parallel_end = time.perf_counter_ns()

    count = p * base
    estimates = [mean for means, _ in parts for mean in means]
    mean = statistics.fmean(estimates)
    stderr = statistics.stdev(estimates) / math.sqrt(len(estimates))
    digest = hashlib.sha256(struct.pack(f"<Q{len(estimates)}d", count, *estimates))
    return measure(start, setup_end, parallel_end, digest.hexdigest(),
                   [counters for _, counters in parts], work=count, work_ratio=p,
                   trajectories=2 * count, price=mean, standard_error=stderr,
                   independent_shifts=len(estimates))


if __name__ == "__main__":
    run_task(1, run, trials=3, probe=30_000, quick_base=100, target=197,
             window=(180, 210), max_base=100_000_000)
