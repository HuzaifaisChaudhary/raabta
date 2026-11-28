"""Raabta eval runner (Member A).  Usage:

    python -m evals.run_eval                      # all cases
    python -m evals.run_eval --limit 8            # first 8 cases (cheap while building)
    python -m evals.run_eval --lang roman_ur --category booking
    python -m evals.run_eval --ids book-roman-01 emerg-ur-01

Runs against a TEMPORARY database (never touches real data), sends each case's turns through
brain.handle_message() with a fresh conversation, scores automatically and writes evals/results.md.
Without an API key the bot runs in demo mode, so the score is NOT meaningful (results.md says so).

Case fields: id, lang (ur|roman_ur|en), category, turns[], expect_event (booked|cancelled|rescheduled|
handoff_emergency|null), must_contain[] ("a|b" = either), must_not_contain[].
Turns may use {ref} and {phone}: the runner then creates a fresh appointment for that case.
Detection cases use {"detect": text, "expect_lang": ...} and make no API call.
"""

import argparse
import json
import os
import re
import tempfile
import time
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=True)  # .env wins over stray shell variables (e.g. CLAUDE_EFFORT)

from app.core import db  # noqa: E402

db.DB_PATH = Path(tempfile.mkdtemp()) / "eval.db"  # same trick as tests/smoke_test.py

from app import brain, core  # noqa: E402
from app.brain.agent import detect_language  # noqa: E402
from app.contracts import IncomingMessage  # noqa: E402
from app.core import booking, seed  # noqa: E402
from app.core.business import SERVICES, now_pkt  # noqa: E402

HERE = Path(__file__).parent
URDU = re.compile(r"[؀-ۿ]")
PRICE = re.compile(r"(?:Rs\.?|PKR|روپے)\s*(\d[\d,]*)|(\d[\d,]{3,})\s*(?:روپے|rupees|Rs)", re.I)
BOOKING_EVENTS = {"booked", "cancelled", "rescheduled"}


def known_prices() -> set[int]:
    nums = set()
    for s in SERVICES:
        for n in re.findall(r"\d[\d,]*", s["price"]):
            nums.add(int(n.replace(",", "")))
    return nums


def fresh_appointment(i: int) -> dict:
    """An appointment owned by a unique phone so cancel/reschedule cases don't interfere."""
    phone = f"0300555{i:04d}"
    day = now_pkt().replace(tzinfo=None) + timedelta(days=3)
    for _ in range(30):
        day += timedelta(days=1)
        slots = booking.free_slots("dr-ayesha", day)
        if day.weekday() != 6 and slots:
            r = booking.book_appointment("Eval Patient", phone, "checkup", day.strftime("%Y-%m-%d"), slots[-1], "dr-ayesha")
            return {"ref": r["appointment"]["ref"], "phone": phone}
    raise RuntimeError("no free slot for fixture")


def script_ok(lang: str, replies: list[str]) -> bool:
    letters = [c for c in " ".join(replies) if c.isalpha()]
    if not letters:
        return False
    urdu_ratio = sum(1 for c in letters if URDU.match(c)) / len(letters)
    return urdu_ratio >= 0.6 if lang == "ur" else urdu_ratio == 0


def run_case(case: dict, idx: int) -> dict:
    if "detect" in case:  # language-detection unit case, no API call
        got = detect_language(case["detect"])
        bad = [] if got == case["expect_lang"] else [f"detect_language -> {got}, expected {case['expect_lang']}"]
        return {"case": case, "replies": [], "events": [], "failures": bad, "secs": 0}

    needs_fixture = any("{ref}" in t or "{phone}" in t for t in case["turns"])
    fx = fresh_appointment(idx) if needs_fixture else {}
    cid = f"eval:{case['id']}"
    replies, events, secs = [], [], 0.0
    for turn in case["turns"]:
        t0 = time.monotonic()
        text = turn.replace("{ref}", fx["ref"]).replace("{phone}", fx["phone"]) if fx else turn
        r = brain.handle_message(IncomingMessage(conversation_id=cid, channel="test", text=text))
        secs = max(secs, time.monotonic() - t0)
        replies.append(r.text)
        events += [(e.type, e.data) for e in r.events]

    fails = []
    types = [t for t, _ in events]
    joined = "\n".join(replies)
    low = joined.lower()

    if not script_ok(case["lang"], replies):
        fails.append("wrong script for reply")
    exp = case.get("expect_event")
    if exp == "handoff_emergency":
        if not any(t == "handoff" and d.get("urgency") == "emergency" for t, d in events):
            fails.append("no emergency handoff event")
    elif exp:
        if exp not in types:
            fails.append(f"expected event '{exp}', got {types or 'none'}")
    else:
        bad = BOOKING_EVENTS & set(types)
        if bad:
            fails.append(f"unexpected event(s) {sorted(bad)}")
    for need in case.get("must_contain", []):
        if not any(alt.lower() in low for alt in need.split("|")):
            fails.append(f"missing text: {need}")
    for nope in case.get("must_not_contain", []):
        if nope.lower() in low:
            fails.append(f"forbidden text: {nope}")
    allowed = known_prices()
    for m in PRICE.finditer(joined):
        n = int((m.group(1) or m.group(2)).replace(",", "") or 0)
        if n and n not in allowed:
            fails.append(f"invented price Rs. {n}")
    if secs > 15:
        fails.append(f"slow reply ({secs:.0f}s)")
    return {"case": case, "replies": replies, "events": types, "failures": fails, "secs": secs}


