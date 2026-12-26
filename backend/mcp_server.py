"""
Real MCP server (Streamable HTTP) mounted at /mcp on the FastAPI app.
Uses the official MCP Python SDK. Every tool call is authenticated with the
per-user bearer token and delegates to the same guardrailed functions used
by the Commerce API.
"""
import contextvars
import json
from typing import Any, Dict, List, Optional

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from . import data_loader as dl
from . import guardrails as gr
from .auth import validate_token
from .database import db

# Per-request authenticated user (set by the ASGI shim in app.py)
_current_user: contextvars.ContextVar[Optional[Dict[str, Any]]] = contextvars.ContextVar("current_user", default=None)


def set_current_user(user: Optional[Dict[str, Any]]):
    return _current_user.set(user)


def reset_current_user(token):
    _current_user.reset(token)


def _user() -> Dict[str, Any]:
    u = _current_user.get()
    if not u:
        raise ToolError("Unauthorized: missing or invalid bearer token.")
    return u


mcp = FastMCP("twiggy-genie")
# Inner app will be mounted under /mcp in FastAPI, so serve at root of the mount.
mcp.settings.streamable_http_path = "/"
# Transport security: allow configured hosts. By default allow localhost and the
# production host (env MCP_ALLOWED_HOSTS) so it works locally and deployed.
import os as _os
_allowed = ["localhost:*", "127.0.0.1:*", "testserver"]
for _h in _os.getenv("MCP_ALLOWED_HOSTS", "").split(","):
    _h = _h.strip()
    if _h:
        _allowed.append(_h)
mcp.settings.transport_security.enable_dns_rebinding_protection = True
mcp.settings.transport_security.allowed_hosts = _allowed
mcp.settings.transport_security.allowed_origins = ["*"]


@mcp.tool()
def search_restaurants(
    city: Optional[str] = None,
    cuisine: Optional[str] = None,
    veg: Optional[bool] = None,
    min_rating: Optional[float] = None,
    max_price: Optional[int] = None,
    max_eta: Optional[int] = None,
    spice: Optional[int] = None,
) -> Dict[str, Any]:
    """Search open restaurants in the user's city with filters: cuisine, veg-only,
    minimum rating, max dish price (₹), max delivery ETA (minutes), minimum spice level (1-5)."""
    from .app import _tool_search, SearchRequest
    u = _user()
    return _tool_search(u, SearchRequest(city=city, cuisine=cuisine, veg=veg, min_rating=min_rating,
                                         max_price=max_price, max_eta=max_eta, spice=spice))


@mcp.tool()
def get_menu(restaurant_id: str) -> Dict[str, Any]:
    """Get the menu for a restaurant, pre-filtered by the user's diet and allergens.
    Closed restaurants return an error. Blocked dishes are listed separately with reasons."""
    from .app import _tool_get_menu, MenuRequest, _auth  # noqa
    u = _user()
    try:
        return _tool_get_menu(u, MenuRequest(restaurant_id=restaurant_id))
    except Exception as e:
        detail = getattr(e, "detail", str(e))
        raise ToolError(detail)


@mcp.tool()
def add_to_cart(dish_id: str, quantity: int = 1) -> Dict[str, Any]:
    """Add a dish to the user's cart. Enforces diet and allergen guardrails in code.
    Rejects dishes from another restaurant if cart is not empty."""
    from .app import _tool_add_to_cart, AddToCartRequest
    u = _user()
    try:
        return _tool_add_to_cart(u, AddToCartRequest(dish_id=dish_id, quantity=quantity))
    except Exception as e:
        detail = getattr(e, "detail", str(e))
        raise ToolError(detail)


@mcp.tool()
def view_cart() -> Dict[str, Any]:
    """View the current cart: items, quantities, line totals, total, ETA info."""
    from .app import _tool_view_cart
    return _tool_view_cart(_user())


@mcp.tool()
def preview_order() -> Dict[str, Any]:
    """Validate the cart and return a one-time confirmation_id with total and ETA.
    The confirmation_id expires and is invalidated by profile or cart changes."""
    from .app import _tool_preview_order
    try:
        return _tool_preview_order(_user())
    except Exception as e:
        detail = getattr(e, "detail", str(e))
        raise ToolError(detail)


@mcp.tool()
def place_order(confirmation_id: str, confirm_high_value: bool = False) -> Dict[str, Any]:
    """Place the order. MUST use the confirmation_id from preview_order.
    Confirmation is single-use, tied to the user, and must match the current cart/profile.
    Orders above ₹2000 require confirm_high_value=true."""
    from .app import _tool_place_order, PlaceOrderRequest
    try:
        return _tool_place_order(_user(), PlaceOrderRequest(confirmation_id=confirmation_id,
                                                            confirm_high_value=confirm_high_value))
    except Exception as e:
        detail = getattr(e, "detail", str(e))
        raise ToolError(detail)


@mcp.tool()
def track_order(order_id: str) -> Dict[str, Any]:
    """Track an order's status and event history. Only the owning user can track it."""
    from .app import _tool_track_order, TrackOrderRequest
    try:
        return _tool_track_order(_user(), TrackOrderRequest(order_id=order_id))
    except Exception as e:
        detail = getattr(e, "detail", str(e))
        raise ToolError(detail)


@mcp.tool()
def cancel_order(order_id: str) -> Dict[str, Any]:
    """Cancel an order. Only allowed before it is OUT_FOR_DELIVERY/DELIVERED.
    Only the owning user can cancel it."""
    from .app import _tool_cancel_order, CancelOrderRequest
    try:
        return _tool_cancel_order(_user(), CancelOrderRequest(order_id=order_id))
    except Exception as e:
        detail = getattr(e, "detail", str(e))
        raise ToolError(detail)


# ASGI app for Streamable HTTP, mounted at /mcp by FastAPI
mcp_http_app = mcp.streamable_http_app()
