import hashlib
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup
from icalendar import Calendar, Event

BASE_URL = "https://urnik.ung.si/rapla/calendar"
PARAMS = {
    "user": "admin",
    "allocatable_id": "r603f9b4-b1bf-4623-b6e8-01f784d331f1",
    "pages": "1",
}
TZ = ZoneInfo("Europe/Ljubljana")

# Optional: add lowercase keywords if you only want specific subjects from a shared timetable
# e.g. INCLUDE_KEYWORDS = ["fizika", "matematika", "astrofizika"]
INCLUDE_KEYWORDS = []

DATE_TIME_RE = re.compile(
    r"(?:po|to|sr|če|pe|so|ne)\s+(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{2,4})\s+(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})"
)


def fetch_week(target_date: datetime) -> str:
    query = {
        **PARAMS,
        "day": str(target_date.day),
        "month": str(target_date.month),
        "year": str(target_date.year),
    }
    resp = requests.get(BASE_URL, params=query, timeout=20)
    resp.raise_for_status()
    return resp.text


def parse_events(html: str) -> dict[str, dict]:
    soup = BeautifulSoup(html, "html.parser")
    events = {}

    for block in soup.select("td.week_block"):
        text = "\n".join(line.strip() for line in block.get_text("\n").splitlines() if line.strip())
        match = DATE_TIME_RE.search(text)
        if not match:
            continue

        day, month, year_str, start_str, end_str = match.groups()
        year = int(year_str) + 2000 if len(year_str) == 2 else int(year_str)

        sh, sm = map(int, start_str.split(":"))
        eh, em = map(int, end_str.split(":"))

        dt_start = datetime(year, int(month), int(day), sh, sm, tzinfo=TZ)
        dt_end = datetime(year, int(month), int(day), eh, em, tzinfo=TZ)

        # Extract title from primary link or remaining lines
        link = block.find("a")
        lines = [
            ln for ln in text.splitlines()
            if not DATE_TIME_RE.search(ln)
            and not ln.startswith(("Created at", "Last changed", "Event", "eventname:", "titlenote:", "Color:"))
        ]
        summary = link.get_text(strip=True) if link else (lines[0] if lines else "UNG Class")
        details = " | ".join(lines)

        if INCLUDE_KEYWORDS and not any(k in details.lower() for k in INCLUDE_KEYWORDS):
            continue

        # Try to extract room code (e.g., P1, P9, Ajdovščina, etc.) from tooltip or lines
        location = ""
        tooltip = block.select_one(".tooltip")
        if tooltip:
            for tline in tooltip.get_text("\n").splitlines():
                if "Resources:" in tline:
                    location = tline.split("Resources:", 1)[1].strip()
                    break

        uid_seed = f"{dt_start.isoformat()}-{summary}"
        uid = hashlib.sha256(uid_seed.encode()).hexdigest()[:24] + "@urnik.ung.si"

        events[uid] = {
            "uid": uid,
            "summary": summary,
            "start": dt_start,
            "end": dt_end,
            "location": location,
            "description": details,
        }

    return events


def build_ics(events: dict[str, dict], output_path: str = "urnik.ics") -> None:
    cal = Calendar()
    cal.add("prodid", "-//UNG Rapla Sync//urnik.ung.si//SL")
    cal.add("version", "2.0")
    cal.add("x-wr-calname", "UNG Urnik")
    cal.add("x-wr-timezone", "Europe/Ljubljana")

    now_utc = datetime.now(ZoneInfo("UTC"))
    for item in sorted(events.values(), key=lambda x: x["start"]):
        ev = Event()
        ev.add("uid", item["uid"])
        ev.add("dtstamp", now_utc)
        ev.add("dtstart", item["start"])
        ev.add("dtend", item["end"])
        ev.add("summary", item["summary"])
        if item["location"]:
            ev.add("location", item["location"])
        ev.add("description", item["description"])
        cal.add_component(ev)

    with open(output_path, "wb") as f:
        f.write(cal.to_ical())


if __name__ == "__main__":
    all_events = {}
    start_monday = datetime.now(TZ) - timedelta(days=7)

    # Scan 32 weeks ahead to cover the full academic year
    for week in range(33):
        html = fetch_week(start_monday + timedelta(weeks=week))
        all_events.update(parse_events(html))

    build_ics(all_events)
    print(f"Exported {len(all_events)} events to urnik.ics")
