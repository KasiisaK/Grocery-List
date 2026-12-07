
import uuid

import pytest

from common import db


@pytest.mark.parametrize(
    "name, endpoint",
    [
        ("user-service", "/api/v2/users/me"),
        ("list-service", "/api/v2/lists"),
        ("item-service", "/api/v2/items"),
        ("notification-service", "/api/v2/notifications"),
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
    ],
)
def test_invalid_token(service, name, endpoint):
    client = service(name).app.test_client()

    response = client.get(
        endpoint,
        headers={"Authorization": "Bearer invalid-token"},
    )

    assert response.status_code == 401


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


def test_read_notifications_without_token(service):
    client = service("notification-service").app.test_client()

    response = client.post("/api/v2/notifications/read")

    assert response.status_code == 401