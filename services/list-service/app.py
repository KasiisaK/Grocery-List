"""list-service: grocery lists and their members. This service decides who may see a list.
Publishes: list.created, list.deleted, member.added, member.updated, member.removed
Consumes:  user.deleted  (deletes that user's lists and memberships)"""
import os
import uuid

import requests
from flask import jsonify, request
from psycopg.errors import UniqueViolation

from common.auth import current_user_id, current_username, require_auth
from common.db import get_conn, init_db
from common.events import emit, start_consumer, start_outbox_publisher
from common.validation import (bad_request, json_body, parse_fields, valid_link, valid_text)
from common.web import create_app

app = create_app(__name__, "/api/v2/lists")

USER_SERVICE_URL = os.environ.get("USER_SERVICE_URL", "http://user-service:8000")

OWNER, EDITOR, VIEWER = "owner", "editor", "viewer"
CAN_READ = {OWNER, EDITOR, VIEWER}
OWNER_ONLY = {OWNER}

LIST_FIELDS = {
    "title": lambda v: valid_text(v, "title", 100),
    "recipe_link": valid_link,
}


# ---------------------------------------------------------------------------
# Permissions
# ---------------------------------------------------------------------------
def get_role(conn, list_id):
    """'owner', 'editor', 'viewer', or None (no such list OR no access)."""
    row = conn.execute(
        """
        SELECT CASE WHEN l.owner_id = %(me)s THEN 'owner' ELSE m.role END AS role
        FROM grocery_lists l
        LEFT JOIN list_members m ON m.list_id = l.id AND m.user_id = %(me)s
        WHERE l.id = %(list_id)s
        """,
        {"me": current_user_id(), "list_id": list_id},
    ).fetchone()
    return row["role"] if row else None


def check_access(conn, list_id, allowed):
    """Returns (role, None) if allowed, else (role, error_response). Strangers get 404."""
    role = get_role(conn, list_id)
    if role is None:
        return None, (jsonify({"error": "List not found"}), 404)
    if role not in allowed:
        return role, (jsonify({"error": "You do not have permission to do this"}), 403)
    return role, None


def fetch_members(conn, list_id):
    """Everyone on a list: the owner first, then invited people."""
    return conn.execute(
        """
        SELECT * FROM (
            SELECT l.owner_id AS user_id, l.owner_username AS username,
                   'owner' AS role, l.created_at AS joined_at
            FROM grocery_lists l WHERE l.id = %(list_id)s
            UNION ALL
            SELECT m.user_id, m.username, m.role, m.joined_at
            FROM list_members m WHERE m.list_id = %(list_id)s
        ) AS people
        ORDER BY (role = 'owner') DESC, username
        """,
        {"list_id": list_id},
    ).fetchall()


# ---------------------------------------------------------------------------
# Lists
# ---------------------------------------------------------------------------
@app.get("/api/v2/lists")
@require_auth
def get_lists():
    """Lists I own or have been invited to (item counts come from item-service)."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT l.id, l.title, l.recipe_link, l.created_at, l.owner_username,
                   CASE WHEN l.owner_id = %(me)s THEN 'owner' ELSE m.role END AS role
            FROM grocery_lists l
            LEFT JOIN list_members m ON m.list_id = l.id AND m.user_id = %(me)s
            WHERE l.owner_id = %(me)s OR m.user_id IS NOT NULL
            ORDER BY l.created_at DESC
            """,
            {"me": current_user_id()},
        ).fetchall()
    return jsonify(rows)


@app.post("/api/v2/lists")
@require_auth
def create_list():
    data = json_body()
    if data is None:
        return bad_request("Body must be a JSON object")
    clean, error = parse_fields(data, LIST_FIELDS, required=("title",))
    if error:
        return bad_request(error)
    with get_conn() as conn:
        row = conn.execute(
            """
            INSERT INTO grocery_lists (owner_id, owner_username, title, recipe_link)
            VALUES (%s, %s, %s, %s)
            RETURNING id, title, recipe_link, created_at, owner_username
            """,
            (current_user_id(), current_username(), clean["title"], clean.get("recipe_link")),
        ).fetchone()
        # item-service needs to know who may use this list
        emit(conn, "list.created", {
            "list_id": row["id"], "owner_id": str(current_user_id()), "title": row["title"],
        })
    row["role"] = OWNER
    return jsonify(row), 201


@app.get("/api/v2/lists/<int:list_id>")
@require_auth
def get_list(list_id):
    """One list with its members (the items are fetched from item-service)."""
    with get_conn() as conn:
        role, denied = check_access(conn, list_id, CAN_READ)
        if denied:
            return denied
        row = conn.execute(
            """SELECT id, title, recipe_link, created_at, owner_id, owner_username
               FROM grocery_lists WHERE id = %s""",
            (list_id,),
        ).fetchone()
        row["role"] = role
        row["members"] = fetch_members(conn, list_id)
    return jsonify(row)


@app.patch("/api/v2/lists/<int:list_id>")
@require_auth
def update_list(list_id):
    data = json_body()
    if data is None:
        return bad_request("Body must be a JSON object")
    clean, error = parse_fields(data, LIST_FIELDS)
    if error:
        return bad_request(error)
    if not clean:
        return bad_request("Nothing to update")
    # Column names come from LIST_FIELDS (our code); values are placeholders
    assignments = ", ".join(f"{column} = %s" for column in clean)
    with get_conn() as conn:
        _, denied = check_access(conn, list_id, OWNER_ONLY)
        if denied:
            return denied
        row = conn.execute(
            f"UPDATE grocery_lists SET {assignments} WHERE id = %s "
            "RETURNING id, title, recipe_link, created_at, owner_username",
            [*clean.values(), list_id],
        ).fetchone()
    return jsonify(row)


