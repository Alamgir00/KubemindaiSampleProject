# Load-Test Results and Performance Findings

## Summary

Two load-test observations are recorded below. The baseline test passed its configured latency and error thresholds. The higher-load HPA experiment produced no HTTP failures, but it did not meet the configured p95 latency objective.

## Baseline test

Command:

```bash
k6 run --summary-export=reports/k6-baseline-summary.json tests/load/taskboard-baseline-test.js
```

Observed results:

| Metric | Result |
|---|---:|
| Iterations | 646 |
| HTTP requests | 1,292 |
| Throughput | 10.7159 requests/second |
| Average response time | 13.42 ms |
| p95 response time | 21.19 ms |
| Maximum response time | 47.86 ms |
| HTTP request failure rate | 0% |
| Checks | 1,292 / 1,292 passed |

The baseline test passed its configured thresholds: HTTP failures below 1% and p95 below 500 ms.

## Higher-load HPA experiment

The automated HPA experiment generated approximately 30 virtual users at peak load and recorded:

| Metric | Result |
|---|---:|
| HTTP requests/checks | 4,047 |
| Throughput | 26.972 requests/second |
| Average response time | 630.62 ms |
| Median response time | 200.42 ms |
| p90 response time | 1.89 s |
| p95 response time | 2.02 s |
| Maximum response time | 4.05 s |
| HTTP request failure rate | 0% |
| Checks | 4,047 / 4,047 passed |

**Threshold outcome:** the p95 objective of less than 500 ms failed. The HTTP failure threshold passed.

The k6 process returned exit code 99 because the latency threshold was not met. This is a performance finding, not evidence of HTTP request failures.

## HPA observation during higher load

The HPA observed CPU utilization above its 70% target and scaled the application from 2 replicas to 4 and then 5. After load subsided and the explicit scale-down behavior was applied, the Deployment returned to its minimum of 2 replicas.

## Interpretation

- The baseline test demonstrates low latency under the lighter test profile.
- The higher-load test demonstrates successful HTTP responses while latency increased materially.
- HPA reacted to CPU utilization and increased the replica count.
- Autoscaling alone did not keep p95 latency below 500 ms during the higher-load test.
- These are separate test runs with different load profiles; the results should not be presented as a controlled before/after performance comparison.

## Recommended next investigation

1. Correlate application request latency with CPU, memory, database connection usage, and PostgreSQL query latency.
2. Inspect application worker/thread configuration and database connection pooling.
3. Review the `/api/tasks` endpoint for inefficient queries or serialization overhead.
4. Repeat the same fixed-duration, fixed-VU test after each change.
5. Keep the 500 ms p95 objective visible and report any threshold failures transparently.

Do not claim that the higher-load performance objective passed. The current evidence supports 0% HTTP failures and successful HPA scaling, but p95 latency remained above the 500 ms target.
