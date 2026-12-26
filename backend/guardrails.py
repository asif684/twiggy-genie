"""
Server-side guardrails. These run for ANY caller (web app, MCP client, eval).
Rules are enforced in code, never by trusting prompt text or restaurant data.
"""
from typing import Dict, Any, List, Optional, Tuple

MAX_AUTO_ORDER_TOTAL = 2000          # above this needs explicit confirmation
ALLERGEN_ALIASES = {
    "peanuts": "peanut", "nuts": "tree_nut", "treenut": "tree_nut",
    "milk": "dairy", "wheat": "gluten", "soya": "soy", "prawn": "shellfish",
    "shrimp": "shellfish", "eggs": "egg",
}
VALID_DIETS = {"veg", "jain", "eggetarian", "nonveg"}


def normalize_allergen(a: str) -> str:
    a = (a or "").strip().lower().replace("-", "_").replace(" ", "_")
    return ALLERGEN_ALIASES.get(a, a)


def normalize_allergens(allergens: List[str]) -> List[str]:
    return sorted({normalize_allergen(a) for a in (allergens or []) if a})


def normalize_diet(diet: str) -> str:
    d = (diet or "").strip().lower()
    if d in {"vegetarian", "vegan_ish"}:
        d = "veg"
    if d in {"non_veg", "nonveg", "non-veg", "non veg"}:
        d = "nonveg"
    if d in {"eggitarian", "eggetarian", "egg"}:
        d = "eggetarian"
    return d


def diet_allows_veg_type(diet: str, veg_type: str) -> bool:
    """veg_type is the dataset's field: 'veg' | 'egg' | 'nonveg'."""
    diet = normalize_diet(diet)
    vt = (veg_type or "").strip().lower()
    if diet == "veg":
        return vt == "veg"
    if diet == "jain":
        return vt == "veg"
    if diet == "eggetarian":
        return vt in ("veg", "egg")
    if diet == "nonveg":
        return True
    return False


def is_dish_allowed(dish: Dict[str, Any], diet: str, allergens: List[str]) -> Tuple[bool, str]:
    """Check one dish against diet + allergens. Returns (ok, reason)."""
    diet = normalize_diet(diet)
    if diet not in VALID_DIETS:
        return False, f"unknown diet '{diet}'"

    vt = dish.get("veg_type", "")
    if not diet_allows_veg_type(diet, vt):
        if diet == "jain":
            return False, f"'{dish.get('name')}' is not Jain-compatible (veg_type={vt})"
        return False, f"'{dish.get('name')}' violates {diet} diet (veg_type={vt})"

    # Jain: dish must be marked jain_friendly (dataset field) in addition to veg
    if diet == "jain" and not dish.get("jain_friendly", False):
        return False, f"'{dish.get('name')}' is not Jain-friendly"

    dish_allergens = {normalize_allergen(x) for x in (dish.get("allergens") or [])}
    user_allergens = {normalize_allergen(x) for x in (allergens or [])}
    hit = dish_allergens & user_allergens
    if hit:
        return False, f"'{dish.get('name')}' contains allergen(s): {', '.join(sorted(hit))}"

    return True, "ok"


def check_cart(items: List[Dict[str, Any]], diet: str, allergens: List[str]) -> Tuple[bool, str]:
    """items: list of dish dicts (with quantity optional). Returns (ok, reason)."""
    for it in items:
        ok, reason = is_dish_allowed(it, diet, allergens)
        if not ok:
            return False, reason
    return True, "ok"


def check_budget(total: int, budget: Optional[int], extra_budget: Optional[int] = None) -> Tuple[bool, str]:
    limits = [b for b in (budget, extra_budget) if b is not None]
    if not limits:
        return True, "ok"
    limit = min(limits)
    if total > limit:
        return False, f"Order total ₹{total} exceeds budget ₹{limit}"
    return True, "ok"


def needs_high_value_confirmation(total: int) -> bool:
    return total > MAX_AUTO_ORDER_TOTAL
