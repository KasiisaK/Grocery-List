"""Keycloak token check, shared by all services (same logic as in v1)."""
import os
import uuid
from functools import wraps

import jwt
from flask import g, jsonify, request
from jwt import PyJWKClient

# ISSUER: who the token says issued it (the public address).
# JWKS_URL: where to download Keycloak's PUBLIC keys (inside the cluster/network).
KEYCLOAK_ISSUER = os.environ.get("KEYCLOAK_ISSUER", "http://localhost:8081/realms/grocery")
KEYCLOAK_JWKS_URL = os.environ.get(
    "KEYCLOAK_JWKS_URL", f"{KEYCLOAK_ISSUER}/protocol/openid-connect/certs"
)
KEYCLOAK_CLIENT_ID = os.environ.get("KEYCLOAK_CLIENT_ID", "grocery-frontend")

jwks_client = PyJWKClient(KEYCLOAK_JWKS_URL)  # downloads and caches keys lazily


def require_auth(view):
    """Only let the request through if it carries a valid Keycloak token.
    The verified claims are then available as g.claims."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            return jsonify({"error": "Missing bearer token"}), 401
        token = header[len("Bearer "):]
        try:
            signing_key = jwks_client.get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                issuer=KEYCLOAK_ISSUER,
                options={"require": ["exp", "sub"], "verify_aud": False},
            )
        except jwt.PyJWTError:
            return jsonify({"error": "Invalid or expired token"}), 401
        if claims.get("azp") != KEYCLOAK_CLIENT_ID:
            return jsonify({"error": "Token was issued for another client"}), 401
        g.claims = claims
        return view(*args, **kwargs)
    return wrapper


def current_user_id():
    """The caller's Keycloak id (always taken from the verified token)."""
    return uuid.UUID(g.claims["sub"])


def current_username():
    return g.claims.get("preferred_username", "unknown")
