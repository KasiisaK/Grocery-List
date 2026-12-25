# Load test (REQ17 + REQ18)

`locustfile.py` simulates users of the grocery app against the v2 microservices.
`create_test_users.py` prepares Keycloak, `monitor.py` records CPU, memory, queue depth and
database connections while the test runs.

## One-time setup
```bash
cd loadtest
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export KEYCLOAK_ADMIN_PASSWORD=...        # the Keycloak admin password
python3 create_test_users.py setup --count 100
```

## Run against the local docker compose stack (gateway on :8000, Keycloak on :8081)
```bash
# terminal 1
python3 monitor.py
# terminal 2: one run per load level
locust -f locustfile.py --headless -u 10  -r 5 -t 3m --csv results/u10  --html results/u10.html
locust -f locustfile.py --headless -u 25  -r 5 -t 3m --csv results/u25  --html results/u25.html
locust -f locustfile.py --headless -u 50  -r 5 -t 3m --csv results/u50  --html results/u50.html
locust -f locustfile.py --headless -u 100 -r 5 -t 3m --csv results/u100 --html results/u100.html
```
`-u` = simulated users, `-r` = new users per second, `-t` = duration. Add
`THINK_MIN=0.1 THINK_MAX=0.5` in front for a harder stress test.
Or run `locust -f locustfile.py` without `--headless` and use the web page on http://localhost:8089.

## Run against the cluster
```bash
export API_URL=https://group-13-m7011e-ltu.se KEYCLOAK_URL=https://group-13-m7011e-ltu.se/auth
python3 create_test_users.py setup --count 50      # add --insecure while using the staging certificate
locust -f locustfile.py --headless -u 10 -r 2 -t 2m --csv results/cluster-u10
```
Watch resources on the VM with `kubectl --kubeconfig ~/.kube/config top pods -n grocery-list`.

## Clean up
```bash
python3 create_test_users.py teardown --count 100   # deletes the test users, turns direct grants OFF again
```
