"""Load test for the Grocery List v2 microservices (REQ17 + REQ18).

Every simulated user logs in to Keycloak as its own test user and then behaves like a real
person: mostly reading lists and ticking items, sometimes adding items, creating lists,
searching for people and inviting them.

It also measures something specific to this architecture: the EVENT LAG, i.e. how long it
takes after a list is created until item-service (which only learns about the list through a
RabbitMQ event) accepts items for it.

Run (see loadtest/README.md):
    locust -f locustfile.py --headless -u 50 -r 5 -t 3m --csv results/u50 --html results/u50.html
"""
import itertools
import os
import random
import time

from locust import HttpUser, between, task
from locust.exception import StopUser

KEYCLOAK_URL = os.environ.get("KEYCLOAK_URL", "http://localhost:8081").rstrip("/")  # on the cluster: https://DOMAIN/auth
REALM = os.environ.get("KEYCLOAK_REALM", "grocery")
CLIENT_ID = os.environ.get("KEYCLOAK_CLIENT_ID", "grocery-frontend")
PASSWORD = os.environ.get("LOADTEST_PASSWORD", "LoadTest-Pass1")
PREFIX = os.environ.get("LOADTEST_PREFIX", "loadtest")
USER_COUNT = int(os.environ.get("LOADTEST_USERS", "100"))     # how many test users exist in Keycloak
THINK_MIN = float(os.environ.get("THINK_MIN", "1"))           # seconds a user "thinks" between actions
THINK_MAX = float(os.environ.get("THINK_MAX", "3"))
SYNC_TIMEOUT = 10                                             # give up waiting for an event after 10 s

TOKEN_URL = f"{KEYCLOAK_URL}/realms/{REALM}/protocol/openid-connect/token"
API = "/api/v2"

_next_user = itertools.count()   # hands out loadtest1, loadtest2, ... to the simulated users


