"""recipe-service: imports recipes from other websites to a list.
Publishes: recipe.imported, recipe.scaled, recipe.deleted  (item-service adds, changes and deletes the items)
Consumes:  list.deleted  (deletes the list's recipes)"""
import json
import os

import requests
from flask import jsonify, request
from psycopg.errors import UniqueViolation

from common.auth import current_user_id, require_auth
from common.db import get_conn, init_db
from common.events import emit, start_consumer, start_outbox_publisher
from common.validation import bad_request, json_body, valid_link, valid_list_id
from common.web import create_app
from page_fetcher import FetchError, fetch_page
from recipe_parser import MAX_SERVINGS, parse_recipe

app = create_app(__name__, "/api/v2/recipes")

LIST_SERVICE_URL = os.environ.get("LIST_SERVICE_URL", "http://list-service:8000")

CAN_READ = {"owner", "editor", "viewer"}
CAN_EDIT = {"owner", "editor"}

RECIPE_COLUMNS = "id, list_id, url, title, original_servings, servings, instructions, created_at"


def check_access(list_id, allowed):
    """Ask list-service for the caller's role. Returns None if allowed, else an error response.
    A direct call and not a local copy as in item-service: recipes are used much less often, and
    it also works for lists that were created before this service existed."""
    try:
        response = requests.get(
            f"{LIST_SERVICE_URL}/api/v2/lists/{list_id}",
            headers={"Authorization": request.headers.get("Authorization", "")},
            timeout=5,
        )
    except requests.RequestException:
        return jsonify({"error": "list-service is not reachable, try again"}), 503
    if response.status_code == 404:
        return jsonify({"error": "List not found"}), 404
    if response.status_code != 200:
        return jsonify({"error": "Could not look up the list"}), 502
    if response.json()["role"] not in allowed:
        return jsonify({"error": "You do not have permission to do this"}), 403
    return None


def find_recipe(recipe_id):
    """Returns (recipe, None) if the caller may change it, else (None, error_response)."""
    with get_conn() as conn:
        recipe = conn.execute(
            f"SELECT {RECIPE_COLUMNS} FROM recipes WHERE id = %s", (recipe_id,)
        ).fetchone()
    not_found = (jsonify({"error": "Recipe not found"}), 404)
    if recipe is None:
        return None, not_found
    denied = check_access(recipe["list_id"], CAN_EDIT)
    if denied:
        # Do not reveal that the recipe exists to someone without access to the list
        return None, not_found if denied[1] == 404 else denied
    return recipe, None


@app.get("/api/v2/recipes")
@require_auth
def get_recipes():
    """GET /api/v2/recipes?list_id=5"""
    list_id, error = valid_list_id(request.args.get("list_id", type=int))
    if error:
        return bad_request(error)
    denied = check_access(list_id, CAN_READ)
    if denied:
        return denied
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT {RECIPE_COLUMNS} FROM recipes WHERE list_id = %s ORDER BY id", (list_id,)
        ).fetchall()
    return jsonify(rows)


@app.post("/api/v2/recipes")
@require_auth
def import_recipe():
    data = json_body()
    if data is None:
        return bad_request("Body must be a JSON object")
    list_id, error = valid_list_id(data.get("list_id"))
    if error:
        return bad_request(error)
    if data.get("url") is None:
        return bad_request("url is required")
    url, error = valid_link(data["url"], "url")
    if error:
        return bad_request(error)
    denied = check_access(list_id, CAN_EDIT)
    if denied:
        return denied

    try:
        recipe = parse_recipe(fetch_page(url))
    except FetchError as problem:
        return jsonify({"error": str(problem)}), 422
    if recipe is None:
        return jsonify({"error": "No recipe found on that page. Only websites that describe their "
                                 "recipes in the schema.org format can be imported"}), 422

    # The download can take several seconds. The list may have been deleted meanwhile.
    denied = check_access(list_id, CAN_EDIT)
    if denied:
        return denied
    try:
        with get_conn() as conn:
            row = conn.execute(
                f"""
                INSERT INTO recipes (list_id, url, title, original_servings, servings, instructions)
                VALUES (%s, %s, %s, %s, %s, %s::jsonb)
                RETURNING {RECIPE_COLUMNS}
                """,
                (list_id, url, recipe["title"], recipe["servings"], recipe["servings"],
                 json.dumps(recipe["instructions"])),
            ).fetchone()
            emit(conn, "recipe.imported", {
                "recipe_id": row["id"], "list_id": list_id, "added_by": str(current_user_id()),
                "items": recipe["ingredients"],
            })
    except UniqueViolation:
        return jsonify({"error": "That recipe is already on this list"}), 409
    return jsonify(row), 201


@app.patch("/api/v2/recipes/<int:recipe_id>")
@require_auth
def change_servings(recipe_id):
    """Change how many people the recipe is for. item-service then recalculates the items."""
    data = json_body()
    if data is None:
        return bad_request("Body must be a JSON object")
    servings = data.get("servings")
    if not isinstance(servings, int) or isinstance(servings, bool) or not 1 <= servings <= MAX_SERVINGS:
        return bad_request(f"servings must be a whole number from 1 to {MAX_SERVINGS}")
    recipe, denied = find_recipe(recipe_id)
    if denied:
        return denied
    if recipe["original_servings"] is None:
        return jsonify({"error": "The recipe does not say how many people it is for"}), 409
    with get_conn() as conn:
        row = conn.execute(
            f"UPDATE recipes SET servings = %s WHERE id = %s RETURNING {RECIPE_COLUMNS}",
            (servings, recipe_id),
        ).fetchone()
        if row is None:                          # deleted a moment ago
            return jsonify({"error": "Recipe not found"}), 404
        emit(conn, "recipe.scaled", {
            "recipe_id": recipe_id, "list_id": row["list_id"],
            "original_servings": row["original_servings"], "servings": servings,
        })
    return jsonify(row)


@app.delete("/api/v2/recipes/<int:recipe_id>")
@require_auth
def delete_recipe(recipe_id):
    recipe, denied = find_recipe(recipe_id)
    if denied:
        return denied
    with get_conn() as conn:
        deleted = conn.execute("DELETE FROM recipes WHERE id = %s", (recipe_id,)).rowcount
        if deleted:
            emit(conn, "recipe.deleted", {"recipe_id": recipe_id, "list_id": recipe["list_id"]})
    return "", 204


def on_event(conn, event):
    """Idempotent: running it twice for the same event finds nothing left to delete.
    When an account is deleted, list-service sends list.deleted for each of that user's lists."""
    if event["routing_key"] == "list.deleted":
        conn.execute("DELETE FROM recipes WHERE list_id = %s", (event["payload"]["list_id"],))


init_db(os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql"))
start_outbox_publisher()
start_consumer("recipe-service.q", on_event)
