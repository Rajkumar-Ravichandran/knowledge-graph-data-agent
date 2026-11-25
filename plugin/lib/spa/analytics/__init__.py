"""Analytical toolkit: decomposition, significance, causal estimation, data quality, reviews.

Heavy dependencies (SciPy, statsmodels, scikit-learn, econml) are optional. Each module
imports them lazily and raises :class:`MissingDependency` with an install hint when a
feature that needs one is called without it.
"""

from __future__ import annotations

import importlib
from types import ModuleType


class MissingDependency(ImportError):
    """An optional package needed for the requested feature is not installed."""


def optional_import(module: str, feature: str, extra: str = "stats") -> ModuleType:
    """Import ``module`` or raise :class:`MissingDependency` naming the feature that needs it.

    Args:
        module: Dotted module name, for example ``"statsmodels.tsa.holtwinters"``.
        feature: Human-readable name of the feature, used in the error message.
        extra: Optional-dependency group that provides the package.
    """
    try:
        return importlib.import_module(module)
    except ImportError as exc:
        top = module.split(".")[0]
        raise MissingDependency(
            f"{feature} needs the optional package '{top}'. Install it with "
            f"`pip install {top}` (or the project's '[{extra}]' extra)."
        ) from exc


def has_module(module: str) -> bool:
    """True when ``module`` can be imported."""
    try:
        importlib.import_module(module)
    except ImportError:
        return False
    return True


__all__ = ["MissingDependency", "has_module", "optional_import"]
