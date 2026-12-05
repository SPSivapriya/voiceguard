# Phase 9: Local Performance Benchmark

- Repeated trials: 33
- Evidence type: locally measured synthetic workload
- Production capacity claim: **not made**
- Theoretical average for 100,000 calls/day: 1.157407 calls/sec (calculation only)

| Configuration | Offered calls/sec | Median completed/sec | Median P50 (ms) | Median P95 (ms) | Median P99 (ms) | P99 Reliable | Max Q Depth | Drain (s) | Lost | Dup Audits | Median error rate | Median CPU (% core) |
|---|---:|---:|---:|---:|---:|:---:|---:|---:|---:|---:|---:|---:|
| durable_workers_4 | 1.2 | 1.1625 | 135.503 | 201.781 | 211.956 | Yes | 1.0 | 0.1281 | 0.0 | 0.0 | 0.0 | 29.979 |
| durable_workers_4 | 10 | 9.6004 | 108.838 | 211.094 | 318.604 | Yes | 2.0 | 0.1376 | 0.0 | 0.0 | 0.0 | 52.236 |
| durable_workers_4 | 25 | 15.4087 | 1823.641 | 2491.205 | 2899.387 | Yes | 44.0 | 1.1455 | 0.0 | 0.0 | 0.0 | 66.027 |
| durable_workers_4 | 50 | 14.7743 | 2788.598 | 4541.167 | 4624.774 | Yes | 37.0 | 1.855 | 0.0 | 0.0 | 0.0 | 62.921 |
| sequential_direct | 50 | 20.8461 | 1489.3787 | 2839.1042 | 2931.2491 | Yes | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 66.434 |
| bounded_direct_4 | 50 | 36.461 | 405.7238 | 722.8784 | 1099.1211 | Yes | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 83.481 |
| durable_workers_1 | 50 | 10.7667 | 4393.353 | 7289.879 | 7570.939 | Yes | 81.0 | 6.724 | 0.0 | 0.0 | 0.0 | 65.761 |
| durable_workers_8 | 50 | 13.3558 | 3020.926 | 5063.344 | 5708.156 | Yes | 22.0 | 0.1172 | 0.0 | 0.0 | 0.0 | 59.817 |
| durable_workers_4_sqlite_normal | 50 | 18.161 | 2130.23 | 3366.218 | 3437.516 | Yes | 36.0 | 1.4045 | 0.0 | 0.0 | 0.0 | 85.546 |
| durable_workers_4_contextual_mock | 50 | 15.2934 | 2736.685 | 4295.66 | 4478.717 | Yes | 30.0 | 0.0218 | 0.0 | 0.0 | 0.0 | 62.224 |
| durable_workers_4 | 100 | 14.8903 | 3302.536 | 5672.147 | 5854.546 | Yes | 49.0 | 1.9437 | 0.0 | 0.0 | 0.0 | 62.929 |

## Interpretation & Architecture Boundaries

- Results measure this machine, the synthetic calls, SQLite, and local mock configuration only.
- Target arrival rates are offered-load scenarios, not proven production capacity.
- Confidence intervals resample independent trial-level medians; small repetition counts produce wide and coarse intervals.
- P99 from small per-trial samples is an empirical maximum-like tail statistic and is unstable.
- Python-traced memory excludes native allocations and total process resident memory.
- The contextual mock has no remote-model or real local-model inference latency.
- **Proposed Production Scale-Out Architecture (Not Implemented):** Single-node SQLite WAL serializes all writes onto one writer lock (`~15 calls/s` ceiling with `FULL` WAL sync). Moving beyond ~15 calls/s sustained throughput with strict HA requires migrating persistence to PostgreSQL (connection pool + `SELECT ... FOR UPDATE SKIP LOCKED` / group commit) paired with a durable distributed message broker (Kafka / RabbitMQ / NATS JetStream) and horizontally partitioned worker pools.
