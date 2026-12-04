# Phase 9: Quantitative Performance Benchmarking

## Reproducible run

Run `make benchmark`. The command runs `benchmarks.benchmark_runner` and then
`benchmarks.result_processor`. It writes one JSON object per trial to
`benchmarks/raw_results/phase9_trials.jsonl`; summaries and two SVG plots are written to
`benchmarks/reports/`.

The recorded run used Python 3.12.10, CPython, SQLite 3.49.1, Windows 11, and 12 reported
logical CPUs. It ran 33 trials: three repetitions of 12 offered calls at each of 1.2,
10, 25, 50, and 100 calls/second, plus paired 50 calls/second comparisons for the
alternate configurations. The generator seed was 20,260,317 plus repetition index.
Comparison configurations use the same seeded payloads for each paired repetition.
Inputs target an average of eight messages, 120 characters of filler text, up to eight
applicable invariants, a 10% contextual-review candidate rate, 1% invalid-input rate,
5% adversarial-text rate, and at most four simultaneous submissions. The results also
record actual rather than assumed applicable-check and contextual-evaluation rates.

The default engine has no external AI dependency. The AI-on comparison uses a
deterministic local mock; its measured latency is not an LLM inference estimate. Invalid
payloads are rejected before audit and are reported separately from processing errors.
No safety rules were changed using these performance results.

## Measured results

These are local measurements for short synthetic trials, not production projections.
The theoretical arrival rate for 100,000 calls/day is 100,000 / 86,400 =
**1.157407 calls/second**.

The four-worker durable SQLite configuration measured median completed throughput of
**1.2582 calls/second** at the 1.2 calls/second offered rate (three 12-call trials).
Its median empirical P95 end-to-end latency was 395.729 ms. At offered rates of 10,
25, 50, and 100 calls/second, median completed throughput was respectively **4.3515**,
**4.5136**, **4.3290**, and **4.3321 calls/second**. The corresponding median P95
end-to-end latencies were 1,794.112, 2,118.054, 2,521.039, and 2,593.022 ms.

At the 50 calls/second comparison point, paired median throughput was:

| Configuration | Median completed/sec | Paired median difference vs. durable 4-worker | Bootstrap 95% interval for difference |
|---|---:|---:|---:|
| Sequential direct | 5.2836 | +1.0658 | [0.5469, 1.1488] |
| Bounded direct, 4 permits | 6.0816 | +1.5160 | [0.9982, 2.8208] |
| Durable queue, 1 worker | 3.4729 | -0.8569 | [-1.0927, -0.8462] |
| Durable queue, 8 workers | 3.7195 | -0.6095 | [-0.6500, -0.5562] |
| Durable queue, 4 workers, SQLite NORMAL | 4.6857 | +0.1201 | [-0.0835, 0.6880] |
| Durable queue, 4 workers, contextual mock | 4.4067 | +0.1889 | [-0.0160, 0.2279] |

Intervals use 2,000 bootstrap resamples of the three paired trial-level differences.
With only three repetitions, intervals are coarse and should not be read as strong
inferential evidence. The SQLite NORMAL profile uses WAL, `synchronous=NORMAL`, an
8 MiB page cache, and in-memory temporary storage. Its small paired throughput change
was inconclusive; it is benchmark-only because changing sync mode affects durability
trade-offs. It was not applied to the production/default repository settings.

## Bottleneck evidence and optimization decision

At the higher offered rates, median queue-wait P95 and API-ingestion P95 reach seconds,
while deterministic verification P95 is around 128–162 ms in the 50 calls/second
baseline. This local run therefore points to the durable enqueue/queue-wait path and
contention/scheduling under saturation as the immediate bottleneck, rather than the
rule engine alone. The worker-count comparison also shows that increasing from four to
eight workers did not improve paired throughput in this workload. The benchmark-only
SQLite profile did not show a clear improvement at three repetitions.

No production optimization was selected from this small experiment. In particular,
loosening SQLite sync settings without a durability analysis would be an unsafe
trade-off. Follow-up work should profile SQLite transaction/lock wait and scheduling
under longer trials before changing persistence or default worker configuration.

## What this does not establish

The low-rate trial's median throughput is slightly above the theoretical average
arrival rate, but it contains only 12 calls per repetition and about three short trials.
It does **not** establish sustainable 100,000-calls/day capacity. Higher-rate tests
saturate around 4.3–4.5 completed calls/second in this local configuration and develop
multi-second queue and end-to-end tails. There were no processing errors or retries in
the recorded trials; this is not failure-load testing.

P50/P95/P99, queue wait, API ingestion, engine execution, end-to-end latency, error and
retry rates, CPU, Python-traced memory, database bytes/write throughput, worker
utilization, and AI-evaluated-call percentage are in the machine-readable summary and
raw JSONL. The memory figure is Python-traced peak allocation rather than process RSS.
P99 is unstable at this per-trial sample size. No production capacity claim is made:
representative hardware, real transcript distributions, durable storage, networking,
real model latency, and sustained multi-hour tests remain necessary.
