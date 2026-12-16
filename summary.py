import datetime
import os
import sqlite3
import time
from groq import APIError, Groq, RateLimitError
import requests

DB_PATH = os.environ.get("NEWS_DB_PATH", "news_database.db")

# உங்கள் கணக்கில் அனுமதிக்கப்பட்ட 8K TPM மாடல்கள் (Fallback வரிசை)
GROQ_MODELS = [
    "openai/gpt-oss-120b",
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-20b",
]


def setup_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS news
                        (id INTEGER PRIMARY KEY AUTOINCREMENT,
                         headline TEXT NOT NULL,
                         source TEXT,
                         time_added TIMESTAMP NOT NULL)"""
        )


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


def get_recent_news():
    setup_db()
    time_limit = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(
        hours=12
    )

    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS news
                        (id INTEGER PRIMARY KEY AUTOINCREMENT,
                         headline TEXT NOT NULL,
                         source TEXT,
                         time_added TIMESTAMP NOT NULL)"""
        )
        rows = conn.execute(
            "SELECT headline, source FROM news WHERE time_added >= ? ORDER BY time_added DESC",
            (time_limit.isoformat(" "),),
        ).fetchall()

    lines = [f"- {row[0]} (Source: {row[1] or 'Unknown'})" for row in rows[:40]]
    return "\n".join(lines)[:5000]



def summarize_with_ai(news_text):
    if not news_text or not news_text.strip():
        return "😴 கடந்த 12 மணி நேரத்தில் புதிய செய்திகள் எதுவும் இல்லை."

    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        return "❌ AI Error: GROQ_API_KEY is missing"

    client = Groq(api_key=api_key)
    prompt = f"""நீ ஒரு எளிய நிதி செய்தி தொகுப்பாளர். கொடுக்கப்பட்ட செய்தித் தலைப்புகளை மட்டும் பயன்படுத்தி எளிய தமிழில் சுருக்கம் தாருங்கள்.
1. ஒரே மாதிரியான செய்திகளை (duplicate) நீக்கவும்.
2. செய்திகளைக் கீழ்க்கண்ட மூன்று பிரிவுகளில் வகைப்படுத்தவும்:
   - 🟢 நல்லது (GOOD)
   - 🟡 சாதாரணம் / கவனம் (MODERATE)
   - 🔴 எச்சரிக்கை (DANGER)
3. ஒவ்வொரு பிரிவிலும் மிகச் சுருக்கமாக (1 அல்லது 2 புள்ளிகளில்) எளிய தமிழில் எழுதவும். புதிதாக எந்தத் தகவலையும் கற்பனையாகச் சேர்க்க வேண்டாம்.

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
                return content.strip()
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
            return content.strip()
    except Exception as exc:
        return f"❌ AI Error: {exc}"

    return "❌ AI Error: அனைத்து மாடல்களின் TPM வரம்பும் தற்காலிகமாக நிறைந்துள்ளது."


def run_summary():
    print("Fetching news from Database...")
    news_text = get_recent_news()

    if not news_text:
        print("No news to summarize.")
        return

    print("AI is Summarizing...")
    summary = summarize_with_ai(news_text)

    if summary and not summary.startswith("❌ AI Error") and "புதிய செய்திகள் எதுவும் இல்லை" not in summary:
        send_telegram_alert(f"📰 *செய்தி சுருக்கம் (NEWS SUMMARY)*\n\n{summary}")
        print("Summary Sent to Telegram!")
    else:
        print(f"Summary not sent: {summary}")


if __name__ == "__main__":
    run_summary()
