#!/usr/bin/env python3
"""Does a database connection pool lower the load on PostgreSQL and the response times?

Runs every combination of variant and workload BLOCKS times, in a random order inside each block.
Every trial starts from new, empty PostgreSQL, RabbitMQ and service containers.

    pip install -r ../requirements.txt -r requirements.txt
    python3 run_experiment.py                   # everything, about 40 minutes
    python3 run_experiment.py --blocks 1        # a quick try
    python3 analyse.py                          # tables and figures from results/"""
import argparse
import json
import os
import platform
import random
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
SERVICES = ["user-service", "list-service", "item-service", "notification-service", "recipe-service"]
RESET = ["postgres", "rabbitmq", "gateway", *SERVICES]        # Keycloak keeps running
VARIANTS = {"baseline": 0, "pool": 8}                         # DB_POOL_SIZE. Each service has 8 threads
WORKLOADS = {                                                 # seconds a user waits between actions
    "normal": ("1", "3"),                                     # as in docs/performance.md
    "stress": ("0.1", "0.5"),
}
USERS, SPAWN_RATE = 100, 20
EXPECTED_EVENTS = "SELECT count(*) FROM outbox WHERE routing_key = 'list.created'"


def compose(*args, pool=0, **kwargs):
    env = {**os.environ, "DB_POOL_SIZE": str(pool)}
    return subprocess.run(["docker", "compose", "-p", "grocery-exp", "-f", str(HERE / "compose.yml"), *args],
                          check=True, env=env, text=True, capture_output=True, **kwargs).stdout.strip()


def write_realm():
    """A Keycloak realm with the test users. Direct grants let Locust log in without a browser."""
    users = [{"username": f"loadtest{i}", "enabled": True, "emailVerified": True,
              "email": f"loadtest{i}@example.com", "firstName": "Load", "lastName": "Test",
              "credentials": [{"type": "password", "value": "LoadTest-Pass1"}]} for i in range(1, USERS + 1)]
    realm = {"realm": "grocery", "enabled": True, "sslRequired": "none", "users": users,
             "clients": [{"clientId": "grocery-frontend", "enabled": True, "publicClient": True,
                          "directAccessGrantsEnabled": True, "redirectUris": ["http://localhost/*"]}]}
    (HERE / "realm.json").write_text(json.dumps(realm))


def wait_for(url, seconds=120):
    import requests
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if requests.get(url, timeout=3).status_code in (200, 401):
                return
        except requests.RequestException:
            pass
        time.sleep(1)
    raise RuntimeError(f"{url} did not answer")


def sql(database, query):
    return int(compose("exec", "-T", "postgres", "psql", "-U", "grocery", "-d", database, "-tAc", query))


def correctness(created):
    """After the users have deleted their lists: did every event arrive, and is everything gone?"""
    checks = {}
    for _ in range(20):                       # the last events may need a moment
        queues = compose("exec", "-T", "rabbitmq", "rabbitmqctl", "-q", "list_queues", "name", "messages")
        messages = {n: int(c) for n, c in (l.split() for l in queues.splitlines() if l.split()[1].isdigit())}
        checks = {
            "lists_created": created,
            "list_created_events": sql("lists_db", EXPECTED_EVENTS),
            "unsent_events": sql("lists_db", "SELECT count(*) FROM outbox WHERE published_at IS NULL"),
            "messages_waiting": sum(c for n, c in messages.items() if n.endswith(".q")),
            "dead_letters": sum(c for n, c in messages.items() if n.endswith(".dlq")),
            "lists_left": sql("lists_db", "SELECT count(*) FROM grocery_lists"),
            "items_left": sql("items_db", "SELECT count(*) FROM list_items"),
            "access_rows_left": sql("items_db", "SELECT count(*) FROM list_access"),
        }
        checks["passed"] = (checks["list_created_events"] == created
                            and not any(v for k, v in checks.items() if k not in ("lists_created", "list_created_events")))
        if checks["passed"]:
            break
        time.sleep(1)
    return checks


