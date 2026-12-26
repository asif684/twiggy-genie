"""
Main entry point for Twiggy Genie Backend
Run with: python -m backend.main
Or: uvicorn backend.main:app --reload
"""
import os

# Load environment variables
from dotenv import load_dotenv
load_dotenv()

from .app import app

if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("BACKEND_PORT", "8000"))
    uvicorn.run("backend.main:app", host="0.0.0.0", port=port, reload=True)