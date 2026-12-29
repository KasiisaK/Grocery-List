"""Finds the recipe in a web page and splits its ingredients into amount, unit and name.

Many recipe sites describe their recipes in a hidden block of JSON, so that search engines can
read them (https://schema.org/Recipe, "JSON-LD"). Only that block is used, never the visible
text of the page, because the visible text looks different on every site."""
import html
import json
import re
import unicodedata
from collections import deque
from html.parser import HTMLParser

MAX_INGREDIENTS = 100
MAX_STEPS = 100
MAX_STEP_LENGTH = 2000
MAX_NAME_LENGTH = 100            # same as list_items.name
MAX_SERVINGS = 100


# ---------------------------------------------------------------------------
# Finding the recipe
# ---------------------------------------------------------------------------
class _JsonLdCollector(HTMLParser):
    """Collects the text of every <script type="application/ld+json">."""
    def __init__(self):
        super().__init__()
        self.blocks = []
        self._inside = False

    def handle_starttag(self, tag, attrs):
        script_type = (dict(attrs).get("type") or "").strip().lower()
        self._inside = tag == "script" and script_type.startswith("application/ld+json")
        if self._inside:
            self.blocks.append("")

    def handle_data(self, data):
        if self._inside:
            self.blocks[-1] += data

    def handle_endtag(self, tag):
        self._inside = False


def _as_list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _find_recipe(data):
    """Search nested JSON for the first object with "@type": "Recipe"."""
    queue = deque([data])
    while queue:
        node = queue.popleft()
        if isinstance(node, dict):
            if "Recipe" in _as_list(node.get("@type")):
                return node
            queue.extend(node.values())
        elif isinstance(node, list):
            queue.extend(node)
    return None


def _clean(text):
    """Plain text on one line: no HTML tags, no &amp; codes, no extra spaces."""
    text = re.sub(r"<[^<>]*>", " ", html.unescape(text))
    return " ".join(text.replace("\x00", "").split())


def _servings(value):
    """The first number in e.g. 4, "4 portioner", "Serves 4-6" or ["4", "4 servings"]."""
    for entry in _as_list(value):
        if isinstance(entry, dict):              # {"@type": "QuantitativeValue", "value": 4}
            entry = entry.get("value")
        match = re.search(r"\d+", str(entry))
        if match and len(match.group()) <= 3 and 1 <= int(match.group()) <= MAX_SERVINGS:
            return int(match.group())
    return None


def _steps(value):
    """Instructions can be one text, a list of texts, steps, or sections with steps in them."""
    steps = []
    for entry in _as_list(value):
        if isinstance(entry, str):
            # One long text: a new line or the end of a paragraph starts a new step
            lines = re.sub(r"(?i)<br\s*/?>|</p>|</li>", "\n", html.unescape(entry)).split("\n")
            steps.extend(lines)
        elif isinstance(entry, dict):
            if entry.get("itemListElement"):
                steps.extend(_steps(entry["itemListElement"]))
            else:
                steps.append(str(entry.get("text") or entry.get("name") or ""))
    return [step[:MAX_STEP_LENGTH] for step in map(_clean, steps) if step]


def parse_recipe(page):
    """Returns {title, servings, ingredients, instructions}, or None if there is no usable recipe."""
    collector = _JsonLdCollector()
    collector.feed(page)
    for block in collector.blocks:
        try:
            recipe = _find_recipe(json.loads(block, strict=False))
            if recipe is None:
                continue
            lines = [_clean(line) for line in _as_list(recipe.get("recipeIngredient"))
                     if isinstance(line, str)]
            ingredients = [parse_ingredient(line) for line in lines if line][:MAX_INGREDIENTS]
            if ingredients:
                return {
                    "title": _clean(str(recipe.get("name") or ""))[:200] or "Recipe",
                    "servings": _servings(recipe.get("recipeYield")),
                    "ingredients": ingredients,
                    "instructions": _steps(recipe.get("recipeInstructions"))[:MAX_STEPS],
                }
        except (ValueError, RecursionError):     # broken or absurdly nested JSON: try the next block
            continue
    return None


