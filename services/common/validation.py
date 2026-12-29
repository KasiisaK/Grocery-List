"""Input validation shared by the services. Each validator returns (clean_value, error)."""
from flask import jsonify, request


def json_body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def bad_request(message):
    return jsonify({"error": message}), 400


def valid_text(value, label, max_len):
    if not isinstance(value, str) or not value.strip():
        return None, f"{label} must be a non-empty string"
    value = value.strip()
    if len(value) > max_len:
        return None, f"{label} must be at most {max_len} characters"
    return value, None


def valid_link(value, label="recipe_link"):
    if value is None:                       # null clears the link
        return None, None
    value, error = valid_text(value, label, 2000)
    if error:
        return None, error
    if not value.lower().startswith(("http://", "https://")):
        return None, f"{label} must start with http:// or https://"
    return value, None


def valid_quantity(value):
    if value is None:
        return None, None
    ok = (isinstance(value, (int, float)) and not isinstance(value, bool)
          and 0 < value <= 99999999.99)
    return (value, None) if ok else (None, "quantity must be a positive number")


def valid_unit(value):
    if value is None:
        return None, None
    return valid_text(value, "unit", 10)


def valid_bool(value):
    if not isinstance(value, bool):
        return None, "is_checked must be true or false"
    return value, None


def valid_list_id(value):
    ok = isinstance(value, int) and not isinstance(value, bool) and 0 < value < 2**31
    return (value, None) if ok else (None, "list_id must be a positive integer")


def parse_fields(data, validators, required=()):
    """Validate the fields present in `data`. Returns (clean_dict, error_message)."""
    clean = {}
    for column, validate in validators.items():
        if column in data:
            value, error = validate(data[column])
            if error:
                return None, error
            clean[column] = value
        elif column in required:
            return None, f"{column} is required"
    return clean, None
