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

# Test list operations.
def test_list_lifecycle(client, make_user):
    user = make_user("owner")
    headers = user["headers"]

    response = client.post(
        f"{BASE}/lists",
        json={"title": "Weekly shopping"},
        headers=headers
    )
    assert response.status_code == 201
    list_id = response.get_json()["id"]

    response = client.get(
        f"{BASE}/lists",
        headers=headers
    )
    assert response.status_code == 200
    assert any(item["id"] == list_id for item in response.get_json())

    response = client.patch(
        f"{BASE}/lists/{list_id}",
        json={"title": "Weekend shopping"},
        headers=headers
    )
    assert response.status_code == 200
    assert response.get_json()["title"] == "Weekend shopping"

    response = client.delete(
        f"{BASE}/lists/{list_id}",
        headers=headers
    )
    assert response.status_code == 204

    response = client.get(
        f"{BASE}/lists/{list_id}",
        headers=headers
    )
    assert response.status_code == 404


# Test item operations.
def test_item_lifecycle(client, make_user):
    user = make_user("owner")
    headers = user["headers"]

    response = client.post(
        f"{BASE}/lists",
        json={"title": "Shopping"},
        headers=headers
    )
    assert response.status_code == 201
    list_id = response.get_json()["id"]

    items_url = f"{BASE}/lists/{list_id}/items"

    response = client.post(
        items_url,
        json={"name": "Milk", "quantity": 10.5, "unit": "l"},
        headers=headers
    )
    assert response.status_code == 201

    item = response.get_json()
    item_id = item["id"]

    assert item["name"] == "Milk"
    assert float(item["quantity"]) == 10.5
    assert item["is_checked"] is False

    response = client.get(items_url, headers=headers)
    assert response.status_code == 200
    assert any(item["id"] == item_id for item in response.get_json())

    response = client.patch(
        f"{items_url}/{item_id}",
        json={"is_checked": True},
        headers=headers
    )
    assert response.status_code == 200
    assert response.get_json()["is_checked"] is True

    response = client.delete(
        f"{items_url}/{item_id}",
        headers=headers
    )
    assert response.status_code == 204

    response = client.get(items_url, headers=headers)
    assert response.status_code == 200
    assert response.get_json() == []

    response = client.delete(
        f"{items_url}/{item_id}",
        headers=headers
    )


# Check that private lists cannot be accessed by other users.
def test_private_list_access(client, make_user):
    owner = make_user("owner")
    stranger = make_user("stranger")

    response = client.post(
        f"{BASE}/lists",
        json={"title": "Private shopping"},
        headers=owner["headers"]
    )
    assert response.status_code == 201
    list_id = response.get_json()["id"]

    response = client.get(
        f"{BASE}/lists/{list_id}",
        headers=stranger["headers"]
    )
    assert response.status_code == 404

    response = client.delete(
        f"{BASE}/lists/{list_id}",
        headers=stranger["headers"]
    )
    assert response.status_code == 404

    response = client.get(
        f"{BASE}/lists/{list_id}",
        headers=owner["headers"]
    )
    assert response.status_code == 200

# Check that viewers can read but cannot modify shared lists.
def test_viewer_permissions(client, make_user):
    owner = make_user("owner")
    viewer = make_user("viewer")

    response = client.post(
        f"{BASE}/lists",
        json={"title": "Shared shopping"},
        headers=owner["headers"]
    )
    assert response.status_code == 201
    list_id = response.get_json()["id"]

    response = client.get(
        f"{BASE}/me",
        headers=viewer["headers"]
    )
    assert response.status_code == 200

    response = client.post(
        f"{BASE}/lists/{list_id}/members",
        json={"user_id": viewer["id"], "role": "viewer"},
        headers=owner["headers"]
    )
    assert response.status_code == 201

    response = client.get(
        f"{BASE}/lists/{list_id}",
        headers=viewer["headers"]
    )
    assert response.status_code == 200

    response = client.post(
        f"{BASE}/lists/{list_id}/items",
        json={"name": "Milk"},
        headers=viewer["headers"]
    )
    assert response.status_code == 403

    response = client.delete(
        f"{BASE}/lists/{list_id}",
        headers=viewer["headers"]
    )
    assert response.status_code == 403