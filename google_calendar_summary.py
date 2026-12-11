import base64
from datetime import datetime, timedelta
import os
import pickle

from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from groq import Groq
import pytz
import requests
import yfinance as yf

# =====================================================================
# 1. அமைப்புகள் & Environment Variables
# =====================================================================
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
CHAT_ID = os.environ.get("CHAT_ID", "").strip()
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
GCAL_TOKEN = os.environ.get("GCAL_TOKEN", "").strip()

SCOPES = ["https://www.googleapis.com/auth/calendar"]
IST = pytz.timezone("Asia/Kolkata")
GROQ_MODEL = "openai/gpt-oss-20b"


# =====================================================================
# 2. Google Calendar இணைப்பு (Headless / GitHub Actions பாதுகாப்பானது)
# =====================================================================
def get_calendar_service():
    if not GCAL_TOKEN:
        raise RuntimeError("GCAL_TOKEN environment variable காணப்படவில்லை.")

    creds = pickle.loads(base64.b64decode(GCAL_TOKEN))

    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())

    if not creds or not creds.valid:
        raise RuntimeError(
            "Google Calendar token காலாவதியாகிவிட்டது அல்லது செல்லாதது. "
            "புதிய GCAL_TOKEN-ஐ GitHub Secrets-ல் புதுப்பிக்கவும்."
        )

    return build("calendar", "v3", credentials=creds)


# =====================================================================
# 3. காலண்டர் நிகழ்வுகளைப் பெறுதல்
# =====================================================================
def get_todays_events(service) -> list[str]:
    try:
        now = datetime.now(IST)
        start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        end_of_day = (now + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        ).isoformat()

        events_result = (
            service.events()
            .list(
                calendarId="primary",
                timeMin=start_of_day,
                timeMax=end_of_day,
                singleEvents=True,
                orderBy="startTime",
            )
            .execute()
        )

        items = events_result.get("items", [])
        formatted_events = []

        for event in items:
            start = event.get("start", {}).get("dateTime") or event.get("start", {}).get("date", "")
            summary = event.get("summary", "No Title").strip()
            desc = event.get("description", "").strip()

            line = f"- {start} | {summary}"
            if desc:
                line += f" | குறிப்பு: {desc}"
            formatted_events.append(line)

        return formatted_events
    except Exception as e:
        print(f"⚠️ Calendar Fetch Error: {e}")
        return []


# =====================================================================
# 4. கடந்த கால சந்தைத் தாக்கக் கணிப்பு (Past Impact via yfinance)
# =====================================================================
def get_market_impact_context(events: list[str], lookback_days: int = 20) -> str:
    if not events:
        return "தரவு இல்லை."

    combined_text = " ".join(events).upper()
    targets = []

    if "[NSE]" in combined_text or "NIFTY" in combined_text or "RBI" in combined_text:
        targets.append(("Nifty 50", "^NSEI"))
    if any(k in combined_text for k in ("[USD]", "FOMC", "FED", "CPI", "S&P")):
        targets.append(("S&P 500", "^GSPC"))
    if not targets:
        targets.append(("Nifty 50", "^NSEI"))

    end_dt = datetime.now(IST).date()
    start_dt = end_dt - timedelta(days=lookback_days * 2)
    notes = []

    for label, ticker in targets:
        try:
            hist = yf.download(
                ticker,
                start=start_dt.isoformat(),
                end=end_dt.isoformat(),
                progress=False,
                auto_adjust=True,
            )
            if hist is None or hist.empty or len(hist) < 5:
                continue

            close_series = hist["Close"].squeeze()
            daily_pct = close_series.pct_change().dropna().tail(lookback_days) * 100

            avg_move = float(daily_pct.mean())
            avg_abs_move = float(daily_pct.abs().mean())
            notes.append(
                f"{label} ({lookback_days}d): சராசரி மாற்றம் {avg_move:+.2f}%, "
                f"சராசரி ஏற்ற/இறக்க வீச்சு ±{avg_abs_move:.2f}%"
            )
        except Exception:
            continue

    return "\n".join(notes) if notes else "சந்தைத் தரவு தற்காலிகமாகக் கிடைக்கவில்லை."


