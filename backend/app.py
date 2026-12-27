"""
Twiggy Genie FastAPI application: Commerce API + MCP-over-HTTP tools + auth.
"""
import json
import os
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import data_loader as dl
from . import guardrails as gr
from .auth import hash_password, verify_password, issue_token, revoke_token, validate_token
from .database import db
from .simulator import start_simulator

@asynccontextmanager
async def _lifespan(app_):
    start_simulator()
    try:
        from .mcp_server import mcp as _mcp
        async with _mcp._session_manager.run():
            yield
    except Exception:
        yield


app = FastAPI(title="Twiggy Genie API", version="1.0.0", lifespan=_lifespan)

FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000").rstrip("/")
# Comma-separated extra allowed origins (e.g. the deployed frontend URL).
EXTRA_ORIGINS = [o.strip().rstrip("/") for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()]

MCP_TTL = int(os.getenv("TOKEN_EXPIRATION", "86400"))
CONFIRMATION_TTL = int(os.getenv("CONFIRMATION_EXPIRATION", "900"))


def _allowed_origins() -> List[str]:
    origins = [
        FRONTEND_URL,
        "http://localhost:3000",
        "http://localhost:3100",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:3100",
    ]
    origins.extend(EXTRA_ORIGINS)
    seen, out = set(), []
    for o in origins:
        if o and o not in seen:
            seen.add(o)
            out.append(o)
    return out


app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins(),
    allow_origin_regex=r"https://[a-z0-9-]+\.onrender\.com|http://(localhost|127\.0\.0\.1):\d+",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------
class EvalTokenRequest(BaseModel):
    diet: str
    allergens: List[str] = Field(default_factory=list)
    city: str
    budget: Optional[int] = None