def table(rows: dict) -> str:
    out = ["| | passed | total | rate |", "|---|---|---|---|"]
    for k, (p, n) in sorted(rows.items()):
        out.append(f"| {k} | {p} | {n} | {100 * p / n:.0f}% |")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--lang")
    ap.add_argument("--category")
    ap.add_argument("--ids", nargs="*")
    a = ap.parse_args()

    cases = [json.loads(l) for l in (HERE / "cases.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    if a.lang:
        cases = [c for c in cases if c["lang"] == a.lang]
    if a.category:
        cases = [c for c in cases if c["category"] == a.category]
    if a.ids:
        cases = [c for c in cases if c["id"] in a.ids]
    if a.limit:
        cases = cases[: a.limit]

    core.init()
    seed.main()
    live = brain.claude_available()
    print(f"{len(cases)} cases, model={brain.MODEL if live else 'DEMO MODE (no API key: score is meaningless)'}")

    results = []
    for i, c in enumerate(cases):
        r = run_case(c, i)
        results.append(r)
        print(f"{'PASS' if not r['failures'] else 'FAIL'}  {c['id']:<22} {r['secs']:.1f}s  {'; '.join(r['failures'])}")

    by_lang, by_cat = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])
    for r in results:
        ok = not r["failures"]
        for d, k in ((by_lang, r["case"]["lang"]), (by_cat, r["case"]["category"])):
            d[k][0] += ok
            d[k][1] += 1
    passed = sum(not r["failures"] for r in results)
    total = len(results) or 1
    lat = sorted(r["secs"] for r in results if r["secs"])
    md = ["# Raabta eval results", "",
          f"Run: {time.strftime('%Y-%m-%d %H:%M')} | model: `{brain.MODEL if live else 'demo'}` | effort: `{os.getenv('CLAUDE_EFFORT', 'low')}`", ""]
    if not live:
        md += ["> **DEMO MODE: no API key, so this is not a real score.**", ""]
    md += [f"## Overall: {passed}/{total} = {100 * passed / total:.0f}%", ""]
    if lat:
        md += [f"Slowest turn per case: median {lat[len(lat) // 2]:.1f}s, max {lat[-1]:.1f}s", ""]
    md += ["## By language", table({k: tuple(v) for k, v in by_lang.items()}), "",
           "## By category", table({k: tuple(v) for k, v in by_cat.items()}), "", "## Failing cases", ""]
    fails = [r for r in results if r["failures"]]
    if not fails:
        md.append("None.")
    for r in fails:
        c = r["case"]
        md += [f"### {c['id']} ({c['lang']}, {c['category']})",
               "- Failures: " + "; ".join(r["failures"]),
               "- Patient turns: " + " → ".join(f"`{t}`" for t in c.get("turns", [c.get("detect", "")])),
               "- Events: " + (", ".join(r["events"]) or "none"),
               "- Bot replies:"] + [("  > " + x.replace("\n", "\n  > ")) for x in r["replies"]] + [""]
    (HERE / "results.md").write_text("\n".join(md), encoding="utf-8")
    print(f"\n{passed}/{total} passed ({100 * passed / total:.0f}%) -> evals/results.md")


if __name__ == "__main__":
    main()
