"""Small JSON Pointer helpers used by faults and assertions."""

from typing import Any

from driftdungeon.errors import DataError

MISSING = object()
_NO_DEFAULT = object()


def decode_token(token: str) -> str:
    return token.replace("~1", "/").replace("~0", "~")


def tokens(pointer: str) -> list[str]:
    if not pointer.startswith("/"):
        raise DataError(f"Expected a relative JSON Pointer, got {pointer!r}")
    return [decode_token(token) for token in pointer[1:].split("/")]


def get_pointer(document: Any, pointer: str, default: Any = _NO_DEFAULT) -> Any:
    """Resolve a pointer; return ``default`` only when one is explicitly given."""
    current = document
    for token in tokens(pointer):
        found = False
        if isinstance(current, dict) and token in current:
            current = current[token]
            found = True
        elif isinstance(current, list) and token.isdigit():
            index = int(token)
            if 0 <= index < len(current):
                current = current[index]
                found = True
        if not found:
            if default is not _NO_DEFAULT:
                return default
            raise DataError(f"JSON Pointer {pointer!r} does not exist")
    return current


def lookup_pointer(document: Any, pointer: str) -> Any:
    """Resolve a pointer, returning ``MISSING`` when it is absent."""
    return get_pointer(document, pointer, MISSING)


def set_pointer(document: dict[str, Any], pointer: str, value: Any) -> None:
    path = tokens(pointer)
    current: Any = document
    for token in path[:-1]:
        if not isinstance(current, dict) or token not in current:
            raise DataError(f"JSON Pointer parent for {pointer!r} does not exist")
        current = current[token]
    if not isinstance(current, dict):
        raise DataError(f"JSON Pointer parent for {pointer!r} is not an object")
    current[path[-1]] = value


def remove_pointer(document: dict[str, Any], pointer: str) -> Any:
    path = tokens(pointer)
    current: Any = document
    for token in path[:-1]:
        if not isinstance(current, dict) or token not in current:
            raise DataError(f"JSON Pointer parent for {pointer!r} does not exist")
        current = current[token]
    if not isinstance(current, dict) or path[-1] not in current:
        raise DataError(f"JSON Pointer {pointer!r} does not exist")
    return current.pop(path[-1])
