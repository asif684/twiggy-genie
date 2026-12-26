"""
Order status simulator. Advances orders PLACED -> ACCEPTED -> PREPARING ->
OUT_FOR_DELIVERY -> DELIVERED on a timer, so the deployed app shows live status
without manual intervention.
"""
import os
import threading
import time
from .database import db

FLOW = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
STEP_SECONDS = int(os.getenv("SIMULATOR_STEP_SECONDS", "20"))
_started = False


def _tick():
    try:
        for o in db.get_active_orders():
            status = o["status"]
            if status not in FLOW:
                continue
            idx = FLOW.index(status)
            if idx + 1 < len(FLOW):
                db.update_order_status(o["id"], FLOW[idx + 1])
    except Exception:
        pass


def _loop():
    while True:
        time.sleep(STEP_SECONDS)
        _tick()


def start_simulator():
    global _started
    if _started or STEP_SECONDS <= 0:
        return
    _started = True
    t = threading.Thread(target=_loop, daemon=True)
    t.start()
