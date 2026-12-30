# Performance analysis

## 1. Goal
Find out how many simultaneous users the v2 microservice system handles on our hardware, where it
stops scaling, and why. Compare with the v1 monolith if time allows.

## 2. Method
- Load generator: `loadtest/locustfile.py` (Locust). Each virtual user logs in to Keycloak as its own
  test user and repeats a realistic mix of actions (see the table in section 3).
- Resource monitoring while the test runs: `loadtest/monitor.py` (CPU and memory per container,
  RabbitMQ queue depth, Postgres connections).
- Event lag: time from creating a list until item-service accepts items for it (outbox, RabbitMQ and
  consumer all included).
- Each load level ran for 3 minutes, with 5 new users per second until the target was reached.

## 3. Environment and workload
| Item | Value |
| --- | --- |
| Machine | Local PC with Docker Compose Processor (3.60GHz 8 Cores, 16 GB RAM)
 |
| Services | 4 microservices, 1 gunicorn worker with 8 threads each |
| Database | one PostgreSQL 16 server, one database per service |
| Message broker | RabbitMQ 3, one queue per consuming service |
| Date of test | 23 December 2026, before recipe-service was added |

| Action | Weight | Requests it causes |
| --- | ---: | --- |
| Open a list | 6 | GET /lists/{id} (list-service), GET /items (item-service) |
| Tick an item | 4 | PATCH /items/{id} |
| Add an item | 3 | POST /items |
| Lists overview | 3 | GET /lists, GET /items/counts |
| Search users | 1 | GET /users?search= |
| Invite a member | 1 | GET /users?search=, POST /lists/{id}/members (calls user-service synchronously) |
| Create a list | 1 | POST /lists, then POST /items until the event has arrived |

## 4. Results
| Users | Requests/s | Median (ms) | p95 (ms) | p99 (ms) | Failures | Event lag p95 (ms) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 10 | 9.4 | 17 | 53 | 470 | 0 | 610 |
| 25 | 23.2 | 16 | 110 | 470 | 0 | 590 |
| 50 | 45.8 | 18 | 240 | 480 | 0 | 610 |
| 100 | 87.0 | 20 | 300 | 600 | 0 | 610 |

Numbers come from the `Aggregated` row of `loadtest/results/uNN_stats.csv`. Event lag comes from the row with
type `EVENT` in the same file.

The aggregated p95 and p99 look worse than what a user experiences. The aggregated row also contains the
event lag measurements, and the cleanup at the end of each run, when all users delete their lists at the
same moment. The p95 per action shows the normal traffic:

| p95 (ms) | 10 users | 25 users | 50 users | 100 users |
| --- | ---: | ---: | ---: | ---: |
| Open a list: GET /lists/{id} | 22 | 22 | 37 | 63 |
| Open a list: GET /items | 20 | 19 | 34 | 63 |
| Tick an item: PATCH /items/{id} | 33 | 24 | 50 | 76 |
| Add an item: POST /items | 35 | 22 | 53 | 89 |
| Invite a member: POST /lists/{id}/members | 74 | 54 | 120 | 150 |
| Cleanup: DELETE /lists/{id} | 55 | 160 | 320 | 690 |

![p95 response time per action](charts/response-times.png)

Mean CPU at full load, from `results/monitor.csv` (100 % = one CPU core):

| CPU (%) | 10 users | 25 users | 50 users | 100 users |
| --- | ---: | ---: | ---: | ---: |
| PostgreSQL | 11 | 23 | 52 | 102 |
| item-service | 5 | 11 | 26 | 49 |
| list-service | 4 | 8 | 16 | 30 |
| user-service | 2 | 3 | 4 | 8 |

![CPU per service](charts/cpu.png)

Requests per second grow almost in proportion to the number of users (9.4 to 87.0) and nothing failed, so
the system did not reach its limit in these runs.

## 5. Bottlenecks
No hard limit was reached at 100 users. The data shows what is likely to limit the system first:

1. **PostgreSQL is the most loaded component.** Its mean CPU rises from 11 % at 10 users to 102 % of a core
   at 100 users, about twice item-service (49 %). A likely contributor is that `get_conn()` in
   `services/common/db.py` opens a new database connection for each use instead of reusing one. PostgreSQL
   starts a new process for every connection. The monitor never saw more than 6 open connections at full
   load, which fits many short-lived connections. The [connection pool
   experiment](connection-pool-experiment.md) tests this.
2. **item-service is the busiest of our own services.** It averages 49 % of a core at 100 users, with one
   sample at 101 %. It runs one gunicorn worker process, and Python runs on about one core per process, so
   it would be expected to saturate at roughly 200 users with this workload (an estimate, not measured).
3. **Event lag is set by the design, not by load.** Its p95 is about 600 ms at every load level, and the
   sampled queues never had waiting messages. The outbox publisher sleeps 0.5 s when it finds nothing to
   send, which explains most of the lag. The test also retries only every 0.1 s, which adds a little.

The slowest normal action is inviting a member (p95 150 ms at 100 users), because list-service calls
user-service synchronously during the request.

## 6. Limits and conclusions
- Measured on a single machine, so the load generator competes with the system for CPU.
- Test users share one Keycloak realm, tokens are refreshed instead of re-issued on every request.
- Each load level was run once, for 3 minutes, so small differences between runs are not significant.
- The system handles 100 simultaneous users (87 requests/s) without failures, with p95 of 150 ms or less for
  the actions in the table above, apart from the cleanup. PostgreSQL CPU is expected to limit it first.
