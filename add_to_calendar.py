import base64
import datetime
import json
import os
import pickle
import requests
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/calendar"]
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))

# --- Auto-Fetch Filters ---
FF_URLS = [
    "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
    "https://nfs.faireconomy.media/ff_calendar_nextweek.json",
]
FF_COUNTRIES = {"USD", "EUR", "INR"}
FF_IMPACTS = {"High"}
NSE_KEYWORDS = ["BOARD MEETING", "DIVIDEND", "BONUS", "SPLIT", "RESULT", "AGM"]


def get_calendar_service():
    creds = None
    token_b64 = os.environ.get("GCAL_TOKEN")
    if token_b64:
        creds = pickle.loads(base64.b64decode(token_b64))

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            creds_b64 = os.environ.get("GCAL_CREDENTIALS")
            if not creds_b64:
                raise RuntimeError("Missing GCAL_TOKEN and GCAL_CREDENTIALS in environment.")
            creds_data = base64.b64decode(creds_b64).decode("utf-8")
            with open("client_secret.json", "w", encoding="utf-8") as f:
                f.write(creds_data)
            flow = InstalledAppFlow.from_client_secrets_file("client_secret.json", SCOPES)
            creds = flow.run_local_server(port=0)

    return build("calendar", "v3", credentials=creds)


def fetch_world_events():
    """Fetch and filter High-impact USD/EUR/INR events from ForexFactory JSON."""
    events = []
    for url in FF_URLS:
        try:
            resp = requests.get(url, timeout=20)
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            print(f"⚠️ Failed fetching {url}: {e}")
            continue

        for item in data:
            country = (item.get("country") or "").strip().upper()
            impact = (item.get("impact") or "").strip()
            title = (item.get("title") or "").strip()
            raw_date = item.get("date")

            if country not in FF_COUNTRIES or impact not in FF_IMPACTS or not title or not raw_date:
                continue

            dt_ist = datetime.datetime.fromisoformat(raw_date).astimezone(IST)
            forecast = item.get("forecast") or "N/A"
            previous = item.get("previous") or "N/A"

            events.append({
                "title": f"[{country}] {title}",
                "impact": impact,
                "description": f"Source: ForexFactory | Forecast: {forecast} | Previous: {previous}",
                "date": dt_ist.strftime("%Y-%m-%d"),
                "start_iso": dt_ist.isoformat(),
                "end_iso": (dt_ist + datetime.timedelta(minutes=30)).isoformat(),
            })
    return events


def parse_nse_date(date_text: str):
    if not date_text:
        return None
    for fmt in ("%d-%b-%Y", "%d-%B-%Y", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(date_text.strip(), fmt).date()
        except ValueError:
            continue
    return None


def fetch_nse_events(watchlist_symbols=None):
    """Fetch and filter corporate events from NSE Event Calendar API."""
    url = "https://www.nseindia.com/api/event-calendar"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://www.nseindia.com/companies-listing/corporate-filings-event-calendar",
    }
    events = []
    try:
        session = requests.Session()
        session.headers.update(headers)
        session.get("https://www.nseindia.com", timeout=15)
        resp = session.get(url, timeout=20)
        resp.raise_for_status()
        payload = resp.json()
        rows = payload if isinstance(payload, list) else payload.get("data", [])

        for row in rows:
            symbol = (row.get("symbol") or "").strip().upper()
            company = (row.get("company") or row.get("companyName") or "").strip()
            purpose = (row.get("purpose") or "").strip()
            ev_date = parse_nse_date(row.get("date") or row.get("bm_date") or "")

            if not symbol or not ev_date:
                continue
            if watchlist_symbols and symbol not in watchlist_symbols:
                continue
            if NSE_KEYWORDS and not any(kw in purpose.upper() for kw in NSE_KEYWORDS):
                continue

            events.append({
                "title": f"[NSE] {symbol} - {purpose[:50]}",
                "impact": "Medium",
                "description": f"Company: {company} | Purpose: {purpose}",
                "date": ev_date.isoformat(),
            })
    except Exception as e:
        print(f"⚠️ Failed fetching NSE events: {e}")

    return events


def sync_events_json(json_path="events_list.json"):
    """Load existing events_list.json, append new auto-fetched events without duplicates, and save."""
    existing = []
    if os.path.exists(json_path):
        with open(json_path, "r", encoding="utf-8") as f:
            try:
                existing = json.load(f)
            except json.JSONDecodeError:
                existing = []

    fetched = fetch_world_events() + fetch_nse_events(watchlist_symbols=None)

    seen = {(e.get("title"), e.get("date"), e.get("start_iso")) for e in existing}
    added_count = 0

    for item in fetched:
        key = (item.get("title"), item.get("date"), item.get("start_iso"))
        if key not in seen:
            existing.append(item)
            seen.add(key)
            added_count += 1

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(existing, f, indent=2, ensure_ascii=False)

    print(f"📥 Auto-fetch complete. New events added to {json_path}: {added_count} (Total: {len(existing)})")
    return existing


def add_event(service, title, desc, start_date, calendar_id, start_iso=None, end_iso=None):
    if start_iso and end_iso:
        start_time = start_iso
        end_time = end_iso
    else:
        start_time = f"{start_date}T10:00:00+05:30"
        end_time = f"{start_date}T11:00:00+05:30"

    day_min = f"{start_date}T00:00:00+05:30"
    day_max = f"{start_date}T23:59:59+05:30"

    events_result = service.events().list(
        calendarId=calendar_id,
        timeMin=day_min,
        timeMax=day_max,
        q=title,
        singleEvents=True,
    ).execute()

    if events_result.get("items", []):
        print(f"⏭️ Event already exists, skipping: {title} ({start_date})")
        return

    event_body = {
        "summary": title,
        "description": desc,
        "start": {"dateTime": start_time, "timeZone": "Asia/Kolkata"},
        "end": {"dateTime": end_time, "timeZone": "Asia/Kolkata"},
    }
    try:
        service.events().insert(calendarId=calendar_id, body=event_body).execute()
        print(f"✅ Event added: {title} on {start_date}")
    except Exception as e:
        print(f"❌ Error adding {title}: {e}")


def run_adder():
    print("Syncing world & Indian events...")
    events = sync_events_json("events_list.json")

    service = get_calendar_service()
    map_la_calendar_id = "blissshole@gmail.com"

    for e in events:
        desc = f"Impact: {e.get('impact', 'N/A')} - {e.get('description', '')}"
        add_event(
            service=service,
            title=e["title"],
            desc=desc,
            start_date=e["date"],
            calendar_id=map_la_calendar_id,
            start_iso=e.get("start_iso"),
            end_iso=e.get("end_iso"),
        )

    print("Done!")


if __name__ == "__main__":
    run_adder()
