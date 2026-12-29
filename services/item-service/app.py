"""item-service: the items on a list.
Consumes: list.created, list.deleted, member.added, member.updated, member.removed, user.deleted,
          recipe.imported, recipe.scaled, recipe.deleted
(it keeps a local copy of who may access which list, see schema.sql)"""
import os
import uuid

from flask import jsonify, request

from common.auth import current_user_id, require_auth
from common.db import get_conn, init_db
from common.events import start_consumer
from common.validation import (bad_request, json_body, parse_fields, valid_bool,
                               valid_list_id, valid_quantity, valid_text, valid_unit)
from common.web import create_app

app = create_app(__name__, "/api/v2/items")

OWNER, EDITOR, VIEWER = "owner", "editor", "viewer"
CAN_EDIT = {OWNER, EDITOR}

ITEM_COLUMNS = ("id, list_id, name, quantity::float8 AS quantity, unit, "
                "is_checked, added_by, recipe_id, created_at")

ITEM_FIELDS = {
    "name": lambda v: valid_text(v, "name", 100),
    "quantity": valid_quantity,
    "unit": valid_unit,
    "is_checked": valid_bool,
}


def get_role(conn, list_id):
    """The caller's role on a list according to the LOCAL copy, or None."""
    row = conn.execute(
        "SELECT role FROM list_access WHERE list_id = %s AND user_id = %s",
        (list_id, current_user_id()),
    ).fetchone()
    return row["role"] if row else None


def role_for_item(conn, item_id):
    """The caller's role on the list an item belongs to (None if no item / no access)."""
    item = conn.execute("SELECT list_id FROM list_items WHERE id = %s", (item_id,)).fetchone()
    return (get_role(conn, item["list_id"]) if item else None), item


@app.get("/api/v2/items")
@require_auth
def get_items():
    """GET /api/v2/items?list_id=5. Without access you get an empty list: right after a list
    is created, its access row may need a moment to arrive (eventual consistency)."""
    list_id = request.args.get("list_id", type=int)
    if list_id is None:
        return bad_request("list_id is required")
    with get_conn() as conn:
        if get_role(conn, list_id) is None:
            return jsonify([])
        rows = conn.execute(
            f"SELECT {ITEM_COLUMNS} FROM list_items WHERE list_id = %s ORDER BY is_checked, id",
            (list_id,),
        ).fetchall()
    return jsonify(rows)


@app.get("/api/v2/items/counts")
@require_auth
def get_counts():
    """GET /api/v2/items/counts?list_ids=1,2,3 -> {"1": {"item_count": 7, "checked_count": 2}}"""
    try:
        ids = [int(x) for x in request.args.get("list_ids", "").split(",") if x.strip()]
    except ValueError:
        return bad_request("list_ids must be comma-separated integers")
    if not ids or len(ids) > 100:
        return jsonify({})
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT i.list_id, count(*) AS item_count,
                   count(*) FILTER (WHERE i.is_checked) AS checked_count
            FROM list_items i
            JOIN list_access a ON a.list_id = i.list_id AND a.user_id = %s
            WHERE i.list_id = ANY(%s)
            GROUP BY i.list_id
            """,
            (current_user_id(), ids),
        ).fetchall()
    return jsonify({str(r["list_id"]): {"item_count": r["item_count"],
                                         "checked_count": r["checked_count"]} for r in rows})


@app.post("/api/v2/items")
@require_auth
def add_item():
    data = json_body()
    if data is None:
        return bad_request("Body must be a JSON object")
    list_id, error = valid_list_id(data.get("list_id"))
    if error:
        return bad_request(error)
    clean, error = parse_fields(data, ITEM_FIELDS, required=("name",))
    if error:
        return bad_request(error)
    with get_conn() as conn:
        role = get_role(conn, list_id)
        if role is None:
            return jsonify({"error": "List not found (or its access is still syncing, retry in a moment)"}), 404
        if role not in CAN_EDIT:
            return jsonify({"error": "You do not have permission to do this"}), 403
        row = conn.execute(
            f"""
            INSERT INTO list_items (list_id, added_by, name, quantity, unit, is_checked)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING {ITEM_COLUMNS}
            """,
            (list_id, current_user_id(), clean["name"], clean.get("quantity"),
             clean.get("unit"), clean.get("is_checked", False)),
        ).fetchone()
    return jsonify(row), 201


@app.patch("/api/v2/items/<int:item_id>")
@require_auth
def update_item(item_id):
    data = json_body()
    if data is None:
        return bad_request("Body must be a JSON object")
    clean, error = parse_fields(data, ITEM_FIELDS)
    if error:
        return bad_request(error)
    if not clean:
        return bad_request("Nothing to update")
    assignments = ", ".join(f"{column} = %s" for column in clean)  # names come from ITEM_FIELDS
    if "quantity" in clean or "unit" in clean:
        # An amount changed by hand is kept from now on, whatever happens to the recipe
        assignments += ", recipe_id = NULL, recipe_quantity = NULL"
    with get_conn() as conn:
        role, _ = role_for_item(conn, item_id)
        if role is None:
            return jsonify({"error": "Item not found"}), 404
        if role not in CAN_EDIT:
            return jsonify({"error": "You do not have permission to do this"}), 403
        row = conn.execute(
            f"UPDATE list_items SET {assignments} WHERE id = %s RETURNING {ITEM_COLUMNS}",
            [*clean.values(), item_id],
        ).fetchone()
    return jsonify(row)


@app.delete("/api/v2/items/<int:item_id>")
@require_auth
def delete_item(item_id):
    with get_conn() as conn:
        role, _ = role_for_item(conn, item_id)
        if role is None:
            return jsonify({"error": "Item not found"}), 404
        if role not in CAN_EDIT:
            return jsonify({"error": "You do not have permission to do this"}), 403
        conn.execute("DELETE FROM list_items WHERE id = %s", (item_id,))
    return "", 204


# ---------------------------------------------------------------------------
# Events this service reacts to. All handlers are idempotent (safe to run twice).
# ---------------------------------------------------------------------------
def upsert_access(conn, list_id, user_id, role):
    conn.execute(
        """
        INSERT INTO list_access (list_id, user_id, role) VALUES (%s, %s, %s)
        ON CONFLICT (list_id, user_id) DO UPDATE SET role = EXCLUDED.role
        """,
        (list_id, user_id, role),
    )


def add_recipe_items(conn, p):
    known = conn.execute("SELECT 1 FROM list_access WHERE list_id = %s LIMIT 1", (p["list_id"],)).fetchone()
    if known is None:
        # list.created has not arrived yet, or the list is gone. Failing gives the event a few retries.
        raise LookupError(f"list {p['list_id']} is unknown")
    first_time = conn.execute(
        "INSERT INTO imported_recipes (recipe_id, list_id) VALUES (%s, %s) "
        "ON CONFLICT DO NOTHING RETURNING recipe_id",
        (p["recipe_id"], p["list_id"]),
    ).fetchone()
    if first_time is None:
        return
    for item in p["items"]:
        conn.execute(
            """
            INSERT INTO list_items (list_id, added_by, name, quantity, unit, recipe_id, recipe_quantity)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (p["list_id"], uuid.UUID(p["added_by"]), item["name"], item["quantity"], item["unit"],
             p["recipe_id"], item["quantity"]),
        )


