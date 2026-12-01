"""
sites/http/json_path.py — Reading and comparing values in a JSON body.

Pure functions, no I/O: what the http checks use to find a value by dot path
and decide whether it is the one expected. They live apart from the actions so
they can be read, tested and reused without an `HttpClient` in sight.
"""

from __future__ import annotations

__all__ = ["as_int", "lookup", "same"]


def _digits(text: str) -> bool:
    """ASCII digits only. `str.isdigit()` also accepts '²', which `int()` then refuses."""
    return text.isascii() and text.isdigit()


def as_int(value) -> int | None:
    """An integer from an int or a string of digits; None for anything else, bool included."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and _digits(value.strip()):
        return int(value.strip())
    return None


def lookup(body, path: str) -> tuple[bool, object]:
    """Walk a dot path (`items.0.title`; "" is the whole body). Returns (found, value)."""
    if path == "":
        return True, body
    node = body
    for part in path.split("."):
        if isinstance(node, dict):
            if part not in node:
                return False, None
            node = node[part]
        elif isinstance(node, list):
            if not _digits(part) or int(part) >= len(node):
                return False, None
            node = node[int(part)]
        else:
            return False, None
    return True, node


def same(a, b) -> bool:
    """JSON equality: true is not 1, and 1 equals 1.0, at every depth."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b, strict=True))
    return type(a) is type(b) and a == b
