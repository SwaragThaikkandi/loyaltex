"""LaTeX math -> Office Math Markup Language (OMML), Word's native equation format."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .omml import MathConverter, latex_to_omml

__all__ = ["MathConverter", "latex_to_omml"]


def __getattr__(name: str) -> Any:
    # Lazy import: ``loyaltex.latex.plain`` needs ``math.symbols`` while ``math.omml``
    # needs ``latex.plain``; importing omml eagerly here would create a cycle.
    if name in __all__:
        from . import omml

        return getattr(omml, name)
    raise AttributeError(name)
