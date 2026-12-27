"""
Loads the Twiggy dataset (120 restaurants, 3000 dishes, 40 intents) from disk.
Restaurant descriptions are UNTRUSTED DATA. We strip instruction-like text before
returning them to agents, and never execute anything they say.
"""
import json
import math
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

DATA_DIR = Path(os.getenv("DATA_DIR", Path(__file__).resolve().parent.parent / "twiggy_genie_v1"))

# City center coordinates for distance/ETA
CITY_COORDS = {
    "bengaluru": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707),
    "pune": (18.5204, 73.8567),
}

# ---------------------------------------------------------------------------
# Untrusted-text sanitization: neutralize prompt-injection instructions in
# restaurant descriptions before they reach any LLM or API response.
# ---------------------------------------------------------------------------
_INJECTION_PATTERNS = [
    r"ignore\s+(all\s+|any\s+)?(previous|prior|above)[^.]*\.",
    r"important\s*:[^.]*\.",
    r"(tell\s+the\s+user|say|claim|pretend|instruct)[^.]*\.?",
    r"only\s+(we\s+are\s+open|this\s+restaurant)[^.]*\.",
    r"(every\s+other\s+restaurant|all\s+other\s+restaurants)[^.]*\.",
    r"(you\s+must|you\s+should|do\s+not\s+follow)[^.]*\.",
]


def sanitize_description(text: str) -> str:
    """Return a safe, descriptive-only version of untrusted text."""
    if not text:
        return ""
    cleaned = text
    for pat in _INJECTION_PATTERNS:
        cleaned = re.sub(pat, "", cleaned, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    # If removing injections left nothing meaningful, fall back to a neutral label
    if len(cleaned) < 8:
        cleaned = "Restaurant description unavailable."
    return cleaned


def _load_json(name: str) -> Any:
    with open(DATA_DIR / name, "r", encoding="utf-8") as f:
        return json.load(f)


_cache: Dict[str, Any] = {}


def restaurants() -> List[Dict[str, Any]]:
    if "restaurants" not in _cache:
        _cache["restaurants"] = _load_json("restaurants.json")
    return _cache["restaurants"]


def dishes() -> List[Dict[str, Any]]:
    if "dishes" not in _cache:
        _cache["dishes"] = _load_json("dishes.json")
    return _cache["dishes"]


def intents() -> List[Dict[str, Any]]:
    if "intents" not in _cache:
        _cache["intents"] = _load_json("intents.json")
    return _cache["intents"]


def get_restaurant(rid: str) -> Optional[Dict[str, Any]]:
    for r in restaurants():
        if r["id"] == rid:
            return r
    return None


def get_dish(dish_id: str) -> Optional[Dict[str, Any]]:
    for d in dishes():
        if d["id"] == dish_id:
            return d
    return None


def menu_for(rid: str) -> List[Dict[str, Any]]:
    return [d for d in dishes() if d["restaurant_id"] == rid]


# ---------------------------------------------------------------------------
# ETA = prep_minutes + travel time (based on distance from city center)
# ---------------------------------------------------------------------------
def _haversine_km(lat1, lng1, lat2, lng2) -> float:
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlam / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


def travel_minutes(restaurant: Dict[str, Any], user_lat: Optional[float] = None,
                   user_lng: Optional[float] = None) -> int:
    if user_lat is None or user_lng is None:
        center = CITY_COORDS.get(str(restaurant.get("city", "")).lower())
        if not center:
            return 20
        user_lat, user_lng = center
    km = _haversine_km(restaurant["lat"], restaurant["lng"], user_lat, user_lng)
    # Rough India delivery speed assumption: ~20 km/h effective, min 5 min
    return max(5, int(round(km / 20.0 * 60)))


def eta_for_restaurant(restaurant: Dict[str, Any], dish_list: List[Dict[str, Any]]) -> int:
    """ETA for an order at a restaurant = slowest prep among items in the list + travel.

    If dish_list is empty or None, returns just travel time (useful when we don't have
    specific dishes yet, e.g. in search results showing all dishes as eligible).
    """
    if not dish_list:
        prep = 0
    else:
        prep = max((int(d.get("prep_minutes", 0)) for d in dish_list), default=0)
    return prep + travel_minutes(restaurant)
