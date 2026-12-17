import os
import time
from datetime import datetime, timedelta
import urllib.request
from groq import APIError, Groq, RateLimitError
from icalendar import Calendar
import pytz
import requests

# ரகசியங்கள்
BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
ICS_URL = os.environ.get("ICS_URL")

# உங்கள் கணக்கில் அனுமதிக்கப்பட்ட 8K TPM மாடல்கள் (Fallback வரிசை)
GROQ_MODELS = [
    "openai/gpt-oss-120b",
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-20b",
]

ai_client = Groq(api_key=GROQ_API_KEY)


def send_telegram_alert(message):
    if not BOT_TOKEN or not CHAT_ID:
        print("❌ ERROR: BOT_TOKEN அல்லது CHAT_ID இல்லை!")
        return

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    chunks = (
        [message[i : i + 4000] for i in range(0, len(message), 4000)]
        if len(message) > 4000
        else [message]
    )

    for msg in chunks:
        payload = {"chat_id": CHAT_ID, "text": msg, "parse_mode": "Markdown"}
        resp = requests.post(url, json=payload)
        # Markdown குறியீடுகளில் பிழை வந்தால் சாதாரண text-ஆக உடனே அனுப்பும்
        if resp.status_code == 400:
            payload.pop("parse_mode", None)
            requests.post(url, json=payload)


def get_events_from_ics():
    if not ICS_URL:
        print("⚠️ ICS Error: ICS_URL environment variable இல்லை.")
        return []

    try:
        ist = pytz.timezone("Asia/Kolkata")
        ics_data = urllib.request.urlopen(ICS_URL, timeout=20).read()
        gcal = Calendar.from_ical(ics_data)

        today = datetime.now(ist).date()
        tomorrow = today + timedelta(days=1)

        events_list = []
        for component in gcal.walk():
            if component.name == "VEVENT":
                dtstart = component.get("dtstart")
                if not dtstart:
                    continue

                event_dt = dtstart.dt
                if isinstance(event_dt, datetime):
                    if event_dt.tzinfo is not None:
                        event_date = event_dt.astimezone(ist).date()
                    else:
                        event_date = event_dt.date()
                else:
                    event_date = event_dt

                if event_date == today or event_date == tomorrow:
                    summary = str(component.get("summary", "Untitled Event")).strip()
                    events_list.append(f"- {event_date} : {summary}")

        return events_list[:30]
    except Exception as e:
        print(f"⚠️ ICS Error: {e}")
        return []


def summarize_events_in_tamil(events):
    if not events:
        return "இன்று அல்லது நாளைக்கு முக்கியமான நிகழ்வுகள் எதுவும் இல்லை."

    events_text = "\n".join(events)[:4000]

    prompt = f"""Act as a Financial Analyst. Here are the upcoming events from my calendar:
{events_text}

Write a short summary in TAMIL for a trader.
- Explain what these specific events mean in simple Tamil. (Do not say there are no events; analyze the ones provided).
- How will they impact the Indian Stock Market (Nifty/Sensex)?
- Use English technical terms in brackets where necessary.
- Use emojis."""

    messages = [
        {"role": "system", "content": "You are a Financial Analyst writing in Tamil."},
        {"role": "user", "content": prompt},
    ]

    for model_name in GROQ_MODELS:
        try:
            chat_completion = ai_client.chat.completions.create(
            messages=messages,
            model=model_name,
            temperature=0.5,
            max_tokens=1800,  # 800-la irunthu 1800-aa maathunga
            )
            content = chat_completion.choices[0].message.content
            if content and content.strip():
                return content.strip()
        except RateLimitError:
            print(f"⚠️ 429 TPM Limit on {model_name}, switching to next model...")
            time.sleep(2)
            continue
        except APIError as e:
            print(f"⚠️ API error on {model_name}: {e}")
            continue
        except Exception as e:
            print(f"⚠️ Unexpected error on {model_name}: {e}")
            continue

    time.sleep(6)
        try:                   
            chat_completion = ai_client.chat.completions.create(
            messages=messages,
            model=model_name,
            temperature=0.5,
            max_tokens=1800,  # 800-la irunthu 1800-aa maathunga
            )
        content = chat_completion.choices[0].message.content
        if content and content.strip():
            return content.strip()
    except Exception as e:
        return f"⚠️ AI எரர்: {e}"

    return "⚠️ AI எரர்: அனைத்து மாடல்களின் TPM வரம்பும் தற்காலிகமாக நிறைந்துள்ளது."


def run_calendar_events():
    print("Fetching Events from ICS...")
    events = get_events_from_ics()

    print(f"Found {len(events)} events for today/tomorrow.")
    summary = summarize_events_in_tamil(events)

    final_msg = f"📅 **வரவிருக்கும் பொருளாதார நிகழ்வுகள்**\n\n{summary}"
    send_telegram_alert(final_msg)
    print("Alert Sent!")


if __name__ == "__main__":
    run_calendar_events()