def trial(name, variant, workload, args):
    pool = VARIANTS[variant]
    compose("rm", "-sfv", *RESET)
    compose("up", "-d", "--wait", *RESET, pool=pool)
    wait_for("http://localhost:18000/api/v2/items")
    containers = {s: compose("ps", "-q", s) for s in ["postgres", "rabbitmq", "gateway", "keycloak", *SERVICES]}
    out = args.results / f"{name}.json"
    low, high = WORKLOADS[workload]
    env = {**os.environ, "API_URL": "http://localhost:18000", "KEYCLOAK_URL": "http://localhost:18081",
           "THINK_MIN": low, "THINK_MAX": high, "WARMUP": str(args.warmup), "MEASURE": str(args.measure),
           "OUT": str(out), "CONTAINERS": json.dumps(containers)}
    command = [sys.executable, "-m", "locust", "-f", str(HERE / "locustfile_experiment.py"), "--headless",
               "-u", str(USERS), "-r", str(SPAWN_RATE), "--only-summary", "--stop-timeout", "30"]
    if args.load_cpus:
        command = ["taskset", "-c", args.load_cpus, *command]
    locust = subprocess.run(command, env=env, capture_output=True, text=True)
    if not out.exists():
        raise RuntimeError(locust.stderr[-3000:])
    data = json.loads(out.read_text())
    data = {"trial": name, "variant": variant, "workload": workload, "db_pool_size": pool,
            "finished": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "correctness": correctness(data["lists_created_in_whole_run"]), **data}
    out.write_text(json.dumps(data, indent=1))
    requests = sum(s["requests"] for k, s in data["stats"].items() if not k.startswith("EVENT"))
    failures = sum(s["failures"] for s in data["stats"].values())
    print(f"{name:26} {requests / data['seconds']:6.1f} req/s  postgres {data['cpu_seconds']['postgres'] / data['seconds'] * 100:5.1f} %"
          f"  failures {failures}  correct {data['correctness']['passed']}", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--blocks", type=int, default=5)
    parser.add_argument("--warmup", type=float, default=15)
    parser.add_argument("--measure", type=float, default=45)
    parser.add_argument("--seed", type=int, default=7011)
    parser.add_argument("--results", type=Path, default=HERE / "results")
    cpus = os.cpu_count()
    parser.add_argument("--load-cpus", default="0", help="CPU for Locust, so it does not compete with the system")
    parser.add_argument("--system-cpus", default=f"1-{cpus - 1}", help="CPUs for all containers")
    parser.add_argument("--skip-build", action="store_true")
    args = parser.parse_args()
    args.results = args.results.resolve()
    args.results.mkdir(parents=True, exist_ok=True)
    if any(args.results.glob("block*.json")):
        sys.exit(f"{args.results} already has results. Move them or choose another folder with --results.")
    os.environ["SYSTEM_CPUS"] = args.system_cpus

    if not args.skip_build:
        for service in SERVICES:
            subprocess.run(["docker", "build", "-q", "-t", f"grocery-exp-{service}", "--build-arg",
                            f"SERVICE={service}", str(REPO / "services")], check=True)
    write_realm()

    rng = random.Random(args.seed)
    plan = []
    for block in range(1, args.blocks + 1):
        order = [(v, w) for v in VARIANTS for w in WORKLOADS]
        rng.shuffle(order)
        plan += [(f"block{block}-{w}-{v}", v, w) for v, w in order]

    def output(*command):
        return subprocess.run(command, capture_output=True, text=True, cwd=REPO).stdout.strip()

    model = next((l.split(":")[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name")), "?")
    (args.results / "metadata.json").write_text(json.dumps({
        "started": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git_commit": output("git", "rev-parse", "HEAD"), "uncommitted_files": output("git", "status", "--short"),
        "cpu": model, "cpu_count": cpus, "memory_gib": round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 1),
        "platform": platform.platform(), "docker": output("docker", "version", "-f", "{{.Server.Version}}"),
        "packages": output("docker", "run", "--rm", "grocery-exp-item-service", "pip", "freeze").splitlines(),
        "users": USERS, "spawn_rate": SPAWN_RATE, "warmup_s": args.warmup, "measure_s": args.measure,
        "workloads_think_time_s": WORKLOADS, "variants_db_pool_size": VARIANTS, "seed": args.seed,
        "load_cpus": args.load_cpus, "system_cpus": args.system_cpus, "order": [p[0] for p in plan],
    }, indent=1))
    try:
        compose("up", "-d", "keycloak")
        wait_for("http://localhost:18081/realms/grocery")
        for name, variant, workload in plan:
            trial(name, variant, workload, args)
    finally:
        compose("down", "-v")


if __name__ == "__main__":
    main()
