"""Recipe import: reading recipes, blocking internal addresses, the API, and the items."""
import json
import socket
import threading
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest

from common import db

URL = "https://example.com/pancakes"


def recipe_page(**changes):
    recipe = {
        "@type": "Recipe",
        "name": "Pancakes",
        "recipeYield": "4 portioner",
        "recipeIngredient": ["2 dl mjölk", "3 ägg", "1–2 klyftor vitlök", "salt"],
        "recipeInstructions": ["Whisk.", "Fry."],
        **changes,
    }
    return f'<html><script type="application/ld+json">{json.dumps(recipe)}</script></html>'


# Reading ingredients

@pytest.mark.parametrize(
    "line, quantity, unit, name",
    [
        ("2 dl mjölk", 2, "dl", "mjölk"),
        ("1,5 dl grädde", 1.5, "dl", "grädde"),
        ("400g krossade tomater", 400, "g", "krossade tomater"),
        ("½ tsk salt", 0.5, "tsk", "salt"),
        ("1½ dl socker", 1.5, "dl", "socker"),
        ("1 1/2 cups flour", 1.5, "cups", "flour"),
        ("2 tablespoons olive oil", 2, "tbsp", "olive oil"),
        ("3 cloves of garlic, crushed", 3, "cloves", "garlic, crushed"),
        ("2 cups (480 ml) milk", 2, "cups", "milk"),
        ("3 stora ägg", 3, None, "stora ägg"),
        ("2 oranges", 2, None, "oranges"),
        ("ca 500 g falukorv eller kycklingkorv", 500, "g", "falukorv eller kycklingkorv"),
        ("4 port ris", 4, "port", "ris"),
        ("2   tablespoons    sugar", 2, "tbsp", "sugar"),
    ],
)
def test_clear_ingredient(service, line, quantity, unit, name):
    service("recipe-service")
    from recipe_parser import parse_ingredient

    assert parse_ingredient(line) == {"name": name, "quantity": quantity, "unit": unit}


@pytest.mark.parametrize(
    "line",
    [
        "salt och peppar",
        "1–2 klyftor vitlök",
        "1-2 cloves of garlic, crushed",
        "2 to 3 cups water",
        "2 x 400 g cans tomatoes",
        "1 (14 oz) can beans",
        "1 dl + 2 msk socker",
        "1 cup or 250 ml milk",
        "250g/9oz flour",
        "1,000 g flour",
        "1/0 dl milk",
        "2 dl",
    ],
)
def test_unclear_ingredient_becomes_text(service, line):
    """A wrong amount is worse than no amount."""
    service("recipe-service")
    from recipe_parser import parse_ingredient

    assert parse_ingredient(line) == {"name": line, "quantity": None, "unit": None}


# Reading pages

def test_recipe_in_graph_with_sections(service):
    service("recipe-service")
    from recipe_parser import parse_recipe

    recipe = {
        "@type": ["Recipe", "NewsArticle"],
        "name": "Mac &amp; cheese",
        "recipeYield": ["6", "6 servings"],
        "recipeIngredient": ["250 g <b>pasta</b>"],
        "recipeInstructions": [
            {"@type": "HowToSection", "name": "Sauce", "itemListElement": [
                {"@type": "HowToStep", "text": "<p>Melt the butter.</p>"},
                {"@type": "HowToStep", "text": "Add milk."},
            ]},
            {"@type": "HowToStep", "name": "Bake."},
        ],
    }
    page = (
        '<script type="application/ld+json">{ broken</script>'
        '<script type="application/ld+json">'
        + json.dumps({"@graph": [{"@type": "WebSite"}, recipe]})
        + "</script>"
    )

    assert parse_recipe(page) == {
        "title": "Mac & cheese",
        "servings": 6,
        "ingredients": [{"name": "pasta", "quantity": 250, "unit": "g"}],
        "instructions": ["Melt the butter.", "Add milk.", "Bake."],
    }


