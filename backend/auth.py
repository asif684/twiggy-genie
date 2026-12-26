"""
Authentication: password hashing, token generation/validation.
Tokens are stored hashed in the DB so a leaked DB does not leak tokens.
"""
import hashlib
import hmac
import os
import secrets
import time
from typing import Optional, Tuple, Dict, Any

from .database import db

TOKEN_TTL = int(os.getenv("TOKEN_EXPIRATION", "86400"))


def hash_password(password: str, salt: Optional[str] = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120000).hex()
    return f"{salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, digest = stored.split("$", 1)
    except ValueError:
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120000).hex()
    return hmac.compare_digest(candidate, digest)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_token(user_id: str, ttl: Optional[int] = None) -> str:
    token = secrets.token_urlsafe(32)
    db.save_token(_hash_token(token), user_id, time.time() + (ttl or TOKEN_TTL))
    return token


def validate_token(token: Optional[str]) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    """Return (user_id, user_dict) or (None, None)."""
    if not token:
        return None, None
    user_id = db.get_token_user(_hash_token(token))
    if not user_id:
        return None, None
    user = db.get_user(user_id)
    if not user:
        return None, None
    return user_id, user


def revoke_token(token: str) -> None:
    db.delete_token(_hash_token(token))
