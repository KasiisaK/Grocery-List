"""user-service: user profiles, search, and account deletion.
Publishes:  user.deleted   (other services clean up their own data)"""
import os

import requests
from flask import jsonify, request

from common import keycloak_admin
from common.auth import current_user_id, current_username, require_auth
from common.db import get_conn, init_db
from common.events import emit, start_outbox_publisher
from common.web import create_app

app = create_app(__name__, "/api/v2/users")

init_db(os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql"))
start_outbox_publisher()

MIN_SEARCH_LENGTH = 2
MAX_SEARCH_LENGTH = 50


def escape_like(text):
    """Make %, _ and \\ match literally inside a LIKE pattern."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@app.get("/api/v2/users/me")
@require_auth
def get_me():
    """The caller's profile. Created on the first visit, refreshed on later ones."""
    with get_conn() as conn:
        row = conn.execute(
            """
            INSERT INTO users (id, username) VALUES (%s, %s)
            ON CONFLICT (id) DO UPDATE SET username = EXCLUDED.username
            RETURNING id, username, created_at
            """,
            (current_user_id(), current_username()),
        ).fetchone()
    return jsonify(row)


@app.delete("/api/v2/users/me")
@require_auth
def delete_me():
    """Delete my profile and my Keycloak account, and tell the other services to delete
    my data (GDPR erasure)."""
    if not keycloak_admin.is_configured():
        return jsonify({"error": "Account deletion is not set up on this server"}), 503
    try:
        with get_conn() as conn:
            conn.execute("DELETE FROM users WHERE id = %s", (current_user_id(),))
            # Same transaction as the delete: either both happen or neither does
            emit(conn, "user.deleted", {"user_id": str(current_user_id())})
            # Last, before the commit: if Keycloak fails, the changes above are rolled back
            keycloak_admin.delete_account(current_user_id())
    except requests.RequestException as error:
        print(f"[keycloak] could not delete an account: {error!r}", flush=True)
        return jsonify({"error": "Could not delete your account, please try again"}), 502
    return "", 204


@app.get("/api/v2/users")
@require_auth
def search_users():
    """Search by the start of a username: GET /api/v2/users?search=bo (max 20 results)."""
    term = request.args.get("search", "").strip()
    if len(term) > MAX_SEARCH_LENGTH:
        return jsonify({"error": "Search text is too long"}), 400
    if len(term) < MIN_SEARCH_LENGTH:
        return jsonify([])
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, username FROM users
            WHERE username ILIKE %s AND id <> %s
            ORDER BY username LIMIT 20
            """,
            (escape_like(term) + "%", current_user_id()),
        ).fetchall()
    return jsonify(rows)


@app.get("/api/v2/users/<uuid:user_id>")
@require_auth
def get_user(user_id):
    """One user by id. list-service calls this (synchronously) when someone is invited."""
    with get_conn() as conn:
        row = conn.execute("SELECT id, username FROM users WHERE id = %s", (user_id,)).fetchone()
    if row is None:
        return jsonify({"error": "User not found"}), 404
    return jsonify(row)
