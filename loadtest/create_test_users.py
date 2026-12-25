#!/usr/bin/env python3
"""Prepare Keycloak for the load test, and remove it again afterwards.

  python3 create_test_users.py setup      # turn on "direct access grants" + create the test users
  python3 create_test_users.py teardown   # delete the test users + turn "direct access grants" off

Why direct access grants? The load generator has no browser, so it logs in with username and
password. The real app uses the browser flow, so keep this switched off outside load tests.
"""
import argparse
import os
import sys

import requests
import urllib3


class Keycloak:
    def __init__(self, base, admin_user, admin_password, verify):
        self.base, self.admin_user, self.admin_password, self.verify = base.rstrip("/"), admin_user, admin_password, verify
        self.token = None
        self._login()

    def _login(self):
        response = requests.post(
            f"{self.base}/realms/master/protocol/openid-connect/token", timeout=20, verify=self.verify,
            data={"grant_type": "password", "client_id": "admin-cli",
                  "username": self.admin_user, "password": self.admin_password})
        if response.status_code != 200:
            sys.exit(f"Could not log in as Keycloak admin: {response.status_code} {response.text[:200]}")
        self.token = response.json()["access_token"]

    def call(self, method, path, **kwargs):
        for attempt in (1, 2):
            response = requests.request(method, f"{self.base}/admin/realms{path}", timeout=30, verify=self.verify,
                                        headers={"Authorization": f"Bearer {self.token}"}, **kwargs)
            if response.status_code == 401 and attempt == 1:   # the admin token only lives for a minute
                self._login()
                continue
            return response


def set_direct_grants(kc, realm, client_id, enabled):
    response = kc.call("GET", f"/{realm}/clients", params={"clientId": client_id})
    if response.status_code != 200 or not response.json():
        sys.exit(f"Client '{client_id}' not found in realm '{realm}'")
    client = response.json()[0]
    client["directAccessGrantsEnabled"] = enabled
    kc.call("PUT", f"/{realm}/clients/{client['id']}", json=client).raise_for_status()
    print(f"direct access grants on '{client_id}': {'ON (load test only!)' if enabled else 'off'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["setup", "teardown"])
    parser.add_argument("--keycloak", default=os.environ.get("KEYCLOAK_URL", "http://localhost:8081"),
                        help="base URL; on the cluster it ends in /auth")
    parser.add_argument("--realm", default="grocery")
    parser.add_argument("--client-id", default="grocery-frontend")
    parser.add_argument("--admin-user", default="admin")
    parser.add_argument("--admin-password", default=os.environ.get("KEYCLOAK_ADMIN_PASSWORD"))
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--prefix", default="loadtest")
    parser.add_argument("--password", default=os.environ.get("LOADTEST_PASSWORD", "LoadTest-Pass1"))
    parser.add_argument("--insecure", action="store_true", help="do not verify TLS (staging certificate)")
    args = parser.parse_args()
    if not args.admin_password:
        sys.exit("Set KEYCLOAK_ADMIN_PASSWORD or pass --admin-password")
    if args.insecure:
        urllib3.disable_warnings()

    kc = Keycloak(args.keycloak, args.admin_user, args.admin_password, verify=not args.insecure)

    if args.action == "setup":
        set_direct_grants(kc, args.realm, args.client_id, True)
        created = existed = 0
        for i in range(1, args.count + 1):
            name = f"{args.prefix}{i}"
            response = kc.call("POST", f"/{args.realm}/users", json={
                "username": name, "email": f"{name}@example.com", "firstName": "Load", "lastName": f"Test{i}",
                "enabled": True, "emailVerified": True,    # complete profile, or Keycloak refuses the login
                "credentials": [{"type": "password", "value": args.password, "temporary": False}]})
            if response.status_code == 201:
                created += 1
            elif response.status_code == 409:
                existed += 1
            else:
                sys.exit(f"Creating {name} failed: {response.status_code} {response.text[:200]}")
        print(f"test users: {created} created, {existed} already existed")
    else:
        deleted = 0
        for i in range(1, args.count + 1):
            found = kc.call("GET", f"/{args.realm}/users", params={"username": f"{args.prefix}{i}", "exact": "true"})
            for user in found.json():
                kc.call("DELETE", f"/{args.realm}/users/{user['id']}").raise_for_status()
                deleted += 1
        print(f"test users deleted: {deleted}")
        set_direct_grants(kc, args.realm, args.client_id, False)


if __name__ == "__main__":
    main()
