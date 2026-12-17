import datetime
import os
import sqlite3
import time
import urllib.request
from groq import APIError, Groq, RateLimitError
from icalendar import Calendar
import pytz
import requests

BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
ICS_URL = os.environ.get("ICS_URL")
NEWS_API_KEY = os.environ.get("NEWS_API_KEY")
DB_PATH = os.environ.get("NEWS_DB_PATH", "news_database.db")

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
        resp = requests.post(url, json=payload, timeout=20)
        if resp.status_code == 400:
            payload.pop("parse_mode", None)
            requests.post(url, json=payload, timeout=20)


def get_events_from_ics():
    if not ICS_URL:
        print("⚠️ ICS_URL இல்லை.")
        return []

    try:
        ist = pytz.timezone("Asia/Kolkata")
        ics_data = urllib.request.urlopen(ICS_URL, timeout=20).read()
        gcal = Calendar.from_ical(ics_data)

        today = datetime.datetime.now(ist).date()
        tomorrow = today + datetime.timedelta(days=1)

        events = []
        for component in gcal.walk():
            if component.name == "VEVENT":
                dtstart = component.get("dtstart")
                if not dtstart:
                    continue
                event_dt = dtstart.dt
                if isinstance(event_dt, datetime.datetime):
                    event_date = (
                        event_dt.astimezone(ist).date()
                        if event_dt.tzinfo
                        else event_dt.date()
                    )
                else:
                    event_date = event_dt

                if event_date in (today, tomorrow):
                    summary = str(component.get("summary", "Untitled Event")).strip()
                    events.append(f"- {event_date} : {summary}")

        return events[:25]
    except Exception as e:
        print(f"⚠️ ICS Error: {e}")
        return []


def get_news_context():
    lines = []

    # 1. உள்ளூர் SQLite DB செய்திகள் (இருந்தால்)
    try:
        if os.path.exists(DB_PATH):
            time_limit = (
                datetime.datetime.now(datetime.timezone.utc)
                - datetime.timedelta(hours=12)
            ).isoformat(" ")
            with sqlite3.connect(DB_PATH) as conn:
                rows = conn.execute(
                    "SELECT headline, source FROM news WHERE time_added >= ? ORDER BY time_added DESC LIMIT 15",
                    (time_limit,),
                ).fetchall()
            lines.extend(
                [f"- {r[0]} ({r[1] or 'DB'})" for r in rows if r and r[0]]
            )
    except Exception as e:
        print(f"⚠️ DB Read Warning: {e}")

    # 2. NewsAPI செய்திகள் (NEWS_API_KEY இருந்தால்)
    if NEWS_API_KEY:
        try:
            query = "Indian stock market OR Nifty OR Sensex OR RBI OR Fed OR inflation"
            url = (
                "https://newsapi.org/v2/everything"
                f"?q={requests.utils.quote(query)}"
                f"&apiKey={NEWS_API_KEY}&language=en&pageSize=8&sortBy=publishedAt"
            )
            resp = requests.get(url, timeout=20).json()
            if resp.get("status") == "ok":
                for art in resp.get("articles", []):
                    title = art.get("title") or ""
                    if title and "[Removed]" not in title:
                        lines.append(f"- {title} (NewsAPI)")
        except Exception as e:
            print(f"⚠️ NewsAPI Warning: {e}")

    return "\n".join(lines[:20])[:3000]


def deep_analyse_in_tamil(events, news_text):
    if not events and not news_text:
        return "இன்று/நாளைக்கு முக்கியமான நிகழ்வுகளோ புதிய செய்திகளோ இல்லை."

    events_block = "\n".join(events) if events else "No calendar events found."
    news_block = news_text if news_text else "No recent news headlines found."

    prompt = f"""Act as a Senior Indian Stock Market Analyst & Volatility Strategist.
Analyze the upcoming Calendar Events together with the latest News Summary.

UPCOMING CALENDAR EVENTS:
{events_block}

RECENT NEWS HEADLINES:
{news_block}

Write a clear, concise deep analysis in TAMIL using simple bullet points (NO tables, complete every sentence):

1. **முக்கிய நிகழ்வுகள் & சந்தை உணர்வு (Key Events & Market Mood):**
   - நிகழ்வுகளையும் செய்திகளையும் இணைத்து 2-3 வரிகளில் விளக்கவும்.

2. **நிகழ்வுக்கு முன் / பின் Volatility (Pre & Post-Event Volatility):**
   - **முன் (Pre-Event):** வர்த்தகர்கள் எப்படி நிலைப்பாடு (positioning/IV) எடுப்பார்கள்?
   - **பின் (Post-Event):** முடிவு எதிர்பார்த்ததை விட நன்றாக/மோசமாக வந்தால் Nifty, Bank Nifty, Sensex-இல் எப்படிப்பட்ட திடீர் நகர்வு (spike/whipsaw) வரும்?

3. **கவனிக்க வேண்டிய Sectors / Risk:**
   - எந்தத் துறைகள் (IT, Banking, Auto, Metals போன்றவை) அதிகம் பாதிக்கப்படும்?

4. **🎯 BOTTOM LINE / இறுதி முடிவு (Conclusion):**
   - ஒட்டுமொத்த சந்தை நிலை என்ன? (**Risk-On / Risk-Off / Wait & Watch**)
   - Intraday/Swing trader-க்கான 1-2 வரி எளிய செயல்முறை குறிப்பு (stop-loss/position sizing எச்சரிக்கையுடன்).

Use English technical terms in brackets where needed."""

    messages = [
        {
            "role": "system",
            "content": "You are a Senior Financial Analyst writing concise, complete Tamil reports for traders.",
        },
        {"role": "user", "content": prompt},
    ]

    for model_name in GROQ_MODELS:
        try:
            chat_completion = ai_client.chat.completions.create(
                messages=messages,
                model=model_name,
                temperature=0.4,
                max_tokens=1800,
            )
            content = chat_completion.choices[0].message.content
            if content and content.strip():
                return content.strip()
        except RateLimitError:
            print(f"⚠️ 429 TPM Limit on {model_name}, switching...")
            time.sleep(2)
            continue
        except APIError as e:
            print(f"⚠️ API error on {model_name}: {e}")
            continue
        except Exception as e:
            print(f"⚠️ Error on {model_name}: {e}")
            continue

    time.sleep(6)
    try:
        chat_completion = ai_client.chat.completions.create(
            messages=messages,
            model=GROQ_MODELS[-1],
            temperature=0.4,
            max_tokens=1800,
        )
        content = chat_completion.choices[0].message.content
        if content and content.strip():
            return content.strip()
    except Exception as e:
        return f"⚠️ AI எரர்: {e}"

    return "⚠️ AI எரர்: அனைத்து மாடல்களின் TPM வரம்பும் தற்காலிகமாக நிறைந்துள்ளது."


def run_deep_calendar_analysis():
    print("Fetching Events from ICS...")
    events = get_events_from_ics()
    print(f"Found {len(events)} events.")

    print("Fetching News context (DB + NewsAPI)...")
    news_text = get_news_context()

    print("Running Groq Deep Volatility Analysis...")
    analysis = deep_analyse_in_tamil(events, news_text)

    final_msg = f"📊 *CALENDAR + NEWS: VOLATILITY & BOTTOM LINE*\n\n{analysis}"
    send_telegram_alert(final_msg)
    print("Deep Analysis Alert Sent!")


if __name__ == "__main__":
    run_deep_calendar_analysis()
