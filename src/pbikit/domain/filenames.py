"""Cross-platform filename safety checks for model documents and objects."""

from __future__ import annotations

__all__ = ["is_safe_filename"]

_RESERVED_CHARACTERS = frozenset('<>:"|?*/\\')
_FIRST_PRINTABLE_CODE_POINT = 32
_DELETE_CODE_POINT = 127
_WINDOWS_DEVICE_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{index}" for index in range(1, 10)),
        *(f"LPT{index}" for index in range(1, 10)),
    }
)


def is_safe_filename(name: str) -> bool:
    """Return whether ``name`` is safe as a cross-platform single path segment."""
    if not name or name in {".", ".."}:
        return False
    if any(character in _RESERVED_CHARACTERS for character in name):
        return False
    if any(
        ord(character) < _FIRST_PRINTABLE_CODE_POINT or ord(character) == _DELETE_CODE_POINT
        for character in name
    ):
        return False
    if name.endswith((".", " ")):
        return False
    stem = name.split(".", 1)[0].upper()
    return stem not in _WINDOWS_DEVICE_NAMES
