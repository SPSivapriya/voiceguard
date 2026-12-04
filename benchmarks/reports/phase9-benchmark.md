# Phase 9: Local Performance Benchmark

- Repeated trials: 33
- Evidence type: locally measured synthetic workload
- Production capacity claim: **not made**
- Theoretical average for 100,000 calls/day: 1.157407 calls/sec (calculation only)

| Configuration | Offered calls/sec | Median completed/sec | Median P95 latency (ms) | Median P95 queue wait (ms) | Median API P95 (ms) | Median engine P95 (ms) | Median AI-evaluated calls (%) | Median error rate | Median CPU (% one core) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| durable_workers_4 | 1.2 | 1.2802 | 174.54 | 67.425 | 69.0607 | 39.4732 | 0.0% | 0.0 | 28.337 |
| durable_workers_4 | 10 | 8.5367 | 309.895 | 97.094 | 62.655 | 30.5976 | 0.0% | 0.0 | 76.596 |
| durable_workers_4 | 25 | 12.1245 | 711.828 | 284.254 | 142.5287 | 23.5294 | 0.0% | 0.0 | 56.833 |
| durable_workers_4 | 50 | 11.5945 | 767.833 | 636.182 | 655.6574 | 23.7665 | 0.0% | 0.0 | 51.549 |
| sequential_direct | 50 | 22.3604 | 316.554 | 264.8206 | n/a | 22.1821 | 0.0% | 0.0 | 75.699 |
| bounded_direct_4 | 50 | 21.1421 | 527.4306 | 187.6645 | n/a | 22.7196 | 0.0% | 0.0 | 77.655 |
| durable_workers_1 | 50 | 11.3608 | 813.812 | 707.38 | 169.3952 | 26.9848 | 0.0% | 0.0 | 63.609 |
| durable_workers_8 | 50 | 9.5997 | 1077.813 | 1004.763 | 1004.9413 | 29.7984 | 0.0% | 0.0 | 58.748 |
| durable_workers_4_sqlite_normal | 50 | 11.8374 | 730.915 | 330.763 | 301.1633 | 32.0052 | 0.0% | 0.0 | 75.525 |
| durable_workers_4_contextual_mock | 50 | 12.454 | 787.349 | 665.653 | 657.0608 | 24.3798 | 25.0% | 0.0 | 60.0 |
| durable_workers_4 | 100 | 10.4857 | 777.783 | 609.162 | 565.1143 | 27.2071 | 0.0% | 0.0 | 54.613 |

## Interpretation

- Results measure this machine, the synthetic calls, SQLite, and local mock configuration only.
- Target arrival rates are offered-load scenarios, not proven production capacity.
- Confidence intervals resample independent trial-level medians; small repetition counts produce wide and coarse intervals.
- P99 from small per-trial samples is an empirical maximum-like tail statistic and is unstable.
- Python-traced memory excludes native allocations and total process resident memory.
- The contextual mock has no remote-model or real local-model inference latency.

Local throughput extrapolation is intentionally not presented as a production projection. Production claims require representative hardware, workload, database durability settings, network path, and sustained multi-hour testing.
