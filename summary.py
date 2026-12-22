import asyncio
import datetime
import os
import re
import sqlite3
import time
from groq import APIError, Groq, RateLimitError
import pytz
import requests
from telethon import TelegramClient
from telethon.sessions import StringSession
import config

DB_PATH = os.environ.get("NEWS_DB_PATH", "news_database.db")

# உங்கள் கணக்கில் அனுமதிக்கப்பட்ட 8K TPM மாடல்கள் (Fallback வரிசை)
GROQ_MODELS = [
    "openai/gpt-oss-120b",
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-20b",
]

IST = pytz.timezone("Asia/Kolkata")


def setup_db():
    db_dir = os.path.dirname(DB_PATH)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS news
                        (id INTEGER PRIMARY KEY AUTOINCREMENT,
                         headline TEXT NOT NULL,
                         source TEXT,
                         time_added TIMESTAMP NOT NULL)"""
        )
        conn.commit()


def send_telegram_alert(message):
    bot_token = os.environ.get("BOT_TOKEN")
    chat_id = os.environ.get("CHAT_ID")
    if not bot_token or not chat_id:
        print("Telegram Error: BOT_TOKEN or CHAT_ID is missing")
        return

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    chunks = (
        [message[i : i + 4000] for i in range(0, len(message), 4000)]
        if len(message) > 4000
        else [message]
    )

    for msg in chunks:
        try:
            payload = {"chat_id": chat_id, "text": msg, "parse_mode": "Markdown"}
            response = requests.post(url, json=payload, timeout=30)
            if response.status_code == 400:
                payload.pop("parse_mode", None)
                response = requests.post(url, json=payload, timeout=30)
            response.raise_for_status()
        except Exception as exc:
            print("Telegram Error:", exc)


def save_headlines_to_db(items, existing_headlines, now_utc_str):
    inserted_count = 0
    with sqlite3.connect(DB_PATH) as conn:
        for headline, source in items:
            clean_text = " ".join((headline or "").strip().split())[:220]
            if clean_text and clean_text not in existing_headlines:
                conn.execute(
                    "INSERT INTO news (headline, source, time_added) VALUES (?, ?, ?)",
                    (clean_text, str(source or "Unknown"), now_utc_str),
                )
                existing_headlines.add(clean_text)
                inserted_count += 1
        conn.commit()
    return inserted_count


async def fetch_channel_items(hours=12):
    api_id = int(os.environ.get("API_ID", 0))
    api_hash = os.environ.get("API_HASH", "")
    string_session = os.environ.get("STRING_SESSION", "")
    channels = getattr(config, "SOURCE_CHANNELS", [])

    if not api_id or not api_hash or not string_session:
        print("⚠️ Telethon secrets (API_ID, API_HASH, STRING_SESSION) இல்லை.")
        return []

    if not channels:
        print("⚠️ config.py-இல் SOURCE_CHANNELS காலியாக உள்ளது.")
        return []

    client = TelegramClient(StringSession(string_session), api_id, api_hash)
    await client.connect()

    if not await client.is_user_authorized():
        print("❌ ERROR: STRING_SESSION செல்லாதது!")
        await client.disconnect()
        return []

    time_limit_ist = datetime.datetime.now(IST) - datetime.timedelta(hours=hours)

    collected = []
    for channel in channels:
        try:
            messages = await client.get_messages(channel, limit=5)
            for msg in messages:
                if msg.date and msg.date.astimezone(IST) >= time_limit_ist and msg.text:
                    collected.append((msg.text, channel))
        except Exception as exc:
            print(f"❌ {channel} படிக்க முடியவில்லை: {exc}")

    await client.disconnect()
    return collected


def fetch_newsapi_items():
    news_api_key = os.environ.get("NEWS_API_KEY")
    if not news_api_key:
        print("⚠️ NEWS_API_KEY இல்லை, NewsAPI தவிர்க்கப்படுகிறது.")
        return []

    try:
        query = "Indian stock market OR Nifty OR Sensex OR RBI OR SEBI"
        url = (
            "https://newsapi.org/v2/everything"
            f"?q={requests.utils.quote(query)}"
            f"&apiKey={news_api_key}&language=en&pageSize=10&sortBy=publishedAt"
        )
        response = requests.get(url, timeout=20).json()
        if response.get("status") != "ok":
            print(f"⚠️ NewsAPI response: {response.get('message', 'Unknown error')}")
            return []

        collected = []
        for art in response.get("articles", []):
            title = art.get("title") or ""
            src_name = (art.get("source") or {}).get("name") or "NewsAPI"
            if title and "[Removed]" not in title:
                collected.append((title, f"NewsAPI/{src_name}"))
        return collected
    except Exception as exc:
        print(f"⚠️ NewsAPI error: {exc}")
        return []


def collect_all_news(hours=12):
    setup_db()
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    now_utc_str = now_utc.isoformat(" ")

    with sqlite3.connect(DB_PATH) as conn:
        existing_headlines = {
            row[0]
            for row in conn.execute(
                "SELECT headline FROM news WHERE time_added >= ?",
                ((now_utc - datetime.timedelta(hours=24)).isoformat(" "),),
            ).fetchall()
        }

    channel_items = asyncio.run(fetch_channel_items(hours=hours))
    api_items = fetch_newsapi_items()

    added_channels = save_headlines_to_db(channel_items, existing_headlines, now_utc_str)
    added_api = save_headlines_to_db(api_items, existing_headlines, now_utc_str)
    print(
        f"Saved new headlines -> Channels: {added_channels}, NewsAPI: {added_api}."
    )


def get_recent_news():
    setup_db()
    time_limit = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(
        hours=12
    )

    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute(
            "SELECT headline, source FROM news WHERE time_added >= ? ORDER BY time_added DESC",
            (time_limit.isoformat(" "),),
        ).fetchall()

    lines = [f"- {row[0]} (Source: {row[1] or 'Unknown'})" for row in rows[:40]]
    return "\n".join(lines)[:5000]


def clean_ai_output(text):
    """AI output-இல் இருந்து தேவையற்ற prefix/meta வரிகளை நீக்குகிறது."""
    if not text:
        return ""
    lines = []
    for line in text.strip().splitlines():
        low = line.strip().lower()
        # "Groq summary:", "கொடுக்கப்பட்ட செய்தித் தலைப்புகளின் அடிப்படையில்..." போன்ற meta வரிகளை நீக்கு
        if low.startswith("groq summary"):
            continue
        if "கொடுக்கப்பட்ட செய்தித் தலைப்புகளின் அடிப்படையில்" in line:
            continue
        if low.startswith("here is") or low.startswith("இதோ"):
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def summarize_with_ai(news_text):
    if not news_text or not news_text.strip():
        return "😴 கடந்த 12 மணி நேரத்தில் புதிய செய்திகள் எதுவும் இல்லை."

    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        return "❌ AI Error: GROQ_API_KEY is missing"

    client = Groq(api_key=api_key)
    prompt = f"""நீ ஒரு எளிய நிதி செய்தி தொகுப்பாளர். கொடுக்கப்பட்ட செய்தித் தலைப்புகளை மட்டும் பயன்படுத்தி எளிய தமிழில் சுருக்கம் தாருங்கள்.

