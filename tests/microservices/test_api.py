
import re
import uuid

import pytest
import requests
import yaml

from common import db, keycloak_admin


@pytest.mark.parametrize(
    "name, endpoint",
    [
        ("user-service", "/api/v2/users/me"),
        ("list-service", "/api/v2/lists"),
        ("item-service", "/api/v2/items"),
        ("notification-service", "/api/v2/notifications"),
        ("recipe-service", "/api/v2/recipes"),
    ],
)
def test_missing_token(service, name, endpoint):
    client = service(name).app.test_client()

    response = client.get(endpoint)

    assert response.status_code == 401


@pytest.mark.parametrize(
    "name, endpoint",
    [
        ("user-service", "/api/v2/users/me"),
        ("list-service", "/api/v2/lists"),
        ("item-service", "/api/v2/items"),
        ("notification-service", "/api/v2/notifications"),
        ("recipe-service", "/api/v2/recipes"),
    ],
)
def test_invalid_token(service, name, endpoint):
    client = service(name).app.test_client()

    response = client.get(
        endpoint,
        headers={"Authorization": "Bearer invalid-token"},
    )

    assert response.status_code == 401


# API documentation

@pytest.mark.parametrize(
    "name, path",
    [
        ("user-service", "/api/v2/users"),
        ("list-service", "/api/v2/lists"),
        ("item-service", "/api/v2/items"),
        ("notification-service", "/api/v2/notifications"),
        ("recipe-service", "/api/v2/recipes"),
    ],
)
def test_openapi_matches_the_code(service, name, path):
    """Fails if an endpoint is added or removed without updating openapi.yaml."""
    app = service(name).app

    response = app.test_client().get(f"{path}/openapi.yaml")

    assert response.status_code == 200
    documented = {
        (method.upper(), url)
        for url, operations in yaml.safe_load(response.data)["paths"].items()
        for method in operations
        if method != "parameters"
    }
    implemented = {
        (method, re.sub(r"<(?:\w+:)?(\w+)>", r"{\1}", rule.rule))
        for rule in app.url_map.iter_rules()
        for method in rule.methods - {"HEAD", "OPTIONS"}
        if rule.rule.startswith("/api/") and not rule.rule.endswith("/openapi.yaml")
    }
    assert documented == implemented


# User service

def test_user_profile(service, auth_headers):
    client = service("user-service").app.test_client()
    headers = auth_headers(username="alice")

    response = client.get("/api/v2/users/me", headers=headers)

    assert response.status_code == 200
    assert response.json["username"] == "alice"


def test_invalid_user_search(service, auth_headers):
    client = service("user-service").app.test_client()

    response = client.get(
        "/api/v2/users?search=" + "a" * 51,
        headers=auth_headers(),
    )

    assert response.status_code == 400


def test_unknown_user(service, auth_headers):
    client = service("user-service").app.test_client()

    response = client.get(
        f"/api/v2/users/{uuid.uuid4()}",
        headers=auth_headers(),
    )

    assert response.status_code == 404


def user_and_event_counts():
    with db.get_conn() as conn:
        users = conn.execute("SELECT count(*) AS n FROM users").fetchone()["n"]
        events = conn.execute(
            "SELECT count(*) AS n FROM outbox WHERE routing_key = 'user.deleted'"
        ).fetchone()["n"]
    return users, events


def test_delete_account(service, auth_headers, monkeypatch):
    client = service("user-service").app.test_client()
    user_id = uuid.uuid4()
    headers = auth_headers(user_id)
    deleted = []
    monkeypatch.setattr(keycloak_admin, "ADMIN_CLIENT_SECRET", "test")
    monkeypatch.setattr(keycloak_admin, "delete_account", deleted.append)
    client.get("/api/v2/users/me", headers=headers)

    response = client.delete("/api/v2/users/me", headers=headers)

    assert response.status_code == 204
    assert deleted == [user_id]
    assert user_and_event_counts() == (0, 1)


def test_delete_account_when_keycloak_fails(service, auth_headers, monkeypatch):
    client = service("user-service").app.test_client()
    headers = auth_headers()

    def fail(user_id):
        raise requests.ConnectionError("Keycloak is down")

    monkeypatch.setattr(keycloak_admin, "ADMIN_CLIENT_SECRET", "test")
    monkeypatch.setattr(keycloak_admin, "delete_account", fail)
    client.get("/api/v2/users/me", headers=headers)

    response = client.delete("/api/v2/users/me", headers=headers)

    # Nothing may be half deleted
    assert response.status_code == 502
    assert user_and_event_counts() == (1, 0)


def test_delete_account_not_configured(service, auth_headers, monkeypatch):
    client = service("user-service").app.test_client()
    headers = auth_headers()
    monkeypatch.setattr(keycloak_admin, "ADMIN_CLIENT_SECRET", "")
    client.get("/api/v2/users/me", headers=headers)

    response = client.delete("/api/v2/users/me", headers=headers)

    assert response.status_code == 503
    assert user_and_event_counts() == (1, 0)


# List service