class GroceryUser(HttpUser):
    host = os.environ.get("API_URL", "http://localhost:8000")   # the gateway / ingress
    wait_time = between(THINK_MIN, THINK_MAX)

    # ------------------------------------------------------------------ setup / teardown
    def on_start(self):
        self.username = f"{PREFIX}{next(_next_user) % USER_COUNT + 1}"
        self.access_token = None
        self.refresh_token = None
        self.expires_at = 0.0
        self.lists = {}              # list id -> ids of the items we know about
        self.ensure_token()
        if not self.access_token:
            raise StopUser()         # could not log in: nothing useful to simulate
        self.request("GET", "/users/me", "GET /users/me")   # creates the profile, like the real app
        self.create_list()

    def on_stop(self):
        for list_id in list(self.lists):                    # clean up the data we created
            self.request("DELETE", f"/lists/{list_id}", "DELETE /lists/{id} (cleanup)", ok=(204, 404))

    # ------------------------------------------------------------------ authentication
    def ensure_token(self):
        if time.time() < self.expires_at - 30:
            return
        if self.refresh_token and self._token_request(      # refreshing is much cheaper for Keycloak
                {"grant_type": "refresh_token", "refresh_token": self.refresh_token,
                 "client_id": CLIENT_ID}, "keycloak: refresh token"):
            return
        self._token_request(
            {"grant_type": "password", "client_id": CLIENT_ID,
             "username": self.username, "password": PASSWORD}, "keycloak: login")

    def _token_request(self, data, name):
        with self.client.post(TOKEN_URL, data=data, name=name, catch_response=True) as response:
            if response.status_code != 200:
                response.failure(f"{response.status_code} {response.text[:100]}")
                return False
            tokens = response.json()
            response.success()
        self.access_token = tokens["access_token"]
        self.refresh_token = tokens.get("refresh_token")
        self.expires_at = time.time() + tokens["expires_in"]
        return True

    # ------------------------------------------------------------------ helper
    def request(self, method, path, name, ok=(200,), **kwargs):
        """Send an authenticated API request and record it in the statistics under `name`.
        Returns the response, or None if the status code was not in `ok`."""
        self.ensure_token()
        headers = {"Authorization": f"Bearer {self.access_token}"}
        with self.client.request(method, API + path, name=name, headers=headers,
                                 catch_response=True, **kwargs) as response:
            if response.status_code in ok:
                response.success()
                return response
            response.failure(f"{response.status_code} {response.text[:100]}")
            return None

    def create_list(self):
        """Create a list, then wait until item-service accepts items for it, and record how long
        that took (the event lag: outbox -> RabbitMQ -> item-service)."""
        response = self.request("POST", "/lists", "POST /lists", ok=(201,),
                                json={"title": f"load test {random.randint(1, 10**6)}"})
        if response is None:
            return
        list_id = response.json()["id"]
        self.lists[list_id] = []

        started = time.perf_counter()
        error = None
        while True:
            # 404 is expected until the list.created event has reached item-service
            response = self.request("POST", "/items", "POST /items (retried until list.created arrives)",
                                    ok=(201, 404),
                                    json={"list_id": list_id, "name": "first item", "quantity": 1, "unit": "st"})
            if response is not None and response.status_code == 201:
                self.lists[list_id].append(response.json()["id"])
                break
            if time.perf_counter() - started > SYNC_TIMEOUT:
                error = Exception(f"list not usable in item-service after {SYNC_TIMEOUT} s")
                break
            time.sleep(0.1)
        lag_ms = (time.perf_counter() - started) * 1000
        self.environment.events.request.fire(
            request_type="EVENT", name="lag: list.created -> usable in item-service",
            response_time=lag_ms, response_length=0, exception=error, context={})

    # ------------------------------------------------------------------ what users do
    @task(6)
    def open_list(self):
        """Open a list: the frontend asks list-service and item-service."""
        if not self.lists:
            return
        list_id = random.choice(list(self.lists))
        self.request("GET", f"/lists/{list_id}", "GET /lists/{id}")
        response = self.request("GET", f"/items?list_id={list_id}", "GET /items?list_id=")
        if response is not None:
            self.lists[list_id] = [item["id"] for item in response.json()]

    @task(4)
    def tick_item(self):
        pairs = [(lst, item) for lst, items in self.lists.items() for item in items]
        if not pairs:
            return
        _, item_id = random.choice(pairs)
        self.request("PATCH", f"/items/{item_id}", "PATCH /items/{id}",
                     json={"is_checked": random.choice([True, False])})

    @task(3)
    def add_item(self):
        if not self.lists:
            return
        list_id = random.choice(list(self.lists))
        response = self.request("POST", "/items", "POST /items", ok=(201,),
                                json={"list_id": list_id, "name": f"item {random.randint(1, 9999)}",
                                      "quantity": random.randint(1, 5), "unit": "st"})
        if response is not None:
            self.lists[list_id].append(response.json()["id"])

    @task(3)
    def lists_overview(self):
        """The left-hand panel: lists from list-service, counts from item-service."""
        response = self.request("GET", "/lists", "GET /lists")
        if response is not None and response.json():
            ids = ",".join(str(lst["id"]) for lst in response.json())
            self.request("GET", f"/items/counts?list_ids={ids}", "GET /items/counts")

    @task(1)
    def search_users(self):
        self.request("GET", f"/users?search={PREFIX}{random.randint(1, 9)}", "GET /users?search=")

    @task(1)
    def invite_member(self):
        """Needs a synchronous call list-service -> user-service, then an event for the other services."""
        if not self.lists:
            return
        response = self.request("GET", f"/users?search={PREFIX}", "GET /users?search=")
        candidates = response.json() if response is not None else []
        if not candidates:
            return
        target = random.choice(candidates)
        list_id = random.choice(list(self.lists))
        # 409 = already a member, 404 = that test user has not logged in yet. Both are normal here.
        self.request("POST", f"/lists/{list_id}/members", "POST /lists/{id}/members",
                     ok=(201, 409, 404), json={"user_id": target["id"], "role": "viewer"})

    @task(1)
    def new_list(self):
        self.create_list()
