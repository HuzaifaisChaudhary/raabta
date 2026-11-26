"""CORE — Member C (platform: data, booking engine, dashboard API, analytics).

Public API (other modules may import only these):
    init()                                   create DB tables
    get_business(business_id) -> dict        business profile + knowledge text
    booking.*                                check_availability, book_appointment, find_appointments,
                                             cancel_appointment, reschedule_appointment, escalate_to_human,
                                             BookingError
    store.ensure_conversation / store_message / get_messages / is_human_active / set_human_active / publish
    router                                   FastAPI router (dashboard API + /ws/admin)
"""

from . import booking, db, store
from .admin_api import router
from .business import get_business, now_pkt


def init() -> None:
    db.init_db()


__all__ = ["booking", "store", "router", "get_business", "now_pkt", "init", "db"]