def test_list_lifecycle(service, auth_headers):
    client = service("list-service").app.test_client()
    headers = auth_headers()

    response = client.post(
        "/api/v2/lists",
        json={"title": "Weekly shopping"},
        headers=headers,
    )

    assert response.status_code == 201
    list_id = response.json["id"]

    response = client.get("/api/v2/lists", headers=headers)
    assert response.status_code == 200
    assert len(response.json) == 1

    endpoint = f"/api/v2/lists/{list_id}"

    response = client.get(endpoint, headers=headers)
    assert response.status_code == 200

    response = client.patch(
        endpoint,
        json={"title": "Weekend shopping"},
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json["title"] == "Weekend shopping"

    response = client.delete(endpoint, headers=headers)
    assert response.status_code == 204

    response = client.get(endpoint, headers=headers)
    assert response.status_code == 404


@pytest.mark.parametrize("title", ["", "   "])
def test_invalid_list_title(service, auth_headers, title):
    client = service("list-service").app.test_client()

    response = client.post(
        "/api/v2/lists",
        json={"title": title},
        headers=auth_headers(),
    )

    assert response.status_code == 400


# Item service

def test_item_lifecycle(service, auth_headers):
    module = service("item-service")
    client = module.app.test_client()

    user_id = uuid.uuid4()
    headers = auth_headers(user_id)

    # Simulate the event sent by list-service.
    with db.get_conn() as conn:
        module.on_event(
            conn,
            {
                "routing_key": "list.created",
                "payload": {
                    "list_id": 1,
                    "owner_id": str(user_id),
                },
            },
        )

    response = client.post(
        "/api/v2/items",
        json={
            "list_id": 1,
            "name": "Milk",
            "quantity": 1.5,
            "unit": "l",
        },
        headers=headers,
    )

    assert response.status_code == 201
    assert response.json["quantity"] == 1.5

    item_id = response.json["id"]
    endpoint = f"/api/v2/items/{item_id}"

    response = client.get(
        "/api/v2/items?list_id=1",
        headers=headers,
    )

    assert response.status_code == 200
    assert len(response.json) == 1

    response = client.patch(
        endpoint,
        json={"is_checked": True},
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json["is_checked"] is True

    response = client.delete(endpoint, headers=headers)
    assert response.status_code == 204


@pytest.mark.parametrize("quantity", [0, -1, "abc", True])
def test_invalid_quantity(service, auth_headers, quantity):
    client = service("item-service").app.test_client()

    response = client.post(
        "/api/v2/items",
        json={
            "list_id": 1,
            "name": "Milk",
            "quantity": quantity,
        },
        headers=auth_headers(),
    )

    assert response.status_code == 400


def test_viewer_cannot_add_item(service, auth_headers):
    module = service("item-service")
    client = module.app.test_client()
    user_id = uuid.uuid4()

    with db.get_conn() as conn:
        module.upsert_access(conn, 1, user_id, "viewer")

    response = client.post(
        "/api/v2/items",
        json={"list_id": 1, "name": "Bread"},
        headers=auth_headers(user_id),
    )

    assert response.status_code == 403


# Notification service

def test_notification_lifecycle(service, auth_headers):
    module = service("notification-service")
    client = module.app.test_client()

    user_id = uuid.uuid4()
    headers = auth_headers(user_id)

    event = {
        "event_id": str(uuid.uuid4()),
        "routing_key": "member.added",
        "payload": {
            "user_id": str(user_id),
            "invited_by": "alice",
            "list_title": "Shopping",
            "role": "viewer",
        },
    }

    # Deliver the same event twice.
    with db.get_conn() as conn:
        module.on_event(conn, event)
        module.on_event(conn, event)

    response = client.get(
        "/api/v2/notifications",
        headers=headers,
    )

    assert response.status_code == 200
    assert len(response.json) == 1
    assert response.json[0]["is_read"] is False

    response = client.post(
        "/api/v2/notifications/read",
        headers=headers,
    )

    assert response.status_code == 204

    response = client.get(
        "/api/v2/notifications",
        headers=headers,
    )

    assert response.json[0]["is_read"] is True


def test_deleted_user_loses_notifications(service, auth_headers):
    module = service("notification-service")
    client = module.app.test_client()
    deleted_user, other_user = uuid.uuid4(), uuid.uuid4()

    with db.get_conn() as conn:
        for user_id in (deleted_user, other_user):
            conn.execute(
                "INSERT INTO notifications (user_id, message) VALUES (%s, 'hi')", (user_id,)
            )
        module.on_event(conn, {
            "event_id": str(uuid.uuid4()),
            "routing_key": "user.deleted",
            "payload": {"user_id": str(deleted_user)},
        })

    for user_id, expected in ((deleted_user, 0), (other_user, 1)):
        response = client.get("/api/v2/notifications", headers=auth_headers(user_id))
        assert len(response.json) == expected


def test_read_notifications_without_token(service):
    client = service("notification-service").app.test_client()

    response = client.post("/api/v2/notifications/read")

    assert response.status_code == 401