def change_recipe_items(conn, key, p):
    known = conn.execute(
        "SELECT 1 FROM imported_recipes WHERE recipe_id = %s", (p["recipe_id"],)
    ).fetchone()
    if known is None:
        # recipe.imported is being retried. Fail too, so that this event is handled after it.
        raise LookupError(f"recipe {p['recipe_id']} is unknown")
    if key == "recipe.scaled":
        # Always calculated from the amount in the recipe, so rounding errors do not add up
        conn.execute(
            """
            UPDATE list_items
            SET quantity = LEAST(GREATEST(round(recipe_quantity * %s / %s, 2), 0.01), 99999999.99)
            WHERE recipe_id = %s AND recipe_quantity IS NOT NULL
            """,
            (p["servings"], p["original_servings"], p["recipe_id"]),
        )
    elif key == "recipe.deleted":
        # The row in imported_recipes stays, so a repeated recipe.imported cannot bring the items back
        conn.execute("DELETE FROM list_items WHERE recipe_id = %s", (p["recipe_id"],))


def on_event(conn, event):
    key, p = event["routing_key"], event["payload"]
    if key == "list.created":
        upsert_access(conn, p["list_id"], uuid.UUID(p["owner_id"]), OWNER)
    elif key == "list.deleted":
        conn.execute("DELETE FROM list_items WHERE list_id = %s", (p["list_id"],))
        conn.execute("DELETE FROM list_access WHERE list_id = %s", (p["list_id"],))
        conn.execute("DELETE FROM imported_recipes WHERE list_id = %s", (p["list_id"],))
    elif key in ("member.added", "member.updated"):
        upsert_access(conn, p["list_id"], uuid.UUID(p["user_id"]), p["role"])
    elif key == "member.removed":
        conn.execute("DELETE FROM list_access WHERE list_id = %s AND user_id = %s",
                     (p["list_id"], uuid.UUID(p["user_id"])))
    elif key == "user.deleted":
        uid = uuid.UUID(p["user_id"])
        # Keep other people's items, but remove the link to the deleted person
        conn.execute("UPDATE list_items SET added_by = NULL WHERE added_by = %s", (uid,))
        conn.execute("DELETE FROM list_access WHERE user_id = %s", (uid,))
    elif key == "recipe.imported":
        add_recipe_items(conn, p)
    elif key in ("recipe.scaled", "recipe.deleted"):
        change_recipe_items(conn, key, p)


init_db(os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql"))
start_consumer("item-service.q", on_event)
