# VoiceGuard Sustained & Burst Profile Benchmark Report

- **Total Repeated Trials:** 15
- **Theoretical 100,000 calls/day average:** 1.157407 calls/sec
- **Scale Disclosure:** Executed runs reflect the recorded `executed_duration_scale` and `executed_offer_window_seconds` per profile; invoke `--duration-scale 1.0` for full 15m/15m/5m/3m/2m unattended runs.

| Profile | Rate (calls/s) | Offered / Trial | Scale (Offer Win s) | Median Throughput/s | P50 (ms) | P95 (ms) | P99 (ms) | P99 Reliable | Max Q Depth | Drain (s) | Lost | Dup Audits | RSS Peak (MB) |
|---|---:|---:|---:|---:|---:|---:|---:|:---:|---:|---:|---:|---:|---:|
| A | 1.2 | 54 | 0.05 (45.0s) | 1.218 | 155.177 | 264.08 | 337.296 | No (N<100) | 1.0 | 0.074 | 0 | 0 | n/a |
| B | 1.5 | 68 | 0.05 (45.333s) | 1.5153 | 140.537 | 194.721 | 215.483 | No (N<100) | 1.0 | 0.0968 | 0 | 0 | n/a |
| C | 10 | 150 | 0.05 (15.0s) | 9.8155 | 104.71 | 193.591 | 440.052 | Yes | 2.0 | 0.026 | 0 | 0 | n/a |
| D | 25 | 225 | 0.05 (9.0s) | 15.8741 | 3417.835 | 4795.909 | 5521.639 | Yes | 72.0 | 1.1738 | 0 | 0 | n/a |
| E | 50 | 300 | 0.05 (6.0s) | 15.1016 | 8441.985 | 13178.38 | 13547.519 | Yes | 91.0 | 2.2444 | 0 | 0 | n/a |

## Distributed Systems Capacity & Bottleneck Conclusions

- **100,000 calls/day (Profile A 1.2/s & Profile B 1.5/s):** Single-node SQLite WAL keeps queue depth flat (`<= 1–2`), zero lost calls, and zero duplicate audits.
- **Bursts (Profile D 25/s & Profile E 50/s):** Arrivals exceeding SQLite's ~15 calls/s serialized WAL fsync ceiling accumulate safely in durable `queue_jobs` and drain cleanly after the burst ends.
- **Proposed Production Architecture (Not Implemented):** Sustained workloads above ~15 calls/s or HA horizontal scaling require replacing SQLite with PostgreSQL (pooled writes + `SELECT ... FOR UPDATE SKIP LOCKED`) and a durable broker (Kafka / RabbitMQ / NATS JetStream).
