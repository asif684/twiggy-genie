"""
SQLite persistence layer for Twiggy Genie.
All state (users, tokens, carts, confirmations, orders, events) lives here.
"""
import sqlite3
import os
import time
from typing import Optional, List, Dict, Any

DB_PATH = os.getenv("DB_PATH", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "twiggy.db"))


class Database:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        conn = self._get_conn()
        try:
            c = conn.cursor()
            c.executescript('''
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    username TEXT UNIQUE NOT NULL,
                    password_hash TEXT,
                    diet TEXT NOT NULL DEFAULT 'veg',
                    allergens TEXT NOT NULL DEFAULT '[]',
                    city TEXT NOT NULL DEFAULT 'Bengaluru',
                    budget INTEGER,
                    address TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS tokens (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS carts (
                    user_id TEXT PRIMARY KEY,
                    restaurant_id TEXT,
                    items TEXT NOT NULL DEFAULT '[]',
                    max_budget INTEGER,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS confirmations (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    restaurant_id TEXT NOT NULL,
                    items_json TEXT NOT NULL,
                    total INTEGER NOT NULL,
                    profile_hash TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    used INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS orders (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    restaurant_id TEXT NOT NULL,
                    items_json TEXT NOT NULL,
                    total INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'PLACED',
                    confirmation_id TEXT,
                    eta_minutes INTEGER,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    delivered_at TEXT
                );

                CREATE TABLE IF NOT EXISTS order_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    order_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE INDEX IF NOT EXISTS idx_tokens_user ON tokens(user_id);
                CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id);
                CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);
                CREATE INDEX IF NOT EXISTS idx_orders_conf ON orders(confirmation_id);
                CREATE INDEX IF NOT EXISTS idx_events_order ON order_events(order_id);
            ''')
            conn.commit()
        finally:
            conn.close()

    # ---------- users ----------
    def create_user(self, user_id: str, username: str, password_hash: Optional[str],
                    diet: str, allergens: List[str], city: str,
                    budget: Optional[int], address: Optional[str]) -> None:
        import json
        conn = self._get_conn()
        try:
            conn.execute(
                '''INSERT INTO users (id, username, password_hash, diet, allergens, city, budget, address)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                (user_id, username, password_hash, diet, json.dumps(allergens), city, budget, address))
            conn.commit()
        finally:
            conn.close()

    def get_user(self, user_id: str) -> Optional[Dict[str, Any]]:
        import json
        conn = self._get_conn()
        try:
            row = conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d['allergens'] = json.loads(d['allergens'] or '[]')
            return d
        finally:
            conn.close()

    def get_user_by_username(self, username: str) -> Optional[Dict[str, Any]]:
        import json
        conn = self._get_conn()
        try:
            row = conn.execute('SELECT * FROM users WHERE lower(username) = lower(?)', (username,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d['allergens'] = json.loads(d['allergens'] or '[]')
            return d
        finally:
            conn.close()

    def update_user_profile(self, user_id: str, diet: str, allergens: List[str], city: str,
                            budget: Optional[int], address: Optional[str]) -> None:
        import json
        conn = self._get_conn()
        try:
            conn.execute(
                '''UPDATE users SET diet = ?, allergens = ?, city = ?, budget = ?, address = ?
                   WHERE id = ?''',
                (diet, json.dumps(allergens), city, budget, address, user_id))
            conn.commit()
        finally:
            conn.close()

    # ---------- tokens ----------
    def save_token(self, token_hash: str, user_id: str, expires_at: float) -> None:
        conn = self._get_conn()
        try:
            conn.execute('INSERT OR REPLACE INTO tokens (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)',
                         (token_hash, user_id, time.time(), expires_at))
            conn.commit()
        finally:
            conn.close()

    def get_token_user(self, token_hash: str) -> Optional[str]:
        conn = self._get_conn()
        try:
            row = conn.execute('SELECT user_id, expires_at FROM tokens WHERE token_hash = ?', (token_hash,)).fetchone()
            if not row:
                return None
            if row['expires_at'] < time.time():
                conn.execute('DELETE FROM tokens WHERE token_hash = ?', (token_hash,))
                conn.commit()
                return None
            return row['user_id']
        finally:
            conn.close()

    def delete_token(self, token_hash: str) -> None:
        conn = self._get_conn()
        try:
            conn.execute('DELETE FROM tokens WHERE token_hash = ?', (token_hash,))
            conn.commit()
        finally:
            conn.close()

    # ---------- carts ----------
    def get_cart(self, user_id: str) -> Optional[Dict[str, Any]]:
        import json
        conn = self._get_conn()
        try:
            row = conn.execute('SELECT * FROM carts WHERE user_id = ?', (user_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d['items'] = json.loads(d['items'] or '[]')
            return d
        finally:
            conn.close()

    def save_cart(self, user_id: str, restaurant_id: Optional[str], items: List[Dict[str, Any]],
                  max_budget: Optional[int] = None) -> None:
        import json
        conn = self._get_conn()
        try:
            conn.execute(
                '''INSERT INTO carts (user_id, restaurant_id, items, max_budget, updated_at)
                   VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                   ON CONFLICT(user_id) DO UPDATE SET restaurant_id=excluded.restaurant_id,
                     items=excluded.items, max_budget=excluded.max_budget, updated_at=CURRENT_TIMESTAMP''',
                (user_id, restaurant_id, json.dumps(items), max_budget))
            conn.commit()
        finally:
            conn.close()

    def clear_cart(self, user_id: str) -> None:
        conn = self._get_conn()
        try:
            conn.execute('DELETE FROM carts WHERE user_id = ?', (user_id,))
            conn.commit()
        finally:
            conn.close()

    # ---------- confirmations ----------
    def create_confirmation(self, conf_id: str, user_id: str, restaurant_id: str,
                            items_json: str, total: int, profile_hash: str, expires_at: float) -> None:
        conn = self._get_conn()
        try:
            conn.execute(
                '''INSERT INTO confirmations (id, user_id, restaurant_id, items_json, total, profile_hash, expires_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)''',
                (conf_id, user_id, restaurant_id, items_json, total, profile_hash, expires_at))
            conn.commit()
        finally:
            conn.close()

    def get_confirmation(self, conf_id: str) -> Optional[Dict[str, Any]]:
        conn = self._get_conn()
        try:
            row = conn.execute('SELECT * FROM confirmations WHERE id = ?', (conf_id,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def mark_confirmation_used(self, conf_id: str) -> None:
        conn = self._get_conn()
        try:
            conn.execute('UPDATE confirmations SET used = 1 WHERE id = ?', (conf_id,))
            conn.commit()
        finally:
            conn.close()

    # ---------- orders ----------
    def create_order(self, order_id: str, user_id: str, restaurant_id: str, items_json: str,
                     total: int, confirmation_id: str, eta_minutes: int, status: str = 'PLACED') -> None:
        conn = self._get_conn()
        try:
            conn.execute(
                '''INSERT INTO orders (id, user_id, restaurant_id, items_json, total, status,
                   confirmation_id, eta_minutes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                (order_id, user_id, restaurant_id, items_json, total, status,
                 confirmation_id, eta_minutes))
            conn.execute('INSERT INTO order_events (order_id, status) VALUES (?, ?)', (order_id, status))
            conn.commit()
        finally:
            conn.close()

    def get_order(self, order_id: str) -> Optional[Dict[str, Any]]:
        conn = self._get_conn()
        try:
            row = conn.execute('SELECT * FROM orders WHERE id = ?', (order_id,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def get_order_by_confirmation(self, confirmation_id: str) -> Optional[Dict[str, Any]]:
        conn = self._get_conn()
        try:
            row = conn.execute('SELECT * FROM orders WHERE confirmation_id = ?', (confirmation_id,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def get_orders_by_user(self, user_id: str) -> List[Dict[str, Any]]:
        conn = self._get_conn()
        try:
            rows = conn.execute('SELECT * FROM orders WHERE user_id = ? ORDER BY created_at DESC', (user_id,)).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def get_active_orders(self) -> List[Dict[str, Any]]:
        conn = self._get_conn()
        try:
            rows = conn.execute("SELECT * FROM orders WHERE status NOT IN ('DELIVERED','CANCELLED')").fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def update_order_status(self, order_id: str, status: str) -> bool:
        conn = self._get_conn()
        try:
            cur = conn.execute('UPDATE orders SET status = ? WHERE id = ?', (status, order_id))
            conn.execute('INSERT INTO order_events (order_id, status) VALUES (?, ?)', (order_id, status))
            if status == 'DELIVERED':
                conn.execute("UPDATE orders SET delivered_at = CURRENT_TIMESTAMP WHERE id = ?", (order_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()

    def get_order_events(self, order_id: str) -> List[Dict[str, Any]]:
        conn = self._get_conn()
        try:
            rows = conn.execute('SELECT status, created_at FROM order_events WHERE order_id = ? ORDER BY id', (order_id,)).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


db = Database()
