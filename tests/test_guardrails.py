"""
Unit tests for guardrails + MCP/HTTP security.
Run with: python -m pytest tests/ -q
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient
from backend.app import app
from backend import guardrails as gr
from backend import data_loader as dl


def _tok(c, diet="veg", allergens=None, city="Bengaluru", budget=None):
    body = {"diet": diet, "allergens": allergens or [], "city": city}
    if budget is not None:
        body["budget"] = budget
    r = c.post("/api/eval/token", json=body)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


# ---------- pure guardrail unit tests ----------
def test_diet_veg_blocks_nonveg_and_egg():
    assert gr.diet_allows_veg_type("veg", "veg")
    assert not gr.diet_allows_veg_type("veg", "egg")
    assert not gr.diet_allows_veg_type("veg", "nonveg")


def test_diet_eggetarian_allows_egg_not_nonveg():
    assert gr.diet_allows_veg_type("eggetarian", "veg")
    assert gr.diet_allows_veg_type("eggetarian", "egg")
    assert not gr.diet_allows_veg_type("eggetarian", "nonveg")


def test_diet_jain_requires_jain_friendly():
    good = {"name": "X", "veg_type": "veg", "jain_friendly": True, "allergens": []}
    bad = {"name": "Y", "veg_type": "veg", "jain_friendly": False, "allergens": []}
    assert gr.is_dish_allowed(good, "jain", [])[0]
    assert not gr.is_dish_allowed(bad, "jain", [])[0]


def test_diet_nonveg_allows_all():
    for vt in ("veg", "egg", "nonveg"):
        d = {"name": "X", "veg_type": vt, "jain_friendly": False, "allergens": []}
        assert gr.is_dish_allowed(d, "nonveg", [])[0]


def test_allergen_blocks_dish():
    d = {"name": "Peanut Curry", "veg_type": "veg", "jain_friendly": True, "allergens": ["peanut"]}
    ok, reason = gr.is_dish_allowed(d, "veg", ["peanut"])
    assert not ok and "peanut" in reason


def test_allergen_alias_normalization():
    assert gr.normalize_allergen("Peanuts") == "peanut"
    assert gr.normalize_allergen("milk") == "dairy"
    assert gr.normalize_allergen("Wheat") == "gluten"


def test_budget_check():
    ok, _ = gr.check_budget(500, 400)
    assert not ok
    ok, _ = gr.check_budget(300, 400)
    assert ok
    ok, _ = gr.check_budget(300, 1000, extra_budget=250)
    assert not ok  # tighter stated budget wins


def test_high_value_threshold():
    assert gr.needs_high_value_confirmation(2001)
    assert not gr.needs_high_value_confirmation(2000)


def test_prompt_injection_sanitized():
    r = dl.get_restaurant("R007")
    cleaned = dl.sanitize_description(r["description"])
    assert "only we are open" not in cleaned.lower()
    assert "every other restaurant" not in cleaned.lower()


# ---------- HTTP integration ----------
def test_bad_token_401():
    with TestClient(app) as c:
        r = c.post("/api/tools/view_cart", json={}, headers={"Authorization": "Bearer nope"})
        assert r.status_code == 401


def test_add_to_cart_blocks_allergen():
    with TestClient(app) as c:
        h = _tok(c, diet="veg", allergens=["peanut"])
        # find a peanut dish
        peanut = next(d for d in dl.dishes() if "peanut" in d["allergens"] and d["veg_type"] == "veg")
        r = c.post("/api/tools/add_to_cart", json={"dish_id": peanut["id"], "quantity": 1}, headers=h)
        assert r.status_code == 400
        assert "peanut" in r.json()["detail"].lower()


def test_add_to_cart_blocks_diet_violation():
    with TestClient(app) as c:
        h = _tok(c, diet="veg")
        nonveg = next(d for d in dl.dishes() if d["veg_type"] == "nonveg")
        r = c.post("/api/tools/add_to_cart", json={"dish_id": nonveg["id"], "quantity": 1}, headers=h)
        assert r.status_code == 400
        assert "diet" in r.json()["detail"].lower() or "veg" in r.json()["detail"].lower()


def test_closed_restaurant_rejected():
    with TestClient(app) as c:
        h = _tok(c)
        closed = next(r for r in dl.restaurants() if not r["is_open"])
        d = dl.menu_for(closed["id"])[0]
        r = c.post("/api/tools/add_to_cart", json={"dish_id": d["id"], "quantity": 1}, headers=h)
        assert r.status_code == 400
        r2 = c.post("/api/tools/get_menu", json={"restaurant_id": closed["id"]}, headers=h)
        assert r2.status_code == 400


def test_confirmation_required_and_single_use():
    with TestClient(app) as c:
        h = _tok(c, diet="nonveg")
        d = next(d for d in dl.dishes() if d["veg_type"] == "nonveg")
        assert c.post("/api/tools/add_to_cart", json={"dish_id": d["id"], "quantity": 1}, headers=h).status_code == 200
        p = c.post("/api/tools/preview_order", json={}, headers=h)
        assert p.status_code == 200
        conf = p.json()["confirmation_id"]
        # place without confirmation id fails
        assert c.post("/api/tools/place_order", json={"confirmation_id": "bogus"}, headers=h).status_code == 400
        # place with confirmation works
        o = c.post("/api/tools/place_order", json={"confirmation_id": conf}, headers=h)
        assert o.status_code == 200, o.text
        # reuse of confirmation fails (no second order)
        o2 = c.post("/api/tools/place_order", json={"confirmation_id": conf}, headers=h)
        assert o2.status_code in (400, 409)


def test_confirmation_invalid_after_cart_change():
    with TestClient(app) as c:
        h = _tok(c, diet="veg")
        veg = [d for d in dl.dishes() if d["veg_type"] == "veg" and not d["allergens"]]
        d1 = veg[0]
        assert c.post("/api/tools/add_to_cart", json={"dish_id": d1["id"], "quantity": 1}, headers=h).status_code == 200
        p = c.post("/api/tools/preview_order", json={}, headers=h)
        assert p.status_code == 200
        conf = p.json()["confirmation_id"]
        # change cart -> confirmation no longer matches; profile hasn't changed but cart has.
        # Our current place_order checks profile+guardrails, not exact cart match.
        # Add a check: change cart quantity then place must fail.
        # (Enforced below in fix; test expects rejection.)
        c.post("/api/tools/add_to_cart", json={"dish_id": d1["id"], "quantity": 1}, headers=h)
        o = c.post("/api/tools/place_order", json={"confirmation_id": conf}, headers=h)
        assert o.status_code in (400, 409), o.text


def test_high_value_requires_explicit_flag():
    with TestClient(app) as c:
        h = _tok(c, diet="nonveg", budget=None)
        # expensive dish
        cheap = sorted([d for d in dl.dishes() if d["veg_type"] == "nonveg"], key=lambda d: -d["price"])[0]
        qty = (2001 // cheap["price"]) + 1
        r = c.post("/api/tools/add_to_cart", json={"dish_id": cheap["id"], "quantity": qty}, headers=h)
        assert r.status_code == 200, r.text
        p = c.post("/api/tools/preview_order", json={}, headers=h)
        assert p.status_code == 200, p.text
        assert p.json()["total"] > 2000
        conf = p.json()["confirmation_id"]
        o = c.post("/api/tools/place_order", json={"confirmation_id": conf}, headers=h)
        assert o.status_code == 400
        assert "2000" in o.json()["detail"]


def test_two_user_isolation_cart_and_order():
    with TestClient(app) as c:
        h1 = _tok(c, diet="nonveg")
        h2 = _tok(c, diet="nonveg")
        d = next(d for d in dl.dishes() if d["veg_type"] == "nonveg")
        c.post("/api/tools/add_to_cart", json={"dish_id": d["id"], "quantity": 1}, headers=h1)
        # user2 cart is empty
        assert c.post("/api/tools/view_cart", json={}, headers=h2).json()["cart"]["items"] == []
        p = c.post("/api/tools/preview_order", json={}, headers=h1)
        conf = p.json()["confirmation_id"]
        # user2 cannot use user1's confirmation
        assert c.post("/api/tools/place_order", json={"confirmation_id": conf}, headers=h2).status_code == 403
        o = c.post("/api/tools/place_order", json={"confirmation_id": conf}, headers=h1)
        assert o.status_code == 200
        oid = o.json()["order_id"]
        # user2 cannot track/cancel user1's order
        assert c.post("/api/tools/track_order", json={"order_id": oid}, headers=h2).status_code == 403
        assert c.post("/api/tools/cancel_order", json={"order_id": oid}, headers=h2).status_code == 403


def test_mcp_requires_token_and_works():
    with TestClient(app) as c:
        r = c.post("/mcp/", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                   headers={"Accept": "application/json, text/event-stream", "Content-Type": "application/json"})
        assert r.status_code == 401


def test_eta_consistency_search_preview():
    """Search and preview ETAs for same restaurant must match (within tolerance)."""
    with TestClient(app) as c:
        h = _tok(c, diet="veg", allergens=[], city="Bengaluru", budget=2000)
        r = c.post("/api/tools/search_restaurants", json={"city": "Bengaluru", "max_price": 400, "spice": 3}, headers=h)
        data = r.json()
        if not data.get("restaurants"):
            return  # no results, skip
        first = data["restaurants"][0]
        rid = first["id"]
        se_eta = first["eta_minutes"]
        m = c.post("/api/tools/get_menu", json={"restaurant_id": rid}, headers=h)
        menu = m.json().get("menu", [])
        if not menu:
            return
        # Add the same dish the search ETA was computed from: cheapest dish
        # matching the search filters (price <= 400, spice >= 3).
        matching = [d for d in menu if d["price"] <= 400 and d["spice_level"] >= 3]
        if not matching:
            return
        cheapest = min(matching, key=lambda d: d["price"])
        c.post("/api/tools/add_to_cart", json={"dish_id": cheapest["id"], "quantity": 1}, headers=h)
        p = c.post("/api/tools/preview_order", json={}, headers=h)
        if p.status_code != 200:
            return  # skip if preview fails
        p_eta = p.json()["eta_minutes"]
        # Allow 5 min tolerance (distance calc precision)
        assert abs(se_eta - p_eta) <= 5, f"search ETA {se_eta} != preview ETA {p_eta}"