@app.delete("/api/v2/lists/<int:list_id>")
@require_auth
def delete_list(list_id):
    with get_conn() as conn:
        _, denied = check_access(conn, list_id, OWNER_ONLY)
        if denied:
            return denied
        conn.execute("DELETE FROM grocery_lists WHERE id = %s", (list_id,))  # members cascade
        emit(conn, "list.deleted", {"list_id": list_id})  # item-service deletes the items
    return "", 204


# ---------------------------------------------------------------------------
# Members
# ---------------------------------------------------------------------------
@app.get("/api/v2/lists/<int:list_id>/members")
@require_auth
def get_members(list_id):
    with get_conn() as conn:
        _, denied = check_access(conn, list_id, CAN_READ)
        if denied:
            return denied
        rows = fetch_members(conn, list_id)
    return jsonify(rows)


@app.post("/api/v2/lists/<int:list_id>/members")
@require_auth
def add_member(list_id):
    """Invite someone (owner only). Find user ids with GET /api/v2/users?search=..."""
    data = json_body()
    if data is None:
        return bad_request("Body must be a JSON object")
    try:
        target = uuid.UUID(str(data.get("user_id")))
    except ValueError:
        return bad_request("user_id must be a valid UUID")
    role_value = data.get("role", EDITOR)
    if role_value not in (EDITOR, VIEWER):
        return bad_request("role must be 'editor' or 'viewer'")
    if target == current_user_id():
        return bad_request("You already own this list")

    with get_conn() as conn:
        _, denied = check_access(conn, list_id, OWNER_ONLY)
        if denied:
            return denied
        title = conn.execute(
            "SELECT title FROM grocery_lists WHERE id = %s", (list_id,)
        ).fetchone()["title"]

    # A SYNCHRONOUS call: the caller needs an immediate yes/no ("does this user exist?")
    try:
        response = requests.get(
            f"{USER_SERVICE_URL}/api/v2/users/{target}",
            headers={"Authorization": request.headers.get("Authorization", "")},
            timeout=5,
        )
    except requests.RequestException:
        return jsonify({"error": "user-service is not reachable, try again"}), 503
    if response.status_code == 404:
        return jsonify({"error": "User not found (they must have opened the app once)"}), 404
    if response.status_code != 200:
        return jsonify({"error": "Could not look up the user"}), 502
    username = response.json()["username"]

    try:
        with get_conn() as conn:
            row = conn.execute(
                """
                INSERT INTO list_members (list_id, user_id, username, role)
                VALUES (%s, %s, %s, %s)
                RETURNING user_id, username, role, joined_at
                """,
                (list_id, target, username, role_value),
            ).fetchone()
            emit(conn, "member.added", {
                "list_id": list_id, "list_title": title, "user_id": str(target),
                "role": role_value, "invited_by": current_username(),
            })
    except UniqueViolation:
        return jsonify({"error": "That user is already a member"}), 409
    return jsonify(row), 201


@app.patch("/api/v2/lists/<int:list_id>/members/<uuid:user_id>")
@require_auth
def update_member(list_id, user_id):
    data = json_body()
    if data is None:
        return bad_request("Body must be a JSON object")
    role_value = data.get("role")
    if role_value not in (EDITOR, VIEWER):
        return bad_request("role must be 'editor' or 'viewer'")
    with get_conn() as conn:
        _, denied = check_access(conn, list_id, OWNER_ONLY)
        if denied:
            return denied
        cur = conn.execute(
            "UPDATE list_members SET role = %s WHERE list_id = %s AND user_id = %s",
            (role_value, list_id, user_id),
        )
        if cur.rowcount == 0:
            return jsonify({"error": "That user is not a member"}), 404
        emit(conn, "member.updated", {
            "list_id": list_id, "user_id": str(user_id), "role": role_value,
        })
    return jsonify({"user_id": user_id, "role": role_value})


@app.delete("/api/v2/lists/<int:list_id>/members/<uuid:user_id>")
@require_auth
def remove_member(list_id, user_id):
    """The owner removes anyone; any member may remove themselves (leave)."""
    with get_conn() as conn:
        role, denied = check_access(conn, list_id, CAN_READ)
        if denied:
            return denied
        if role != OWNER and user_id != current_user_id():
            return jsonify({"error": "Only the owner can remove other people"}), 403
        cur = conn.execute(
            "DELETE FROM list_members WHERE list_id = %s AND user_id = %s", (list_id, user_id)
        )
        if cur.rowcount == 0:
            return jsonify({"error": "That user is not a member"}), 404
        emit(conn, "member.removed", {"list_id": list_id, "user_id": str(user_id)})
    return "", 204


# ---------------------------------------------------------------------------
# Events this service reacts to
# ---------------------------------------------------------------------------
def on_event(conn, event):
    """Idempotent: running it twice for the same event finds nothing left to delete."""
    if event["routing_key"] != "user.deleted":
        return
    user_id = uuid.UUID(event["payload"]["user_id"])

    owned = conn.execute(
        "DELETE FROM grocery_lists WHERE owner_id = %s RETURNING id", (user_id,)
    ).fetchall()                                    # their members rows cascade
    for row in owned:
        emit(conn, "list.deleted", {"list_id": row["id"]})

    left = conn.execute(
        "DELETE FROM list_members WHERE user_id = %s RETURNING list_id", (user_id,)
    ).fetchall()                                    # memberships in other people's lists
    for row in left:
        emit(conn, "member.removed", {"list_id": row["list_id"], "user_id": str(user_id)})


init_db(os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql"))
start_outbox_publisher()
start_consumer("list-service.q", on_event)
