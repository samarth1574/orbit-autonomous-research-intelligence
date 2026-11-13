"""Lazy import and process-wide caching for fastembed (optional `local-ml` extra).

fastembed is imported only when a local model is actually configured, so the
rest of the application works without the extra installed. Loaded models are
cached per (kind, model name, cache dir) because loading may download weights
(~70-150 MB) and builds an ONNX session; a lock makes concurrent first use
load the model once.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import cast

from app.providers.base import ProviderNotConfiguredError, ProviderUnavailableError

INSTALL_HINT = "install the local-ml extra (from backend/: uv sync --extra local-ml)"

_cache: dict[tuple[str, str, str], object] = {}
_cache_lock = threading.Lock()


def require_fastembed(provider: str) -> None:
    """Raise `ProviderNotConfiguredError` with an install hint if fastembed is missing."""
    try:
        import fastembed  # noqa: F401 - optional dependency, imported lazily
    except ImportError:
        raise ProviderNotConfiguredError(
            f"{provider}: the fastembed package is not installed; {INSTALL_HINT}"
        ) from None


def load_cached[ModelT](
    *,
    kind: str,
    model: str,
    cache_dir: Path,
    factory: Callable[[], ModelT],
    provider: str,
) -> ModelT:
    """Return the cached model for this key, creating it with `factory` once."""
    key = (kind, model, str(cache_dir))
    with _cache_lock:
        if key not in _cache:
            cache_dir.mkdir(parents=True, exist_ok=True)
            try:
                _cache[key] = factory()
            except Exception as exc:
                raise ProviderUnavailableError(
                    f"{provider}: could not load {kind} model {model} ({type(exc).__name__})"
                ) from exc
        return cast(ModelT, _cache[key])


def clear_cache() -> None:
    """Drop loaded models (tests / memory pressure)."""
    with _cache_lock:
        _cache.clear()