@pytest.mark.parametrize(
    "recipe_yield, expected",
    [(4, 4), ("Serves 4-6", 4), ("16 pancakes", 16), ({"value": 8}, 8), ("a few", None), (None, None), (5000, None)],
)
def test_servings(service, recipe_yield, expected):
    service("recipe-service")
    from recipe_parser import parse_recipe

    assert parse_recipe(recipe_page(recipeYield=recipe_yield))["servings"] == expected


@pytest.mark.parametrize("page", ["", "<p>2 dl milk</p>", recipe_page(recipeIngredient=[])])
def test_page_without_recipe(service, page):
    service("recipe-service")
    from recipe_parser import parse_recipe

    assert parse_recipe(page) is None


# Downloading pages: internal addresses must be blocked (SSRF)

@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://2130706433/",                        # 127.0.0.1 written as one number
        "http://localhost/",
        "http://10.0.0.1/",
        "http://172.16.0.1/",
        "http://192.168.1.1/",
        "http://100.64.0.1/",
        "http://169.254.169.254/latest/meta-data/",  # the metadata address of cloud servers
        "http://0.0.0.0/",
        "http://[::1]/",
        "http://8.8.8.8:15672/",
        "http://user@8.8.8.8/",
        "file:///etc/passwd",
    ],
)
def test_internal_address_is_blocked(service, monkeypatch, url):
    service("recipe-service")
    import page_fetcher

    def connect(*args, **kwargs):
        raise AssertionError("must not connect")

    monkeypatch.setattr(page_fetcher.urllib3, "HTTPConnectionPool", connect)
    monkeypatch.setattr(page_fetcher.urllib3, "HTTPSConnectionPool", connect)

    with pytest.raises(page_fetcher.FetchError):
        page_fetcher.fetch_page(url)


def test_host_with_one_internal_address_is_blocked(service, monkeypatch):
    service("recipe-service")
    import page_fetcher

    answers = [(socket.AF_INET, None, None, "", (ip, 443)) for ip in ("8.8.8.8", "10.0.0.5")]
    monkeypatch.setattr(page_fetcher.socket, "getaddrinfo", lambda *args: answers)

    with pytest.raises(page_fetcher.FetchError, match="not allowed"):
        page_fetcher.fetch_page("https://rebinding.example/")


@pytest.fixture
def website(service, monkeypatch):
    """A small web server that page_fetcher sees as the public website "site.example"."""
    service("recipe-service")
    import page_fetcher

    pages = {}
    requested = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requested.append((self.headers["Host"], self.path))
            status, headers, body = pages[self.path]
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setitem(page_fetcher.PORTS, "http", server.server_port)

    real_check = page_fetcher._public_address
    monkeypatch.setattr(
        page_fetcher, "_public_address",
        lambda host, port: "127.0.0.1" if host == "site.example" else real_check(host, port),
    )
    yield SimpleNamespace(pages=pages, requested=requested, fetcher=page_fetcher)
    server.shutdown()
    server.server_close()


HTML = {"Content-Type": "text/html; charset=utf-8"}


def test_download_follows_redirects(website):
    website.pages["/old"] = (301, {"Location": "/new?a=1"}, b"")
    website.pages["/new?a=1"] = (200, HTML, "mjölk".encode())

    assert website.fetcher.fetch_page("http://site.example/old") == "mjölk"
    assert website.requested == [("site.example", "/old"), ("site.example", "/new?a=1")]


@pytest.mark.parametrize("target", ["http://169.254.169.254/", "http://localhost/", "file:///etc/passwd"])
def test_redirect_to_internal_address_is_blocked(website, target):
    website.pages["/"] = (302, {"Location": target}, b"")

    with pytest.raises(website.fetcher.FetchError):
        website.fetcher.fetch_page("http://site.example/")
    assert len(website.requested) == 1


