"""The same simulated users as loadtest/locustfile.py, but only a fixed window after the warm-up is
measured. Login, ramp-up, warm-up and the cleanup at the end are left out of the numbers.
Started by run_experiment.py, which sets the variables. Writes one JSON file per trial."""
import json
import os
import subprocess
import sys
import time

import gevent
from locust import events

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from locustfile import GroceryUser  # noqa: E402,F401  (Locust finds the user class here)

WARMUP = float(os.environ["WARMUP"])        # seconds after the last user has started
MEASURE = float(os.environ["MEASURE"])
OUT = os.environ["OUT"]
CONTAINERS = json.loads(os.environ["CONTAINERS"])    # service name -> container id
created = {"lists": 0}


@events.request.add_listener
def count_lists(name, exception, **_):
    if name == "POST /lists" and exception is None:
        created["lists"] += 1


def cpu_seconds():
    """CPU time used by each container so far, from the kernel's own counter: microseconds in
    cgroup v2, or nanoseconds in the older v1."""
    script = "cat /sys/fs/cgroup/cpu.stat 2>/dev/null || cat /sys/fs/cgroup/cpuacct/cpuacct.usage"

    def read(item):
        text = subprocess.run(["docker", "exec", item[1], "sh", "-c", script], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, check=True).stdout.split()
        return item[0], int(text[1]) / 1e6 if text[0] == "usage_usec" else int(text[0]) / 1e9
    jobs = [gevent.spawn(read, item) for item in CONTAINERS.items()]
    gevent.joinall(jobs, raise_error=True)
    return dict(job.value for job in jobs)


def measure(environment):
    try:
        measure_window(environment)
    except Exception:
        environment.runner.quit()           # no result file, so run_experiment.py reports the error
        raise


def measure_window(environment):
    stats = environment.stats
    gevent.sleep(WARMUP)
    cpu_before, own_before = cpu_seconds(), time.process_time()
    stats.clear_all()
    started = time.monotonic()
    gevent.sleep(MEASURE)
    seconds = time.monotonic() - started
    rows = {}
    for (name, method), entry in stats.entries.items():
        rows[f"{method} {name}"] = {
            "requests": entry.num_requests, "failures": entry.num_failures,
            "histogram": {str(ms): n for ms, n in entry.response_times.items()},
        }
    cpu_after, own_after = cpu_seconds(), time.process_time()
    result = {
        "seconds": seconds, "users": environment.runner.user_count, "stats": rows,
        "cpu_seconds": {k: cpu_after[k] - cpu_before[k] for k in cpu_before},
        "load_generator_cpu_seconds": own_after - own_before,
        "errors": [error.to_dict() for error in stats.errors.values()],
    }
    environment.runner.quit()               # on_stop deletes the lists that the users created
    result["lists_created_in_whole_run"] = created["lists"]
    with open(OUT, "w") as handle:
        json.dump(result, handle, indent=1)


@events.spawning_complete.add_listener
def start_measuring(**_):
    gevent.spawn(measure, env["it"])


env = {}


@events.init.add_listener
def remember(environment, **_):
    env["it"] = environment
