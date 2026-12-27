#!/usr/bin/env python3
"""
Twiggy Genie - Main entry point for the backend server
Run with: python main.py

This starts both the FastAPI backend server and prepares for MCP connections.
"""
import os
import sys
import uvicorn
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Get port from environment: prefer host-provided PORT, then BACKEND_PORT
PORT = int(os.environ.get("PORT") or os.getenv("BACKEND_PORT", "8000"))

if __name__ == "__main__":
    print(f"Starting Twiggy Genie Backend on port {PORT}...")
    print(f"Health check: http://localhost:{PORT}/health")
    print(f"MCP endpoint: http://localhost:{PORT}/mcp")
    print(f"Eval token API: http://localhost:{PORT}/api/eval/token")

    uvicorn.run(
        "backend.app:app",
        host="0.0.0.0",
        port=PORT,
        reload=True,
        log_level="info"
    )