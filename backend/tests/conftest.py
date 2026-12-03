import os
import time
import uuid
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa


# Ensure that tests only use the dedicated test database.
if (
    os.environ.get("GROCERY_TESTING") != "1"
    or os.environ.get("DATABASE_URL")
    != "postgresql://grocery_test:test_only@test-db:5432/grocery_test"
):
    raise RuntimeError("An isolated test database is required.")

from apiv1 import app as service


@pytest.fixture
def client():
    service.app.config["TESTING"] = True

    # Reset test data before each test.
    with service.get_conn() as conn:
        conn.execute(
            "TRUNCATE users RESTART IDENTITY CASCADE"
        )

    return service.app.test_client()


@pytest.fixture(scope="session")
def signing_key():
    # Generate a temporary RSA key for JWT testing.
    return rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048
    )


@pytest.fixture
def make_user(monkeypatch, signing_key):

    # Replace the external Keycloak public-key lookup.
    monkeypatch.setattr(
        service.jwks_client,
        "get_signing_key_from_jwt",
        lambda token: SimpleNamespace(
            key=signing_key.public_key()
        )
    )

    def create_user(username, expires_in=3600):
        user_id = str(uuid.uuid4())

        claims = {
            "sub": user_id,
            "preferred_username": username,
            "iss": service.KEYCLOAK_ISSUER,
            "azp": service.KEYCLOAK_CLIENT_ID,
            "exp": int(time.time()) + expires_in
        }

        token = jwt.encode(
            claims,
            signing_key,
            algorithm="RS256"
        )

        return {
            "id": user_id,
            "headers": {
                "Authorization": f"Bearer {token}"
            }
        }

    return create_user