"""Deletes login accounts in Keycloak. Only user-service uses this.

It signs in as its own Keycloak client (created by deploy/keycloak-setup.sh), so the
service never needs the Keycloak admin password."""
import os

import requests

# The address INSIDE the network, including /auth if Keycloak runs under that path
KEYCLOAK_INTERNAL_URL = os.environ.get("KEYCLOAK_INTERNAL_URL", "http://localhost:8081")
KEYCLOAK_REALM = os.environ.get("KEYCLOAK_REALM", "grocery")
ADMIN_CLIENT_ID = os.environ.get("KEYCLOAK_ADMIN_CLIENT_ID", "grocery-user-service")
ADMIN_CLIENT_SECRET = os.environ.get("KEYCLOAK_ADMIN_CLIENT_SECRET", "")

TIMEOUT = 10  # seconds


def is_configured():
    return bool(ADMIN_CLIENT_SECRET)


def delete_account(user_id):
    """Delete the account and its sessions. Raises requests.RequestException on failure.
    An account that is already gone counts as success, so a retry is safe."""
    response = requests.post(
        f"{KEYCLOAK_INTERNAL_URL}/realms/{KEYCLOAK_REALM}/protocol/openid-connect/token",
        data={
            "grant_type": "client_credentials",
            "client_id": ADMIN_CLIENT_ID,
            "client_secret": ADMIN_CLIENT_SECRET,
        },
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    token = response.json()["access_token"]

    response = requests.delete(
        f"{KEYCLOAK_INTERNAL_URL}/admin/realms/{KEYCLOAK_REALM}/users/{user_id}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=TIMEOUT,
    )
    if response.status_code != 404:
        response.raise_for_status()