கண்டிப்பாக பின்பற்ற வேண்டியவை:
1. ஒரே மாதிரியான செய்திகளை (duplicate) நீக்கவும்.
2. செய்திகளைக் கீழ்க்கண்ட பிரிவுகளில் வகைப்படுத்தவும்:
   - 🟢 நல்லது (GOOD)
   - 🟡 சாதாரணம் / கவனம் (MODERATE)
   - 🔴 எச்சரிக்கை (DANGER)
   - 📌 Trade Signals (பொது) — "Stoploss triggered", "Target hit", "CE/PE", "Entry/Exit" போன்ற வர்த்தக சிக்னல்கள். இவை பயனரின் சொந்த trade அல்ல; பொது சேனல் சிக்னல்கள்.
3. ஒவ்வொரு பிரிவிலும் மிகச் சுருக்கமாக (1 அல்லது 2 புள்ளிகளில்) எளிய தமிழில் எழுதவும்.
4. புதிதாக எந்தத் தகவலையும் கற்பனையாகச் சேர்க்க வேண்டாம்.
5. "உங்கள் Trade" என்று எழுத வேண்டாம் — "Trade Signal (பொது)" என்று மட்டும் எழுதவும்.
6. "Groq summary", "கொடுக்கப்பட்ட செய்திகளின் அடிப்படையில்" போன்ற meta விளக்கங்களை எழுத வேண்டாம். நேரடியாக செய்தியைத் தொடங்கவும்.

செய்திகள் பட்டியல்:
{news_text}"""

    messages = [{"role": "user", "content": prompt}]

    for model_name in GROQ_MODELS:
        try:
            result = client.chat.completions.create(
                messages=messages,
                model=model_name,
                temperature=0.3,
                max_tokens=700,
            )
            content = result.choices[0].message.content
            if content and content.strip():
                return clean_ai_output(content)
        except RateLimitError:
            print(f"⚠️ 429 TPM Limit on {model_name}, switching to next model...")
            time.sleep(2)
            continue
        except APIError as exc:
            print(f"⚠️ API Error on {model_name}: {exc}")
            continue
        except Exception as exc:
            print(f"⚠️ Error on {model_name}: {exc}")
            continue

    time.sleep(6)
    try:
        result = client.chat.completions.create(
            messages=messages,
            model=GROQ_MODELS[-1],
            temperature=0.3,
            max_tokens=700,
        )
        content = result.choices[0].message.content
        if content and content.strip():
            return clean_ai_output(content)
    except Exception as exc:
        return f"❌ AI Error: {exc}"

    return "❌ AI Error: அனைத்து மாடல்களின் TPM வரம்பும் தற்காலிகமாக நிறைந்துள்ளது."


def run_summary():
    print("Fetching news from SOURCE_CHANNELS and NewsAPI...")
    collect_all_news(hours=12)

    print("Fetching news from Database...")
    news_text = get_recent_news()

    if not news_text:
        print("No news to summarize.")
        return

    print("AI is Summarizing...")
    summary = summarize_with_ai(news_text)

    if (
        summary
        and not summary.startswith("❌ AI Error")
        and "புதிய செய்திகள் எதுவும் இல்லை" not in summary
    ):
        now_ist = datetime.datetime.now(IST).strftime("%d-%b-%Y %H:%M IST")
        send_telegram_alert(
            f"📰 *செய்தி சுருக்கம் ({now_ist})*\n\n{summary}"
        )
        print("Summary Sent to Telegram!")
    else:
        print(f"Summary not sent: {summary}")


if __name__ == "__main__":
    run_summary()
