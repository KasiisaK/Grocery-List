
import importlib.util
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa


TEST_DATABASE = (
    "postgresql://grocery_test:test_only@test-db:5432/"
)

# Prevent tests from using the real application database.
if (
    os.environ.get("GROCERY_TESTING") != "1"
    or os.environ.get("DATABASE_URL") != TEST_DATABASE + "grocery_test"
    or os.environ.get("ADMIN_DATABASE_URL") != TEST_DATABASE + "postgres"
):
    raise RuntimeError("Tests must run inside the test environment.")

from common import auth, db, events


SERVICE_PATH = Path("/app/services")

SERVICE_DATABASES = {
    "user-service": "test_users",
    "list-service": "test_lists",
    "item-service": "test_items",
    "notification-service": "test_notifications",
    "recipe-service": "test_recipes",
}

SERVICE_TABLES = {
    "user-service": "users, outbox",
    "list-service": "grocery_lists, list_members, outbox",
    "item-service": "list_items, list_access, imported_recipes",
    "notification-service": "notifications, processed_events",
    "recipe-service": "recipes, outbox",
}


@pytest.fixture
def service(monkeypatch):
    # Disable background threads for deterministic API tests.
    monkeypatch.setattr(events, "start_outbox_publisher", lambda: None)
    monkeypatch.setattr(events, "start_consumer", lambda *args: None)

    def load(name):
        database = TEST_DATABASE + SERVICE_DATABASES[name]
        monkeypatch.setattr(db, "DATABASE_URL", database)

        path = SERVICE_PATH / name / "app.py"
        module_name = name.replace("-", "_")
        # Lets app.py import the other files in its folder
        monkeypatch.syspath_prepend(str(path.parent))

        spec = importlib.util.spec_from_file_location(module_name, path)
        module = importlib.util.module_from_spec(spec)

        monkeypatch.setitem(sys.modules, module_name, module)
        spec.loader.exec_module(module)

        module.app.config["TESTING"] = True

        # Start each test with an empty database.
        with db.get_conn() as conn:
            conn.execute(
                f"TRUNCATE {SERVICE_TABLES[name]} "
                "RESTART IDENTITY CASCADE"
            )

        return module

    return load


@pytest.fixture(scope="session")
def signing_key():
    return rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )


@pytest.fixture
def auth_headers(monkeypatch, signing_key):
    # Use real signed JWTs without contacting Keycloak.
    monkeypatch.setattr(
        auth.jwks_client,
        "get_signing_key_from_jwt",
        lambda token: SimpleNamespace(key=signing_key.public_key()),
    )

    def create(user_id=None, username="testuser"):
        token = jwt.encode(
            {
                "sub": str(user_id or uuid.uuid4()),
                "preferred_username": username,
                "iss": auth.KEYCLOAK_ISSUER,
                "azp": auth.KEYCLOAK_CLIENT_ID,
                "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
            },
            signing_key,
            algorithm="RS256",
        )

        return {"Authorization": f"Bearer {token}"}

    return create