# ---------------------------------------------------------------------------
# Understanding an ingredient
# ---------------------------------------------------------------------------
# How a unit can be written -> how we show it (at most 10 characters, like list_items.unit)
UNITS = {
    alias: unit
    for unit, aliases in {
        # metric
        "g": "g gram grams gr", "hg": "hg hekto", "kg": "kg kilo kilos kilogram kilograms",
        "ml": "ml milliliter milliliters millilitre millilitres", "cl": "cl centiliter",
        "dl": "dl deciliter deciliters", "l": "l liter liters litre litres",
        # Swedish
        "krm": "krm kryddmått", "tsk": "tsk tesked teskedar", "msk": "msk matsked matskedar",
        "st": "st styck stycken", "port": "port portion portioner", "klyfta": "klyfta", "klyftor": "klyftor", "burk": "burk",
        "burkar": "burkar", "paket": "paket pkt", "förp": "förp förpackning förpackningar",
        "påse": "påse", "påsar": "påsar", "knippe": "knippe", "kruka": "kruka", "nypa": "nypa",
        "skiva": "skiva", "skivor": "skivor",
        # English
        "tsp": "tsp tsps teaspoon teaspoons", "tbsp": "tbsp tbsps tablespoon tablespoons",
        "cup": "cup", "cups": "cups", "oz": "oz ounce ounces", "lb": "lb lbs pound pounds",
        "clove": "clove", "cloves": "cloves", "can": "can", "cans": "cans", "tin": "tin",
        "tins": "tins", "pinch": "pinch", "slice": "slice", "slices": "slices", "bunch": "bunch",
        "pack": "pack package packet", "packs": "packs packages packets",
    }.items()
    for alias in aliases.split()
}

AMOUNT = re.compile(r"(?:(?P<whole>\d+)\s+)?(?P<top>\d+)/(?P<bottom>\d+)|(?P<number>\d+(?:[.,]\d+)?)")
UNIT = re.compile(r"([^\W\d_]+)\.?(?=[\s(]|$)")
# What follows the amount when the line means something else than "amount unit name", for example
# "1-2 cloves", "2 x 400 g cans", "1 dl + 2 msk sugar", "1 cup or 250 ml milk"
UNCLEAR = re.compile(r"[\W\d]|(?:x|or|to|and|plus|eller|till|och|à)\b", re.IGNORECASE)


def _amount(match):
    """The number, or None if it cannot be trusted."""
    if match["number"]:
        whole, _, decimals = match["number"].replace(",", ".").partition(".")
        if len(decimals) == 3 and int(whole) > 0:
            return None                          # "1,000 g": one or a thousand?
        value = float(f"{whole}.{decimals or 0}")
    elif int(match["bottom"]) == 0:
        return None
    else:
        value = int(match["whole"] or 0) + int(match["top"]) / int(match["bottom"])
    return round(value, 4) if 0.01 <= value <= 99999 else None


def parse_ingredient(line):
    """"2 dl mjölk" -> {"name": "mjölk", "quantity": 2.0, "unit": "dl"}
    A line that is not clearly understood becomes an item with the whole line as its name and no
    quantity. It then does not change with the number of people, which is better than a wrong amount."""
    too_long = len(line) > MAX_NAME_LENGTH
    as_text = line[:MAX_NAME_LENGTH - 1] + "…" if too_long else line
    unclear = {"name": as_text, "quantity": None, "unit": None}
    if too_long:
        return unclear

    # "1½" -> "1 1/2"
    line = re.sub("[¼-¾⅐-⅞]",
                  lambda m: " " + unicodedata.normalize("NFKC", m[0]).replace("⁄", "/"), line).strip()
    line = re.sub(r"^(?:ca|cirka|about|approx)\b\.?\s*", "", line, flags=re.IGNORECASE)   # "ca 500 g"
    match = AMOUNT.match(line)
    quantity = _amount(match) if match else None
    if quantity is None:
        return unclear
    rest = line[match.end():]
    name = rest.strip()

    unit = None
    unit_match = UNIT.match(name)
    if unit_match and unit_match[1].lower() in UNITS:
        unit = UNITS[unit_match[1].lower()]
        name = name[unit_match.end():].strip()
        name = re.sub(r"^\([^)]*\)\s*", "", name)            # "2 cups (480 ml) milk"
        name = re.sub(r"^of\s+", "", name, flags=re.IGNORECASE)
    elif rest[:1].isalpha():
        return unclear                                       # "250g/9oz flour"
    if not name or UNCLEAR.match(name):
        return unclear
    return {"name": name, "quantity": quantity, "unit": unit}