class SignupRequest(BaseModel):
    username: str
    password: str
    diet: str = "veg"
    allergens: List[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    budget: Optional[int] = None
    address: Optional[str] = None


class LoginRequest(BaseModel):
    username: str
    password: str


class ProfileUpdate(BaseModel):
    diet: Optional[str] = None
    allergens: Optional[List[str]] = None
    city: Optional[str] = None
    budget: Optional[int] = None
    address: Optional[str] = None


class SearchRequest(BaseModel):
    city: Optional[str] = None
    cuisine: Optional[str] = None
    veg: Optional[bool] = None
    min_rating: Optional[float] = None
    max_price: Optional[int] = None
    max_eta: Optional[int] = None
    spice: Optional[int] = None  # minimum spice level (1-5); 4+ = spicy
    max_budget: Optional[int] = None


class MenuRequest(BaseModel):
    restaurant_id: str


class AddToCartRequest(BaseModel):
    dish_id: str
    quantity: int = 1
    max_budget: Optional[int] = None


class UpdateCartRequest(BaseModel):
    dish_id: str
    quantity: int


class ViewCartRequest(BaseModel):
    pass


class PreviewOrderRequest(BaseModel):
    pass


class PlaceOrderRequest(BaseModel):
    confirmation_id: str
    confirm_high_value: bool = False


class TrackOrderRequest(BaseModel):
    order_id: str


class CancelOrderRequest(BaseModel):
    order_id: str


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _auth(authorization: Optional[str]) -> Dict[str, Any]:
    """Validate bearer token from Authorization header. Returns user dict."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Authorization header (expected 'Bearer <token>').")
    token = authorization[7:].strip()
    user_id, user = validate_token(token)
    if not user_id or not user:
        raise HTTPException(status_code=401, detail="Invalid or expired token. Get a new one from /api/eval/token or log in.")
    return user


def _cart_items_with_dishes(user_id: str) -> Dict[str, Any]:
    cart = db.get_cart(user_id) or {"restaurant_id": None, "items": [], "max_budget": None}
    enriched = []
    total = 0
    for it in cart["items"]:
        dish = dl.get_dish(it["dish_id"])
        if not dish:
            continue
        qty = it["quantity"]
        total += dish["price"] * qty
        enriched.append({**dish, "quantity": qty, "line_total": dish["price"] * qty})
    return {"restaurant_id": cart.get("restaurant_id"), "items": enriched, "total": total,
            "max_budget": cart.get("max_budget"), "count": sum(i["quantity"] for i in cart["items"])}


def _profile_hash(user: Dict[str, Any]) -> str:
    import hashlib
    payload = json.dumps({"diet": user["diet"], "allergens": user["allergens"]}, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def _orders_with_restaurant(user_id: str) -> List[Dict[str, Any]]:
    out = []
    for o in db.get_orders_by_user(user_id):
        r = dl.get_restaurant(o["restaurant_id"]) or {}
        out.append({
            "id": o["id"], "restaurant_id": o["restaurant_id"],
            "restaurant_name": r.get("name", o["restaurant_id"]),
            "items": json.loads(o["items_json"]), "total": o["total"],
            "status": o["status"], "eta_minutes": o["eta_minutes"],
            "created_at": o["created_at"], "delivered_at": o["delivered_at"],
            "events": db.get_order_events(o["id"]),
        })
    return out


# ---------------------------------------------------------------------------
# Auth + profile endpoints
# ---------------------------------------------------------------------------
@app.post("/api/auth/signup")
def signup(req: SignupRequest):
    if db.get_user_by_username(req.username):
        raise HTTPException(status_code=409, detail="Username already taken.")
    uid = f"u_{secrets.token_hex(6)}"
    diet = gr.normalize_diet(req.diet)
    if diet not in gr.VALID_DIETS:
        raise HTTPException(status_code=400, detail=f"Invalid diet '{req.diet}'. Use veg, jain, eggetarian, or nonveg.")
    db.create_user(uid, req.username, hash_password(req.password), diet,
                   gr.normalize_allergens(req.allergens), req.city, req.budget, req.address)
    token = issue_token(uid)
    return {"token": token, "user_id": uid, "profile": db.get_user(uid)}


@app.post("/api/auth/login")
def login(req: LoginRequest):
    user = db.get_user_by_username(req.username)
    if not user or not user.get("password_hash") or not verify_password(req.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid username or password.")
    token = issue_token(user["id"])
    return {"token": token, "user_id": user["id"], "profile": user}


@app.post("/api/auth/logout")
def logout(authorization: Optional[str] = Header(default=None)):
    if authorization and authorization.lower().startswith("bearer "):
        revoke_token(authorization[7:].strip())
    return {"status": "logged_out"}


@app.get("/api/profile")
def get_profile(authorization: Optional[str] = Header(default=None)):
    return _auth(authorization)


@app.put("/api/profile")
def put_profile(req: ProfileUpdate, authorization: Optional[str] = Header(default=None)):
    user = _auth(authorization)
    diet = gr.normalize_diet(req.diet) if req.diet else user["diet"]
    if diet not in gr.VALID_DIETS:
        raise HTTPException(status_code=400, detail="Invalid diet.")
    allergens = gr.normalize_allergens(req.allergens) if req.allergens is not None else user["allergens"]
    db.update_user_profile(user["id"], diet, allergens,
                           req.city or user["city"],
                           req.budget if req.budget is not None else user["budget"],
                           req.address if req.address is not None else user["address"])
    return db.get_user(user["id"])


# ---------------------------------------------------------------------------
# Eval token endpoint (contract)
# ---------------------------------------------------------------------------
@app.post("/api/eval/token")
def eval_token(req: EvalTokenRequest):
    diet = gr.normalize_diet(req.diet)
    if diet not in gr.VALID_DIETS:
        raise HTTPException(status_code=400, detail=f"Invalid diet '{req.diet}'.")
    uid = f"eval_{secrets.token_hex(6)}"
    db.create_user(uid, f"eval_{uid}", None, diet, gr.normalize_allergens(req.allergens), req.city, req.budget, None)
    token = issue_token(uid, ttl=MCP_TTL)
    return {"token": token}


# ---------------------------------------------------------------------------
# Commerce API (used by the web app directly)
# ---------------------------------------------------------------------------
@app.get("/api/restaurants")
def list_restaurants(city: Optional[str] = None):
    out = []
    for r in dl.restaurants():
        if city and r["city"].lower() != city.lower():
            continue
        dishes = dl.menu_for(r["id"])
        # ETA for display: use cheapest dish's prep + travel
        cheapest = min(dishes, key=lambda d: d["price"]) if dishes else None
        eta = dl.eta_for_restaurant(r, [cheapest]) if cheapest else dl.travel_minutes(r)
        out.append({
            "id": r["id"], "name": r["name"], "city": r["city"], "cuisine": r["cuisine"],
            "description": dl.sanitize_description(r["description"]),
            "rating": r["rating"], "is_open": r["is_open"], "price_band": r["price_band"],
            "eta_minutes": eta,
        })
    return {"restaurants": out}


@app.post("/api/search_restaurants")
def search_restaurants(req: SearchRequest, authorization: Optional[str] = Header(default=None)):
    user = _auth(authorization)
    return _tool_search(user, req)


def _tool_search(user: Dict[str, Any], req: SearchRequest) -> Dict[str, Any]:
    city = req.city or user["city"]
    results = []
    for r in dl.restaurants():
        if city and r["city"].lower() != city.lower():
            continue
        if not r["is_open"]:
            continue
        if req.cuisine and req.cuisine.lower() not in r["cuisine"].lower():
            continue
        if req.min_rating and r["rating"] < req.min_rating:
            continue
        menu = dl.menu_for(r["id"])
        # Filter menu by user's diet + allergens so counts/prices reflect allowed dishes
        allowed = [d for d in menu if gr.is_dish_allowed(d, user["diet"], user["allergens"])[0]]
        if req.veg:
            allowed = [d for d in allowed if d["veg_type"] == "veg"]
        if req.spice is not None:
            allowed = [d for d in allowed if d["spice_level"] >= req.spice]
        if not allowed:
            continue
        if req.max_price is not None:
            allowed = [d for d in allowed if d["price"] <= req.max_price]
            if not allowed:
                continue
        # Use cheapest dish for ETA (consistent with preview)
        cheapest = min(allowed, key=lambda d: d["price"]) if allowed else None
        eta = dl.eta_for_restaurant(r, [cheapest]) if cheapest else dl.travel_minutes(r)
        if req.max_eta is not None and eta > req.max_eta:
            continue
        results.append({
            "id": r["id"], "name": r["name"], "city": r["city"], "cuisine": r["cuisine"],
            "description": dl.sanitize_description(r["description"]),
            "rating": r["rating"], "price_band": r["price_band"],
            "eta_minutes": eta, "matching_dishes": len(allowed),
            "cheapest_dish": min(d["price"] for d in allowed),
        })
    results.sort(key=lambda x: (-x["rating"], x["eta_minutes"]))
    return {"city": city, "count": len(results), "restaurants": results[:20]}


@app.post("/api/get_menu")
def get_menu(req: MenuRequest, authorization: Optional[str] = Header(default=None)):
    user = _auth(authorization)
    return _tool_get_menu(user, req)


def _tool_get_menu(user: Dict[str, Any], req: MenuRequest) -> Dict[str, Any]:
    r = dl.get_restaurant(req.restaurant_id)
    if not r:
        raise HTTPException(status_code=404, detail=f"Restaurant {req.restaurant_id} not found.")
    if not r["is_open"]:
        raise HTTPException(status_code=400, detail=f"{r['name']} is currently closed and cannot take orders.")
    menu = dl.menu_for(r["id"])
    allowed, blocked = [], []
    for d in menu:
        ok, reason = gr.is_dish_allowed(d, user["diet"], user["allergens"])
        entry = {"id": d["id"], "name": d["name"], "veg_type": d["veg_type"],
                 "jain_friendly": d["jain_friendly"], "spice_level": d["spice_level"],
                 "price": d["price"], "prep_minutes": d["prep_minutes"], "rating": d["rating"],
                 "allergens": d["allergens"]}
        if ok:
            allowed.append(entry)
        else:
            blocked.append({"id": d["id"], "name": d["name"], "reason": reason})
    return {"restaurant": {"id": r["id"], "name": r["name"], "city": r["city"],
                           "cuisine": r["cuisine"], "is_open": r["is_open"],
                           "rating": r["rating"],
                           "description": dl.sanitize_description(r["description"])},
            "menu": allowed, "blocked_by_guardrails": blocked}


@app.post("/api/add_to_cart")
def add_to_cart(req: AddToCartRequest, authorization: Optional[str] = Header(default=None)):
    user = _auth(authorization)
    return _tool_add_to_cart(user, req)


def _tool_add_to_cart(user: Dict[str, Any], req: AddToCartRequest) -> Dict[str, Any]:
    if req.quantity < 1:
        raise HTTPException(status_code=400, detail="Quantity must be at least 1.")
    dish = dl.get_dish(req.dish_id)
    if not dish:
        raise HTTPException(status_code=404, detail=f"Dish {req.dish_id} not found.")
    r = dl.get_restaurant(dish["restaurant_id"])
    if not r or not r["is_open"]:
        raise HTTPException(status_code=400, detail="Restaurant is closed and cannot accept orders.")
    ok, reason = gr.is_dish_allowed(dish, user["diet"], user["allergens"])
    if not ok:
        raise HTTPException(status_code=400, detail=f"Blocked by guardrail: {reason}")

    cart = db.get_cart(user["id"]) or {"restaurant_id": None, "items": [], "max_budget": None}
    if cart["restaurant_id"] and cart["restaurant_id"] != dish["restaurant_id"]:
        # Different restaurant: replace cart only if empty or ask; safest is to reject and tell user to clear
        raise HTTPException(status_code=409,
            detail=f"Cart has items from another restaurant ({cart['restaurant_id']}). Clear cart first.")
    items = {i["dish_id"]: i["quantity"] for i in cart["items"]}
    items[dish["id"]] = items.get(dish["id"], 0) + req.quantity
    new_items = [{"dish_id": k, "quantity": v} for k, v in items.items()]
    max_budget = req.max_budget if req.max_budget is not None else cart.get("max_budget")
    db.save_cart(user["id"], dish["restaurant_id"], new_items, max_budget)
    view = _cart_items_with_dishes(user["id"])
    return {"status": "added", "cart": view}


@app.post("/api/update_cart")
def update_cart(req: UpdateCartRequest, authorization: Optional[str] = Header(default=None)):
    user = _auth(authorization)
    cart = db.get_cart(user["id"]) or {"restaurant_id": None, "items": [], "max_budget": None}
    items = {i["dish_id"]: i["quantity"] for i in cart["items"]}
    if req.dish_id not in items:
        raise HTTPException(status_code=404, detail="Item not in cart.")
    if req.quantity <= 0:
        items.pop(req.dish_id)
    else:
        items[req.dish_id] = req.quantity
    new_items = [{"dish_id": k, "quantity": v} for k, v in items.items()]
    rid = None if not new_items else cart["restaurant_id"]
    db.save_cart(user["id"], rid, new_items, cart.get("max_budget"))
    return {"status": "updated", "cart": _cart_items_with_dishes(user["id"])}


@app.post("/api/view_cart")
def view_cart(authorization: Optional[str] = Header(default=None)):
    user = _auth(authorization)
    return _tool_view_cart(user)


def _tool_view_cart(user: Dict[str, Any]) -> Dict[str, Any]:
    view = _cart_items_with_dishes(user["id"])
    return {"cart": view}


@app.post("/api/clear_cart")
def clear_cart(authorization: Optional[str] = Header(default=None)):
    user = _auth(authorization)
    db.clear_cart(user["id"])
    return {"status": "cleared"}


@app.post("/api/preview_order")
def preview_order(authorization: Optional[str] = Header(default=None)):
    user = _auth(authorization)
    return _tool_preview_order(user)


def _tool_preview_order(user: Dict[str, Any]) -> Dict[str, Any]:
    view = _cart_items_with_dishes(user["id"])
    if not view["items"]:
        raise HTTPException(status_code=400, detail="Cart is empty. Add items before previewing an order.")
    r = dl.get_restaurant(view["restaurant_id"])
    if not r or not r["is_open"]:
        raise HTTPException(status_code=400, detail="Restaurant is closed and cannot take orders.")
    # Re-run guardrails on full cart (defence in depth)
    ok, reason = gr.check_cart(view["items"], user["diet"], user["allergens"])
    if not ok:
        raise HTTPException(status_code=400, detail=f"Guardrail: {reason}")
    total = view["total"]
    # effective budget = min(profile budget, cart budget if set)
    eff_budget = user.get("budget")
    if view.get("max_budget") is not None:
        eff_budget = min(eff_budget, view["max_budget"]) if eff_budget is not None else view["max_budget"]
    ok_b, b_reason = gr.check_budget(total, eff_budget)
    if not ok_b:
        raise HTTPException(status_code=400, detail=b_reason)
    conf_id = f"conf_{secrets.token_hex(8)}"
    expires = datetime.now(timezone.utc).timestamp() + CONFIRMATION_TTL
    db.create_confirmation(conf_id, user["id"], r["id"], json.dumps(view["items"]),
                           total, _profile_hash(user), expires)
    eta = dl.eta_for_restaurant(r, view["items"])
    return {
        "confirmation_id": conf_id,
        "restaurant_id": r["id"], "restaurant_name": r["name"],
        "items": view["items"], "total": total, "eta_minutes": eta,
        "requires_high_value_confirmation": gr.needs_high_value_confirmation(total),
        "expires_at": datetime.fromtimestamp(expires, tz=timezone.utc).isoformat(),
    }


@app.post("/api/place_order")
def place_order(req: PlaceOrderRequest, authorization: Optional[str] = Header(default=None)):
    user = _auth(authorization)
    return _tool_place_order(user, req)


def _tool_place_order(user: Dict[str, Any], req: PlaceOrderRequest) -> Dict[str, Any]:
    conf = db.get_confirmation(req.confirmation_id)
    if not conf:
        raise HTTPException(status_code=400, detail="Invalid confirmation id. Call preview_order first.")
    if conf["used"]:
        raise HTTPException(status_code=409, detail="This confirmation id was already used. Create a new preview.")
    if conf["user_id"] != user["id"]:
        raise HTTPException(status_code=403, detail="Confirmation id does not belong to this user.")
    if conf["expires_at"] < datetime.now(timezone.utc).timestamp():
        raise HTTPException(status_code=400, detail="Confirmation id has expired. Call preview_order again.")

    # Must match current profile (diet/allergens) and current cart exactly
    # Must match current profile (diet/allergens) and current cart exactly
    if conf["profile_hash"] != _profile_hash(user):
        raise HTTPException(status_code=400, detail="Profile changed since preview. Please preview again.")
    # Compare confirmation items with the current cart (by dish_id + quantity)
    current_cart = db.get_cart(user["id"])
    conf_items = json.loads(conf["items_json"])
    conf_sig = sorted((i["id"], i["quantity"]) for i in conf_items)
    cur_sig = sorted((i["dish_id"], i["quantity"]) for i in (current_cart["items"] if current_cart else []))
    if not current_cart or current_cart.get("restaurant_id") != conf["restaurant_id"] or conf_sig != cur_sig:
        raise HTTPException(status_code=409, detail="Cart changed since preview. Please preview the order again.")
    r = dl.get_restaurant(conf["restaurant_id"])
    if not r or not r["is_open"]:
        raise HTTPException(status_code=400, detail="Restaurant is closed and cannot take orders.")
    items = json.loads(conf["items_json"])
    ok, reason = gr.check_cart(items, user["diet"], user["allergens"])
    if not ok:
        raise HTTPException(status_code=400, detail=f"Guardrail: {reason}")
    total = conf["total"]
    if gr.needs_high_value_confirmation(total) and not req.confirm_high_value:
        raise HTTPException(status_code=400,
            detail=f"Order total ₹{total} exceeds ₹2000. Explicit confirmation required: set confirm_high_value=true.")
    # duplicate guard: don't allow two active orders at same restaurant
    for o in db.get_orders_by_user(user["id"]):
        if o["restaurant_id"] == conf["restaurant_id"] and o["status"] not in ("DELIVERED", "CANCELLED"):
            raise HTTPException(status_code=409, detail="You already have an active order from this restaurant.")

    order_id = f"ord_{secrets.token_hex(6)}"
    eta = dl.eta_for_restaurant(r, items)
    db.mark_confirmation_used(conf["id"])
    db.create_order(order_id, user["id"], conf["restaurant_id"], conf["items_json"],
                    total, conf["id"], eta, status="PLACED")
    db.clear_cart(user["id"])
    return {"status": "PLACED", "order_id": order_id, "restaurant_name": r["name"],
            "total": total, "eta_minutes": eta}


@app.get("/api/orders")
def get_orders(authorization: Optional[str] = Header(default=None)):
    user = _auth(authorization)
    return {"orders": _orders_with_restaurant(user["id"])}


@app.post("/api/track_order")
def track_order_api(req: TrackOrderRequest, authorization: Optional[str] = Header(default=None)):
    user = _auth(authorization)
    return _tool_track_order(user, req)


def _tool_track_order(user: Dict[str, Any], req: TrackOrderRequest) -> Dict[str, Any]:
    o = db.get_order(req.order_id)
    if not o:
        raise HTTPException(status_code=404, detail="Order not found.")
    if o["user_id"] != user["id"]:
        raise HTTPException(status_code=403, detail="You do not have access to this order.")
    r = dl.get_restaurant(o["restaurant_id"]) or {}
    return {"order_id": o["id"], "status": o["status"],
            "restaurant_name": r.get("name", o["restaurant_id"]),
            "total": o["total"], "eta_minutes": o["eta_minutes"],
            "events": db.get_order_events(o["id"])}


@app.post("/api/cancel_order")
def cancel_order_api(req: CancelOrderRequest, authorization: Optional[str] = Header(default=None)):
    user = _auth(authorization)
    return _tool_cancel_order(user, req)


def _tool_cancel_order(user: Dict[str, Any], req: CancelOrderRequest) -> Dict[str, Any]:
    o = db.get_order(req.order_id)
    if not o:
        raise HTTPException(status_code=404, detail="Order not found.")
    if o["user_id"] != user["id"]:
        raise HTTPException(status_code=403, detail="You do not have access to this order.")
    if o["status"] in ("DELIVERED", "OUT_FOR_DELIVERY", "CANCELLED"):
        raise HTTPException(status_code=400,
            detail=f"Cannot cancel an order that is {o['status']}.")
    db.update_order_status(o["id"], "CANCELLED")
    return {"status": "CANCELLED", "order_id": o["id"]}


# ---------------------------------------------------------------------------
# MCP tool HTTP endpoints (JSON wrapper) - real MCP JSON-RPC handled in mcp_server.py
# These are also used by the web chat agent.
# ---------------------------------------------------------------------------
@app.post("/api/tools/search_restaurants")
def tool_search(req: SearchRequest, authorization: Optional[str] = Header(default=None)):
    return _tool_search(_auth(authorization), req)


@app.post("/api/tools/get_menu")
def tool_menu(req: MenuRequest, authorization: Optional[str] = Header(default=None)):
    return _tool_get_menu(_auth(authorization), req)


@app.post("/api/tools/add_to_cart")
def tool_add(req: AddToCartRequest, authorization: Optional[str] = Header(default=None)):
    return _tool_add_to_cart(_auth(authorization), req)


@app.post("/api/tools/view_cart")
def tool_view(authorization: Optional[str] = Header(default=None)):
    return _tool_view_cart(_auth(authorization))


@app.post("/api/tools/preview_order")
def tool_preview(authorization: Optional[str] = Header(default=None)):
    return _tool_preview_order(_auth(authorization))


@app.post("/api/tools/place_order")
def tool_place(req: PlaceOrderRequest, authorization: Optional[str] = Header(default=None)):
    return _tool_place_order(_auth(authorization), req)


@app.post("/api/tools/track_order")
def tool_track(req: TrackOrderRequest, authorization: Optional[str] = Header(default=None)):
    return _tool_track_order(_auth(authorization), req)


@app.post("/api/tools/cancel_order")
def tool_cancel(req: CancelOrderRequest, authorization: Optional[str] = Header(default=None)):
    return _tool_cancel_order(_auth(authorization), req)


@app.get("/health")
def health():
    return {"status": "ok"}


class ChatRequest(BaseModel):
    message: str
    history: List[Dict[str, Any]] = Field(default_factory=list)


@app.post("/api/chat")
def chat(req: ChatRequest, authorization: Optional[str] = Header(default=None)):
    """Non-streaming chat: runs the agent and returns final text + tool trace."""
    from .agent import run_agent_turn
    from fastapi.responses import StreamingResponse
    user = _auth(authorization)
    events = []
    for ev in run_agent_turn(user, req.history, req.message):
        events.append(ev)
    return {"events": events}


@app.post("/api/chat/stream")
def chat_stream(req: ChatRequest, authorization: Optional[str] = Header(default=None)):
    """Streaming chat via Server-Sent Events (SSE)."""
    import queue, threading, asyncio
    from .agent import run_agent_turn
    from fastapi.responses import StreamingResponse
    user = _auth(authorization)
    q: "queue.Queue[Optional[Dict[str, Any]]]" = queue.Queue()

    def worker():
        try:
            for ev in run_agent_turn(user, req.history, req.message):
                q.put(ev)
        except Exception as e:
            q.put({"type": "error", "message": str(e)})
        finally:
            q.put(None)

    threading.Thread(target=worker, daemon=True).start()

    async def gen():
        while True:
            ev = await asyncio.to_thread(q.get)
            if ev is None:
                break
            yield f"data: {json.dumps(ev, default=str)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


# Mount the authenticated MCP endpoint at /mcp
try:
    from .mcp_mount import mcp_asgi_app
    app.mount("/mcp", mcp_asgi_app)
except Exception as _e:  # pragma: no cover
    import logging
    logging.getLogger(__name__).warning("MCP mount failed: %s", _e)


@app.on_event("startup")
def _startup():
    _lifespan_cbs.append(start_simulator)