@pytest.mark.parametrize(
    "answer, message",
    [
        ((403, HTML, b""), "status 403"),
        ((200, {"Content-Type": "application/pdf"}, b""), "web page"),
        ((200, HTML, b"x" * (3 * 1024 * 1024 + 1)), "too large"),
        ((302, {"Location": "/"}, b""), "too many times"),
    ],
)
def test_download_problems(website, answer, message):
    website.pages["/"] = answer

    with pytest.raises(website.fetcher.FetchError, match=message):
        website.fetcher.fetch_page("http://site.example/")


# The recipe API

@pytest.fixture
def recipes(service, auth_headers, monkeypatch):
    """recipe-service, where `state` decides the caller's role and what the website answers."""
    module = service("recipe-service")
    state = SimpleNamespace(role="owner", page=recipe_page(), module=module,
                            client=module.app.test_client(), headers=auth_headers())

    def list_service(url, **kwargs):
        if state.role is None:
            return SimpleNamespace(status_code=404)
        return SimpleNamespace(status_code=200, json=lambda: {"role": state.role})

    monkeypatch.setattr(module.requests, "get", list_service)
    monkeypatch.setattr(module, "fetch_page", lambda url: state.page)
    state.add = lambda: state.client.post(
        "/api/v2/recipes", json={"list_id": 1, "url": URL}, headers=state.headers)
    return state


def saved_events():
    with db.get_conn() as conn:
        rows = conn.execute("SELECT routing_key, payload FROM outbox ORDER BY id").fetchall()
    return [(row["routing_key"], row["payload"]) for row in rows]


def test_recipe_lifecycle(recipes):
    response = recipes.add()
    assert response.status_code == 201
    assert response.json["title"] == "Pancakes"
    assert response.json["servings"] == response.json["original_servings"] == 4
    assert response.json["instructions"] == ["Whisk.", "Fry."]
    recipe_id = response.json["id"]
    endpoint = f"/api/v2/recipes/{recipe_id}"

    response = recipes.client.patch(endpoint, json={"servings": 6}, headers=recipes.headers)
    assert response.status_code == 200
    assert (response.json["original_servings"], response.json["servings"]) == (4, 6)

    response = recipes.client.get("/api/v2/recipes?list_id=1", headers=recipes.headers)
    assert [recipe["id"] for recipe in response.json] == [recipe_id]

    assert recipes.client.delete(endpoint, headers=recipes.headers).status_code == 204
    response = recipes.client.get("/api/v2/recipes?list_id=1", headers=recipes.headers)
    assert response.json == []

    (_, imported), (_, scaled), _ = events = saved_events()
    assert [key for key, _ in events] == ["recipe.imported", "recipe.scaled", "recipe.deleted"]
    assert imported["items"][0] == {"name": "mjölk", "quantity": 2.0, "unit": "dl"}
    assert (scaled["original_servings"], scaled["servings"]) == (4, 6)


def test_same_recipe_twice(recipes):
    assert recipes.add().status_code == 201
    assert recipes.add().status_code == 409
    assert len(saved_events()) == 1


def test_page_without_recipe_is_not_imported(recipes):
    recipes.page = "<html></html>"

    assert recipes.add().status_code == 422
    assert saved_events() == []


@pytest.mark.parametrize("role, status", [("viewer", 403), (None, 404)])
def test_recipe_permissions(recipes, role, status):
    endpoint = f"/api/v2/recipes/{recipes.add().json['id']}"
    recipes.role = role

    assert recipes.add().status_code == status
    response = recipes.client.patch(endpoint, json={"servings": 6}, headers=recipes.headers)
    assert response.status_code == status
    assert recipes.client.delete(endpoint, headers=recipes.headers).status_code == status
    response = recipes.client.get("/api/v2/recipes?list_id=1", headers=recipes.headers)
    assert response.status_code == (200 if role else 404)
    assert len(saved_events()) == 1


@pytest.mark.parametrize("servings", [0, 101, 2.5, "4", True, None])
def test_invalid_servings(recipes, servings):
    endpoint = f"/api/v2/recipes/{recipes.add().json['id']}"

    response = recipes.client.patch(endpoint, json={"servings": servings}, headers=recipes.headers)

    assert response.status_code == 400