# =====================================================================
# 5. Groq AI மூலம் எளிய & துல்லியமான தமிழ் சுருக்கம்
# =====================================================================
def summarize_events_in_tamil(events: list[str], impact_context: str) -> str:
    if not events:
        return "இன்று உங்கள் காலெண்டரில் நிகழ்வுகள் எதுவும் இல்லை."

    if not GROQ_API_KEY:
        return "⚠️ GROQ_API_KEY அமைக்கப்படவில்லை."

    ai_client = Groq(api_key=GROQ_API_KEY)
    events_text = "\n".join(events)

    prompt = f"""
நீங்கள் ஒரு அனுபவமிக்க Financial Analyst மற்றும் Trader வழிகாட்டி.
கீழே இன்றைய காலெண்டர் நிகழ்வுகளும், தொடர்புடைய சந்தையின் சமீபத்திய நகர்வுத் தரவுகளும் கொடுக்கப்பட்டுள்ளன:

[இன்றைய நிகழ்வுகள்]
{events_text}

[சமீபத்திய சந்தை நகர்வுத் தரவு (Past Volatility Context)]
{impact_context}

இவற்றின் அடிப்படையில் Trader-க்குப் பயன்படும் வகையில் சுருக்கமான, தெளிவான தமிழ் விளக்கம் தரவும்:
1. ஒவ்வொரு நிகழ்வின் அர்த்தத்தையும் எளிய தமிழில் சொல்லவும்.
2. கடந்த கால / சமீபத்திய சந்தை நகர்வு மற்றும் எதிர்கால எதிர்பார்ப்பு (Actual vs Forecast / Volatility / Sentiment) அடிப்படையில் Nifty, Sensex மற்றும் தொடர்புடைய துறைகளில் என்ன தாக்கம் இருக்கலாம் எனக் கூறவும்.
3. தேவையான இடங்களில் ஆங்கிலக் கலைச்சொற்களை அடைப்புக்குறிக்குள் (brackets) தரவும்.
4. அதிக நீளம் இல்லாமல், புள்ளிகளாக (bullet points) தெளிவாக எழுதவும். பொருத்தமான emojis பயன்படுத்தவும்.
"""

    try:
        completion = ai_client.chat.completions.create(
            messages=[
                {
                    "role": "system",
                    "content": "You are a precise, practical Financial Analyst writing clear Tamil market summaries for traders.",
                },
                {"role": "user", "content": prompt},
            ],
            model=GROQ_MODEL,
            temperature=0.4,
            max_tokens=1500,
        )
        return completion.choices[0].message.content.strip()
    except Exception as e:
        return f"⚠️ AI எரர்: {e}"


# =====================================================================
# 6. Telegram Alert அனுப்புதல்
# =====================================================================
def send_telegram_alert(message: str) -> None:
    if not BOT_TOKEN or not CHAT_ID:
        print("⚠️ BOT_TOKEN அல்லது CHAT_ID இல்லை; Telegram alert அனுப்பப்படவில்லை.")
        return

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    chunks = [message[i : i + 4000] for i in range(0, len(message), 4000)] or [message]

    for chunk in chunks:
        payload = {
            "chat_id": CHAT_ID,
            "text": chunk,
            "parse_mode": "Markdown",
        }
        try:
            resp = requests.post(url, json=payload, timeout=15)
            resp.raise_for_status()
        except Exception as e:
            print(f"⚠️ Telegram அனுப்ப முடியவில்லை: {e}")


# =====================================================================
# 7. முக்கிய இயக்கம் (Main Runner)
# =====================================================================
def run_google_calendar_summary() -> None:
    print("Fetching events from Google Calendar...")
    service = get_calendar_service()
    events = get_todays_events(service)

    print(f"Found {len(events)} events today.")
    impact_context = get_market_impact_context(events)
    summary = summarize_events_in_tamil(events, impact_context)

    now_str = datetime.now(IST).strftime("%d %b %Y, %I:%M %p IST")
    final_msg = (
        f"📅 **இன்றைய காலெண்டர் & சந்தைத் தாக்கச் சுருக்கம்**\n"
        f"🕒 {now_str}\n\n"
        f"{summary}"
    )

    send_telegram_alert(final_msg)
    print("Alert Sent!")


if __name__ == "__main__":
    run_google_calendar_summary()
