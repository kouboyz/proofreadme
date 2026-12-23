"""Phase 4 and Phase 5c experiment designs. No reference data or scores."""

from .generation.contract import FEATURE_LIMIT, OVERVIEW_LIMIT

MODES = ("rules", "features", "overview", "both")
EXTENDED_MODES = (*MODES, "adaptive", "fixed_order", "adaptive_fixed_order")
ADAPTIVE = {"adaptive", "adaptive_fixed_order"}
FIXED_ORDER = {"fixed_order", "adaptive_fixed_order"}


def methods(extended: bool) -> tuple[str, ...]:
    return EXTENDED_MODES if extended else MODES


def selection_mode(method: str, count: int | None = None) -> str:
    """Return the fields delegated for this case, or across the whole method."""
    if method in MODES:
        return method
    if method not in EXTENDED_MODES:
        raise ValueError("unknown method")
    if method in ADAPTIVE and count is not None:
        if count <= OVERVIEW_LIMIT:
            return "rules"
        if count <= FEATURE_LIMIT:
            return "overview"
    return "both"
