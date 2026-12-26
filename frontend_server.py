#!/usr/bin/env python3
"""
Serves the static frontend and injects the runtime API base URL from env.
Uses only stdlib (no build step, no TypeScript).
"""
import os
import http.server
import socketserver
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

PORT = int(os.environ.get("PORT") or os.getenv("FRONTEND_PORT", "3100"))
API_BASE = os.getenv("API_BASE_URL", f"http://localhost:{os.getenv('BACKEND_PORT', '8000')}")
FRONTEND_DIR = Path(__file__).parent / "frontend"


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(FRONTEND_DIR), **kwargs)

    def log_message(self, fmt, *args):
        pass  # quiet

    def do_GET(self):
        if self.path == "/config.js":
            body = f"window.__API_BASE__ = {API_BASE!r};\n".encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/":
            self.path = "/index.html"
        return super().do_GET()


class ReuseTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def _port_in_use(port: int) -> bool:
    """Windows-friendly busy check: try a plain (no-reuse) bind."""
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("0.0.0.0", port))
        return False
    except OSError:
        return True
    finally:
        s.close()


if __name__ == "__main__":
    import sys
    if _port_in_use(PORT):
        print(f"ERROR: frontend port {PORT} is busy or blocked. "
              f"Set FRONTEND_PORT in .env to a free port and retry.", file=sys.stderr)
        sys.exit(2)
    httpd = ReuseTCPServer(("0.0.0.0", PORT), Handler)
    with httpd:
        print(f"Twiggy Genie frontend on http://localhost:{PORT} (API base: {API_BASE})")
        httpd.serve_forever()
