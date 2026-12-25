#!/usr/bin/env python3
"""Sample resource use while the load test runs (for the local docker compose stack).
Writes results/monitor.csv with the columns  time_s, kind, name, value  (easy to chart).

  cpu_percent / mem_mib   per container       (docker stats)
  queue_ready / queue_unacked   per RabbitMQ queue   (messages waiting / being processed)
  pg_connections          open Postgres connections

On the cluster use instead:   kubectl --kubeconfig ~/.kube/config top pods -n grocery-list
"""
import csv
import os
import subprocess
import time

import requests

INTERVAL = 3
RABBIT_API = os.environ.get("RABBITMQ_API", "http://localhost:15672/api/queues")
RABBIT_AUTH = (os.environ.get("RABBITMQ_USER", "grocery"), os.environ.get("RABBITMQ_PASSWORD", ""))
PG_CONTAINER = os.environ.get("PG_CONTAINER", "grocery-postgres")
PG_USER = os.environ.get("POSTGRES_USER", "grocery")


def to_mib(text):
    """'123.4MiB' / '1.2GiB' / '900KiB' -> MiB as a number."""
    for unit, factor in (("GiB", 1024), ("MiB", 1), ("KiB", 1 / 1024), ("B", 1 / 1024 / 1024)):
        if text.endswith(unit):
            return round(float(text[: -len(unit)]) * factor, 1)
    return 0.0


def docker_stats():
    output = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{.Name}},{{.CPUPerc}},{{.MemUsage}}"],
                            capture_output=True, text=True, timeout=60).stdout
    for line in output.strip().splitlines():
        name, cpu, memory = line.split(",", 2)
        yield "cpu_percent", name, float(cpu.rstrip("%") or 0)
        yield "mem_mib", name, to_mib(memory.split("/")[0].strip())


def rabbit_queues():
    for queue in requests.get(RABBIT_API, auth=RABBIT_AUTH, timeout=5).json():
        yield "queue_ready", queue["name"], queue.get("messages_ready", 0)
        yield "queue_unacked", queue["name"], queue.get("messages_unacknowledged", 0)


def pg_connections():
    output = subprocess.run(["docker", "exec", PG_CONTAINER, "psql", "-U", PG_USER, "-d", "postgres", "-tAc",
                             "SELECT count(*) FROM pg_stat_activity WHERE datname IS NOT NULL"],
                            capture_output=True, text=True, timeout=15).stdout.strip()
    yield "pg_connections", "postgres", int(output or 0)


def main():
    os.makedirs("results", exist_ok=True)
    started = time.time()
    with open("results/monitor.csv", "w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["time_s", "kind", "name", "value"])
        print("Sampling every few seconds. Press Ctrl+C to stop.")
        try:
            while True:
                elapsed = round(time.time() - started, 1)
                for source in (docker_stats, rabbit_queues, pg_connections):
                    try:
                        for kind, name, value in source():
                            writer.writerow([elapsed, kind, name, value])
                    except Exception as error:     # one broken source must not stop the others
                        print(f"{source.__name__}: {error}")
                handle.flush()
                time.sleep(INTERVAL)
        except KeyboardInterrupt:
            print("Saved results/monitor.csv")


if __name__ == "__main__":
    main()
