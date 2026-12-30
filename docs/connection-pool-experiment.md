# Experiment: database connection pool

**Result:** reusing database connections cut PostgreSQL's CPU time per request by 88 % under normal load. Under stress, the
same hardware handled 3.2 times as many requests, and nothing failed in any of the 20 runs.

This follows up the [performance analysis](performance.md), which found that PostgreSQL was the most loaded part and
suspected the reason. How to run the experiment is in [loadtest/experiment](../loadtest/experiment/README.md).

## 1. Question
Our services open a new database connection for every use. PostgreSQL then starts a new process and checks the
password each time. A **connection pool** keeps some connections open and lends them out instead.

**Question:** does a pool lower the load on PostgreSQL and the response times?

**Hypothesis:** with a pool, PostgreSQL uses less CPU per request, and responses are faster under stress.

The criteria were chosen after short trial runs, but before the main experiment:

| Criterion | Result |
| --- | --- |
| PostgreSQL's CPU time per request is at least halved in every block | Met: 87 to 93 % lower |
| p95 is not worse under normal load, and is lower under stress | Met: 75 to 11 ms, and 936 to 62 ms |
| No failed requests, and no lost data or events | Met in all 20 runs |

## 2. How to read the numbers

| Word | Meaning |
| --- | --- |
| Baseline | How the system works today: a new connection for every use (`DB_POOL_SIZE=0`) |
| Pool | Up to 8 reused connections per service (`DB_POOL_SIZE=8`), one for each request thread |
| Normal load | 100 users who wait 1 to 3 seconds between actions, as in the performance analysis |
| Stress load | 100 users who wait 0.1 to 0.5 seconds between actions |
| Median | Half of the requests were faster than this |
| p95 | 95 % of the requests were faster than this. It shows how slow the slower requests are |
| CPU per request | CPU time divided by the number of requests. Fair even when one variant handles more requests |
| 100 % CPU | One full CPU core |
| ± | Standard deviation: how much the 5 runs differed from each other |
| 95 % CI | Confidence interval: the likely range for the true change. If it does not contain 0, chance is an unlikely explanation |
| Block | One round with all four combinations of variant and load, in random order |

## 3. Method

| Item | Value |
| --- | --- |
| Machine | Cloud virtual machine: Intel Xeon 2.30 GHz, 4 CPU cores, 16 GB RAM. **Not the PC used in the performance analysis** |
| CPU policy | The system shares 3 cores. The load generator has the fourth to itself |
| System | All five services with 1 gunicorn worker and 8 threads each, PostgreSQL 16, RabbitMQ 3, Keycloak 26 |
| Users | The same simulated users and mix of actions as in the performance analysis |
| Runs | 5 blocks x 4 combinations = 20 runs |
| Date | 30 December 2026 |

Both variants use the same container images. Only `DB_POOL_SIZE` differs. Each run goes like this:

1. Start new, empty copies of PostgreSQL, RabbitMQ, the gateway and the services. Only Keycloak keeps running.
2. Start 100 users over 5 seconds, then let them warm up for 15 seconds.
3. Measure for 45 seconds.
4. Let the users delete their lists, then check that no data or events were lost.

Logins, the cleanup, and repeated requests that wait for an event are left out of the response times.

## 4. Results
Mean ± standard deviation of 5 runs. The change is the mean difference within a block.

**Normal load**

| | Baseline | Pool | Change (95 % CI) |
| --- | ---: | ---: | ---: |
| PostgreSQL CPU per request (ms) | 9.5 ± 0.4 | 1.1 ± 0.1 | -8.3 (-8.8 to -7.8) |
| PostgreSQL CPU (%) | 78.3 ± 2.9 | 9.7 ± 0.4 | -68.6 (-72.2 to -64.9) |
| Median (ms) | 20.0 ± 1.9 | 5.2 ± 0.4 | -14.8 (-17.2 to -12.4) |
| p95 (ms) | 74.8 ± 10.3 | 10.6 ± 0.5 | -64.2 (-77.3 to -51.1) |
| Requests/s | 82.7 ± 1.1 | 85.2 ± 1.4 | +2.5 (+1.6 to +3.4) |
| Failures | 0 | 0 | 0 |

**Stress load**

| | Baseline | Pool | Change (95 % CI) |
| --- | ---: | ---: | ---: |
| PostgreSQL CPU per request (ms) | 8.9 ± 0.8 | 0.7 ± 0.0 | -8.2 (-9.1 to -7.2) |
| PostgreSQL CPU (%) | 134.4 ± 0.7 | 33.7 ± 0.5 | -100.7 (-101.5 to -99.8) |
| Median (ms) | 520 ± 87 | 13.8 ± 0.8 | -506 (-615 to -398) |
| p95 (ms) | 936 ± 113 | 61.8 ± 6.0 | -874 (-1018 to -731) |
| Requests/s | 152 ± 15 | 490 ± 4 | +338 (+315 to +361) |
| Failures | 0 | 0 | 0 |

![PostgreSQL's CPU time per request](../loadtest/experiment/results/figures/postgres-cpu.png)

*The bars are lower with the pool under both loads, and the dots (single runs) never overlap.*

![p95 response time](../loadtest/experiment/results/figures/response-time.png)

*Without the pool, the slower requests take about a second under stress.*

![Requests per second](../loadtest/experiment/results/figures/throughput.png)

*Under normal load the users set the pace, so both variants handle about the same number. Under stress, the baseline cannot
keep up.*

**Correctness.** The number of created lists matched the number of saved events in every run (242 to 1039 lists). No event was
left unsent or in a dead-letter queue, and nothing was left behind after the cleanup.

## 5. What it means
- **The CPU was the bottleneck, and much of it was spent on opening connections.** Under stress, the baseline used about 2.9 of
  the 3 cores, and PostgreSQL alone used 1.3. Requests had to wait. With the pool, the system used about 2.2 cores and handled
  3.2 times as many requests.
- **Our own services got cheaper too.** Their CPU time per request fell from 8.6 to 2.8 ms under stress. Opening a connection
  probably costs the client CPU as well, but we did not measure the steps separately.
- **490 requests/s is not the new maximum.** Neither the 3 cores nor the load generator was fully used. The simulated users wait
  between actions, so they set the pace. `item-service` could be the next limit: it used about 65 % of a core and runs one
  Python process.

## 6. Limits and conclusions
- Everything ran on one virtual machine. Other hardware, or the Kubernetes cluster, would give other numbers. Do not compare
  them directly with the performance analysis, which used another machine.
- Each measurement was 45 seconds with nearly empty databases, and only pool size 8 was tested.
- The users wait for an answer before they continue, so a slow system also gets fewer requests. CPU per request is therefore a
  fairer comparison than requests/s.
- Recipe import was not part of the workload.
- The first baseline run under stress was faster than the other four (179 against 143 to 152 requests/s). We do not know
  why, and kept it in the results.
- A pool can hold broken connections, for example after PostgreSQL restarts, so it tests each one before use. In one check, 20
  of 20 requests succeeded right after a restart. A restart under load was not tested.

**Conclusion:** the results support the hypothesis for this workload and machine. The pool is in `services/common/db.py` and is
**off by default**, so the live system still opens a new connection each time.

## 7. Data
| File | What |
| --- | --- |
| [summary.md](../loadtest/experiment/results/summary.md) | Every run in one table |
| [results/](../loadtest/experiment/results) | The raw data, one JSON file per run |
| [metadata.json](../loadtest/experiment/results/metadata.json) | Hardware, versions, settings and the order of the runs |
| [analyse.py](../loadtest/experiment/analyse.py) | Makes the tables and figures from the raw data |
