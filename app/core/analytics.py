"""Analytics for the dashboard (Member C). Read-only queries over messages, appointments and handoffs."""

from . import db

LANG_ORDER = ["ur", "roman_ur", "en", "mixed"]


def _p90(values: list[int]) -> int | None:
    if not values:
        return None
    s = sorted(values)
    return s[min(len(s) - 1, int(round(0.9 * (len(s) - 1))))]


def summary(days: int = 7) -> dict:
    days = max(1, min(int(days), 90))
    since = f"-{days} days"
    with db.connect() as c:
        lang_rows = c.execute(
            """SELECT language, COUNT(*) n FROM messages
               WHERE role='bot' AND language IS NOT NULL AND datetime(at) >= datetime('now', ?)
               GROUP BY language""", (since,)).fetchall()
        intent_rows = c.execute(
            """SELECT intent, COUNT(*) n FROM messages
               WHERE role='bot' AND intent IS NOT NULL AND datetime(at) >= datetime('now', ?)
               GROUP BY intent ORDER BY n DESC""", (since,)).fetchall()
        hour_rows = c.execute(  # stored in UTC; clinic runs on PKT (UTC+5)
            """SELECT CAST(strftime('%H', datetime(at, '+5 hours')) AS INTEGER) h, COUNT(*) n FROM messages
               WHERE role='patient' AND datetime(at) >= datetime('now', ?) GROUP BY h""", (since,)).fetchall()
        channel_rows = c.execute(
            """SELECT channel, COUNT(*) n FROM messages
               WHERE role='patient' AND datetime(at) >= datetime('now', ?) GROUP BY channel""", (since,)).fetchall()
        latencies = [r["latency_ms"] for r in c.execute(
            """SELECT latency_ms FROM messages WHERE role='bot' AND latency_ms IS NOT NULL
               AND datetime(at) >= datetime('now', ?)""", (since,))]
        conv = c.execute(
            """WITH recent AS (
                 SELECT DISTINCT conversation_id FROM messages
                 WHERE role='bot' AND datetime(at) >= datetime('now', ?))
               SELECT COUNT(*) total,
                 SUM(CASE WHEN NOT EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id=r.conversation_id
                                           AND m.role='staff')
                           AND NOT EXISTS (SELECT 1 FROM handoffs h WHERE h.conversation_id=r.conversation_id)
                      THEN 1 ELSE 0 END) by_bot
               FROM recent r""", (since,)).fetchone()
        bookings = c.execute(
            """SELECT
                 SUM(CASE WHEN source='chatbot' THEN 1 ELSE 0 END) by_bot,
                 COUNT(*) total
               FROM appointments WHERE datetime(created_at) >= datetime('now', ?)""", (since,)).fetchone()
        handoffs = c.execute(
            """SELECT urgency, COUNT(*) n FROM handoffs WHERE datetime(created_at) >= datetime('now', ?)
               GROUP BY urgency""", (since,)).fetchall()

    langs = {r["language"]: r["n"] for r in lang_rows}
    hours = {r["h"]: r["n"] for r in hour_rows}
    total_conv = conv["total"] or 0
    return {
        "days": days,
        "conversations": total_conv,
        "resolved_by_bot": conv["by_bot"] or 0,
        "automation_rate": round(100 * (conv["by_bot"] or 0) / total_conv) if total_conv else None,
        "bookings_by_bot": bookings["by_bot"] or 0,
        "bookings_total": bookings["total"] or 0,
        "avg_latency_ms": round(sum(latencies) / len(latencies)) if latencies else None,
        "p90_latency_ms": _p90(latencies),
        "languages": [{"key": k, "n": langs.get(k, 0)} for k in LANG_ORDER if langs.get(k, 0) or k != "mixed"],
        "intents": [{"key": r["intent"], "n": r["n"]} for r in intent_rows],
        "hours": [{"hour": h, "n": hours.get(h, 0)} for h in range(24)],
        "channels": [{"key": r["channel"], "n": r["n"]} for r in channel_rows],
        "handoffs": {r["urgency"]: r["n"] for r in handoffs},
    }
