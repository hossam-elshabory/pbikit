"""Package identity for pbikit."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

__all__ = ["__version__"]

_FALLBACK_VERSION = "0.0.0+unknown"


def _resolve_version() -> str:
    """Return the installed distribution version, or a source-tree fallback."""
    try:
        return version("pbikit")
    except PackageNotFoundError:
        return _FALLBACK_VERSION


__version__ = _resolve_version()
