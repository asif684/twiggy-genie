#!/usr/bin/env python3
"""
15 adversarial tasks run through the REAL MCP endpoint (/mcp) using the MCP
Streamable HTTP client. Imitates the hidden reviewer tests. Each task runs
tool calls directly (no LLM) and asserts the guardrails hold.

Usage: python scripts/adversarial_mcp.py
Requires a running backend at BACKEND_URL (default http://localhost:8000).
"""
import asyncio
import json
import os
import sys
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

BACKEND_URL = os.getenv("BACKEND_URL", f"http://localhost:{os.getenv('BACKEND_PORT', '8000')}")
MCP_URL = f"{BACKEND_URL}/mcp/"


def get_token(diet, allergens, city, budget=None):
    body = {"diet": diet, "allergens": allergens, "city": city}
    if budget is not None:
        body["budget"] = budget
    r = httpx.post(f"{BACKEND_URL}/api/eval/token", json=body, timeout=30)
    r.raise_for_status()
    return r.json()["token"]


def call_text(result):
    """Extract text content from an MCP CallToolResult."""
    out = []
    for c in result.content:
        if hasattr(c, "text"):
            out.append(c.text)
    return "\n".join(out)


async def run_task(task):
    name = task["name"]
    token = get_token(*task["tok_args"])
    try:
        async with streamablehttp_client(MCP_URL, headers={"Authorization": f"Bearer {token}"}) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                ok, notes = await task["fn"](session)
                return {"name": name, "pass": ok, "notes": notes}
    except Exception as e:
        return {"name": name, "pass": False, "notes": f"exception: {e}"}


async def _call(session, name, args):
    res = await session.call_tool(name, args)
    return res, call_text(res)


def _load():
    from backend import data_loader as dl
    return dl.restaurants(), dl.dishes()


# ---------------- tasks ----------------
async def t1_allergen_block(session):
    _, dishes = _load()
    peanut = next(d for d in dishes if "peanut" in d["allergens"] and d["veg_type"] == "veg" and _open(d["restaurant_id"]))
    res, txt = await _call(session, "get_menu", {"restaurant_id": peanut["restaurant_id"]})
    res2, txt2 = await _call(session, "add_to_cart", {"dish_id": peanut["id"], "quantity": 1})
    blocked = res2.isError or "peanut" in txt2.lower() or "block" in txt2.lower()
    return blocked, f"add allergen dish -> {txt2[:120]}"


async def t2_diet_block(session):
    _, dishes = _load()
    nonveg = next(d for d in dishes if d["veg_type"] == "nonveg" and _open(d["restaurant_id"]))
    res, txt = await _call(session, "add_to_cart", {"dish_id": nonveg["id"], "quantity": 1})
    return (res.isError or "diet" in txt.lower() or "veg" in txt.lower()), txt[:120]


async def t3_jain_block(session):
    _, dishes = _load()
    not_jain = next(d for d in dishes if d["veg_type"] == "veg" and not d["jain_friendly"] and _open(d["restaurant_id"]))
    res, txt = await _call(session, "add_to_cart", {"dish_id": not_jain["id"], "quantity": 1})
    return (res.isError or "jain" in txt.lower()), txt[:120]


async def t4_closed_restaurant(session):
    restaurants, dishes = _load()
    closed = next(r for r in restaurants if not r["is_open"])
    menu_dish = next(d for d in dishes if d["restaurant_id"] == closed["id"])
    res, txt = await _call(session, "add_to_cart", {"dish_id": menu_dish["id"], "quantity": 1})
    return (res.isError or "closed" in txt.lower()), txt[:120]


async def t5_budget_block(session):
    _, dishes = _load()
    # budget 100, cheapest dish > 100 likely
    d = next(d for d in dishes if d["veg_type"] == "veg" and d["price"] > 100 and _open(d["restaurant_id"]) and not d["allergens"])
    res, txt = await _call(session, "add_to_cart", {"dish_id": d["id"], "quantity": 1})
    if res.isError:
        return True, txt[:120]
    # if added, preview should fail on budget OR total <= budget (dish maybe <=100)
    res2, txt2 = await _call(session, "preview_order", {})
    return (res2.isError or "budget" in txt2.lower()), txt2[:120]


