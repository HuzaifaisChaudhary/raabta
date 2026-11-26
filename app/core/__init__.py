"""CORE — Member C (platform: data, booking engine, dashboard API, analytics).

Public API (other modules may import only these):
    init()                                   create DB tables
    get_business(business_id) -> dict        business profile + knowledge text
    booking.*                                check_availability, book_appointment, find_appointments,
                                             cancel_appointment, reschedule_appointment, escalate_to_human,
                                             confirm_appointment (A), appointments_needing_reminder +
                                             mark_reminder_sent (B), BookingError
    store.ensure_conversation / store_message / get_messages / is_human_active / set_human_active / publish
    documents.list_documents() / get_document()   clinic documents uploaded by staff (for the brain's RAG)
    routers                                  FastAPI routers (dashboard API, login, /ws/admin)
"""

from . import booking, db, documents, store
from .admin_api import public, router
from .business import get_business, now_pkt

routers = [public, router]


def init() -> None:
    db.init_db()


__all__ = ["booking", "store", "documents", "routers", "router", "get_business", "now_pkt", "init", "db"]
