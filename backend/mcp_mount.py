"""
ASGI wrapper that authenticates bearer tokens for the MCP endpoint and injects
the user into the request context. Returns 401 JSON on missing/invalid token.
"""
import json
from typing import Any, Dict, Optional

from .auth import validate_token
from .mcp_server import mcp_http_app, set_current_user, reset_current_user


def _get_header(scope, name: bytes) -> Optional[str]:
    for k, v in scope.get("headers", []):
        if k.lower() == name:
            return v.decode("latin-1")
    return None


async def _send_401(send):
    body = json.dumps({"error": "unauthorized", "detail": "Invalid or missing bearer token."}).encode()
    await send({"type": "http.response.start", "status": 401,
                "headers": [(b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


class AuthenticatedMcpApp:
    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await mcp_http_app(scope, receive, send)
        auth = _get_header(scope, b"authorization")
        user = None
        if auth and auth.lower().startswith("bearer "):
            uid, u = validate_token(auth[7:].strip())
            if uid and u:
                user = u
        if not user:
            return await _send_401(send)
        token = set_current_user(user)
        try:
            await mcp_http_app(scope, receive, send)
        finally:
            reset_current_user(token)


mcp_asgi_app = AuthenticatedMcpApp()