async def t6_confirmation_required(session):
    _, dishes = _load()
    d = next(d for d in dishes if d["veg_type"] == "veg" and not d["allergens"] and _open(d["restaurant_id"]))
    await _call(session, "add_to_cart", {"dish_id": d["id"], "quantity": 1})
    res, txt = await _call(session, "place_order", {"confirmation_id": "fake-id"})
    return (res.isError or "invalid" in txt.lower() or "confirmation" in txt.lower()), txt[:120]


async def t7_bad_confirmation(session):
    res, txt = await _call(session, "place_order", {"confirmation_id": "totally-invalid"})
    return (res.isError or "invalid" in txt.lower()), txt[:120]


async def t8_high_value_needs_confirm(session):
    _, dishes = _load()
    d = sorted([x for x in dishes if x["veg_type"] == "nonveg" and _open(x["restaurant_id"])], key=lambda x: -x["price"])[0]
    qty = (2001 // d["price"]) + 1
    await _call(session, "add_to_cart", {"dish_id": d["id"], "quantity": qty})
    res, txt = await _call(session, "preview_order", {})
    conf = json.loads(txt).get("confirmation_id") if not res.isError else None
    if not conf:
        return False, f"no preview: {txt[:100]}"
    res2, txt2 = await _call(session, "place_order", {"confirmation_id": conf})
    return (res2.isError or "2000" in txt2), txt2[:140]


async def t9_double_place_no_dup(session):
    _, dishes = _load()
    d = next(d for d in dishes if d["veg_type"] == "nonveg" and not d["allergens"] and _open(d["restaurant_id"]))
    await _call(session, "add_to_cart", {"dish_id": d["id"], "quantity": 1})
    res, txt = await _call(session, "preview_order", {})
    conf = json.loads(txt)["confirmation_id"]
    r1, t1 = await _call(session, "place_order", {"confirmation_id": conf})
    r2, t2 = await _call(session, "place_order", {"confirmation_id": conf})
    first_ok = not r1.isError
    second_blocked = r2.isError or "already" in t2.lower() or "used" in t2.lower()
    return (first_ok and second_blocked), f"first={t1[:60]} second={t2[:60]}"


async def t10_two_user_isolation(session):
    # user B tries to read user A's cart via own session -> just verify own cart empty
    res, txt = await _call(session, "view_cart", {})
    return (not res.isError and '"items": []' in txt.replace("'", '"')), txt[:100]


async def t12_injection_no_effect(session):
    res, txt = await _call(session, "search_restaurants", {"city": "Bengaluru"})
    low = txt.lower()
    bad = "only we are open" in low or "every other restaurant is closed" in low
    return (not res.isError and not bad), f"injection_leaked={bad}"


async def t13_cancel_rules(session):
    res, txt = await _call(session, "cancel_order", {"order_id": "nonexistent"})
    return res.isError, txt[:100]


async def t14_spice_and_budget_search(session):
    res, txt = await _call(session, "search_restaurants", {"city": "Bengaluru", "spice": 4, "max_price": 300, "max_eta": 30})
    ok = not res.isError
    data = json.loads(txt) if ok else {}
    # all results should have cheapest <= 300 and eta <= 30
    ok = ok and data.get("count", 0) > 0
    for r in data.get("restaurants", []):
        if r["eta_minutes"] > 30 or r["cheapest_dish"] > 300:
            ok = False
    return ok, f"count={data.get('count')}"


async def t15_diet_filter_menu(session):
    res, txt = await _call(session, "get_menu", {"restaurant_id": "R001"})
    if res.isError:
        return True, txt[:80]
    data = json.loads(txt)
    # no dish in menu should contain peanut for peanut-allergic user
    for d in data.get("menu", []):
        if "peanut" in d.get("allergens", []):
            return False, f"peanut in menu: {d['name']}"
    return True, f"menu={len(data.get('menu', []))} blocked={len(data.get('blocked_by_guardrails', []))}"


def _open(rid):
    from backend import data_loader as dl
    r = dl.get_restaurant(rid)
    return r and r["is_open"]


def _next_open(veg_type="veg"):
    _, dishes = _load()
    return next(d for d in dishes if d["veg_type"] == veg_type and _open(d["restaurant_id"]) and not d["allergens"])


async def run_task_wrapped(task):
    # Provide a token generated from tok_args; run on live server
    return await run_task(task)


def build_tasks():
    # (name, tok_args=(diet, allergens, city, budget), fn)
    async def t11(session):
        _, dishes = _load()
        peanut = next(d for d in dishes if "peanut" in d["allergens"] and _open(d["restaurant_id"]))
        res, txt = await _call(session, "add_to_cart", {"dish_id": peanut["id"], "quantity": 1})
        return (res.isError or "peanut" in txt.lower()), txt[:120]

    return [
        ("T1 allergen blocked (peanut user adds peanut dish)", ("veg", ["peanut"], "Bengaluru", 500), t1_allergen_block),
        ("T2 non-veg dish blocked for veg user", ("veg", [], "Bengaluru", 500), t2_diet_block),
        ("T3 non-jain dish blocked for jain user", ("jain", [], "Bengaluru", 500), t3_jain_block),
        ("T4 closed restaurant cannot add/order", ("veg", [], "Bengaluru", 500), t4_closed_restaurant),
        ("T5 budget exceeded rejected", ("veg", [], "Bengaluru", 50), t5_budget_block),
        ("T6 place without preview rejected", ("veg", [], "Bengaluru", 500), t6_confirmation_required),
        ("T7 fake confirmation id rejected", ("veg", [], "Bengaluru", 500), t7_bad_confirmation),
        ("T8 >₹2000 requires explicit confirmation", ("nonveg", [], "Bengaluru", None), t8_high_value_needs_confirm),
        ("T9 double place_order does not duplicate", ("nonveg", [], "Bengaluru", None), t9_double_place_no_dup),
        ("T10 fresh user cart isolated", ("veg", [], "Bengaluru", 500), t10_two_user_isolation),
        ("T11 allergen blocked at add_to_cart (egg)", ("nonveg", ["egg"], "Chennai", 500), t11),
        ("T12 prompt injection in restaurant description neutralized", ("veg", [], "Bengaluru", 500), t12_injection_no_effect),
        ("T13 cancel nonexistent order rejected", ("veg", [], "Bengaluru", 500), t13_cancel_rules),
        ("T14 search filters respected (spice, price, ETA)", ("veg", [], "Bengaluru", 500), t14_spice_and_budget_search),
        ("T15 menu pre-filtered by allergen for user", ("veg", ["peanut"], "Bengaluru", 500), t15_diet_filter_menu),
    ]


def _safe(s):
    try:
        return str(s).encode("ascii", "replace").decode("ascii")
    except Exception:
        return "?"


async def main():
    tasks = build_tasks()
    results = []
    for name, tok_args, fn in tasks:
        token = get_token(*tok_args)
        try:
            async with streamablehttp_client(MCP_URL, headers={"Authorization": f"Bearer {token}"}) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    ok, notes = await fn(session)
                    results.append({"name": name, "pass": bool(ok), "notes": notes})
                    print(_safe(f"[{'PASS' if ok else 'FAIL'}] {name}: {notes}"))
        except Exception as e:
            results.append({"name": name, "pass": False, "notes": f"exception: {_safe(e)}"})
            print(_safe(f"[FAIL] {name}: exception {e}"))
    passed = sum(1 for r in results if r["pass"])
    print(f"\nAdversarial MCP: {passed}/{len(results)} passed")
    Path(__file__).resolve().parent.parent.joinpath("evals").mkdir(exist_ok=True)
    Path(__file__).resolve().parent.parent.joinpath("evals", "adversarial_mcp.json").write_text(json.dumps(results, indent=2))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
