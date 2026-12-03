import pytest

BASE = "/api/v1"


# Check that the backend is running.
def test_health(client):
    response = client.get(f"{BASE}/health")

    assert response.status_code == 200
    assert response.get_json()["status"] == "ok"


# Reject requests without a JWT token.
def test_missing_token(client):
    response = client.get(f"{BASE}/lists")

    assert response.status_code == 401


# Reject invalid JWT tokens.
def test_invalid_token(client, make_user):
    response = client.get(
        f"{BASE}/lists",
        headers={"Authorization": "Bearer invalid"}
    )

    assert response.status_code == 401


# Reject expired JWT tokens.
def test_expired_token(client, make_user):
    user = make_user("expired_user", expires_in=-60)

    response = client.get(
        f"{BASE}/lists",
        headers=user["headers"]
    )

    assert response.status_code == 401


# Verify list creation and retrieval.
def test_create_list(client, make_user):
    user = make_user("owner")

    response = client.post(
        f"{BASE}/lists",
        json={"title": "   Breakfast   "},
        headers=user["headers"]
    )

    assert response.status_code == 201
    assert response.get_json()["title"] == "Breakfast"

    list_id = response.get_json()["id"]

    response = client.get(
        f"{BASE}/lists/{list_id}",
        headers=user["headers"]
    )

    assert response.status_code == 200
    assert response.get_json()["title"] == "Breakfast"


# Reject empty and whitespace-only titles.
@pytest.mark.parametrize("title", ["", "   "])
def test_invalid_title(client, make_user, title):
    user = make_user("owner")

    response = client.post(
        f"{BASE}/lists",
        json={"title": title},
        headers=user["headers"]
    )

    assert response.status_code == 400


# Reject invalid item quantities.
@pytest.mark.parametrize("quantity", [0, -1, "abc", True])
def test_invalid_quantity(client, make_user, quantity):
    user = make_user("owner")

    response = client.post(
        f"{BASE}/lists",
        json={"title": "Shopping"},
        headers=user["headers"]
    )

    assert response.status_code == 201

    list_id = response.get_json()["id"]

    response = client.post(
        f"{BASE}/lists/{list_id}/items",
        json={
            "name": "Milk",
            "quantity": quantity,
            "unit": "l"
        },
        headers=user["headers"]
    )

    assert response.status_code == 400