def test_recipe_without_servings_cannot_be_scaled(recipes):
    recipes.page = recipe_page(recipeYield=None)
    endpoint = f"/api/v2/recipes/{recipes.add().json['id']}"

    response = recipes.client.patch(endpoint, json={"servings": 6}, headers=recipes.headers)

    assert response.status_code == 409


def test_deleted_list_loses_its_recipes(recipes):
    recipes.add()

    with db.get_conn() as conn:
        recipes.module.on_event(conn, {"routing_key": "list.deleted", "payload": {"list_id": 1}})

    response = recipes.client.get("/api/v2/recipes?list_id=1", headers=recipes.headers)
    assert response.json == []


# The items that a recipe adds

@pytest.fixture
def items(service, auth_headers):
    """item-service, with a list that the user owns."""
    module = service("item-service")
    user_id = uuid.uuid4()
    headers = auth_headers(user_id)
    client = module.app.test_client()

    def send(key, **payload):
        with db.get_conn() as conn:
            module.on_event(conn, {"routing_key": key, "payload": {"list_id": 1, **payload}})

    def amounts():
        response = client.get("/api/v2/items?list_id=1", headers=headers)
        return {item["name"]: item["quantity"] for item in response.json}

    imported = {
        "recipe_id": 7,
        "added_by": str(user_id),
        "items": [
            {"name": "mjölk", "quantity": 2, "unit": "dl"},
            {"name": "ägg", "quantity": 3, "unit": None},
            {"name": "salt", "quantity": None, "unit": None},
        ],
    }
    return SimpleNamespace(send=send, amounts=amounts, client=client, headers=headers,
                           imported=imported, owner=str(user_id))


def scale(items, servings):
    items.send("recipe.scaled", recipe_id=7, original_servings=4, servings=servings)


def item_id(items, name):
    response = items.client.get("/api/v2/items?list_id=1", headers=items.headers)
    return next(item["id"] for item in response.json if item["name"] == name)


def test_items_follow_the_number_of_people(items):
    items.send("list.created", owner_id=items.owner)
    items.send("recipe.imported", **items.imported)
    items.send("recipe.imported", **items.imported)       # delivered twice
    assert items.amounts() == {"mjölk": 2, "ägg": 3, "salt": None}

    scale(items, 6)
    assert items.amounts() == {"mjölk": 3, "ägg": 4.5, "salt": None}
    scale(items, 3)
    scale(items, 4)
    assert items.amounts() == {"mjölk": 2, "ägg": 3, "salt": None}


def test_amount_changed_by_hand_is_left_alone(items):
    items.send("list.created", owner_id=items.owner)
    items.send("recipe.imported", **items.imported)
    endpoint = f"/api/v2/items/{item_id(items, 'mjölk')}"
    items.client.patch(endpoint, json={"quantity": 10}, headers=items.headers)
    # Ticking an item is not a change of its amount
    endpoint = f"/api/v2/items/{item_id(items, 'ägg')}"
    items.client.patch(endpoint, json={"is_checked": True}, headers=items.headers)

    scale(items, 8)
    assert items.amounts() == {"mjölk": 10, "ägg": 6, "salt": None}

    items.send("recipe.deleted", recipe_id=7)
    items.send("recipe.imported", **items.imported)       # an old copy must not bring them back
    assert items.amounts() == {"mjölk": 10}


def test_recipe_events_in_the_wrong_order_are_retried(items):
    """An error makes common/events.py try the event again later."""
    with pytest.raises(LookupError):
        items.send("recipe.imported", **items.imported)
    items.send("list.created", owner_id=items.owner)
    with pytest.raises(LookupError):
        scale(items, 6)
    items.send("recipe.imported", **items.imported)
    scale(items, 6)

    assert items.amounts()["mjölk"] == 3
