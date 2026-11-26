"""Add a few sample appointments so the dashboard isn't empty in a demo. Run: python -m app.core.seed"""

from datetime import timedelta

from . import db
from .business import now_pkt
from .booking import new_ref

SAMPLES = [
    ("Fatima Noor", "03211234567", "scaling", "dr-ayesha", 1, "10:30"),
    ("Ahmed Raza", "03334567890", "rct", "dr-bilal", 2, "17:00"),
    ("Zainab Ali", "03451112233", "checkup", "dr-ayesha", 2, "18:30"),
]


def main():
    db.init_db()
    base = now_pkt()
    with db.connect() as c:
        for name, phone, svc, doc, days, time in SAMPLES:
            d = base + timedelta(days=days)
            while d.weekday() == 6:
                d += timedelta(days=1)
            c.execute(
                "INSERT INTO appointments(ref, patient_name, phone, service, doctor_id, date, time, source) VALUES (?,?,?,?,?,?,?, 'front-desk')",
                (new_ref(), name, phone, svc, doc, d.strftime("%Y-%m-%d"), time),
            )
    print("Seeded", len(SAMPLES), "appointments")


if __name__ == "__main__":
    main()
