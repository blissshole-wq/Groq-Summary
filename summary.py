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

GROQ_MODELS = [
    "openai/gpt-oss-120b",
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-20b",
]

MAX_LATIN_RATIO = 0.35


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


def split_message_smart(text, max_len=3800):
    """Telegram செய்தியை புத்திசாலித்தனமாகப் பிரிக்கவும்: பத்தி → வரி → இடைவெளி → கடைசி வழி"""
    if len(text) <= max_len:
        return [text]
    chunks = []
    remaining = text
    while len(remaining) > max_len:
        chunk = remaining[:max_len]
        pos = chunk.rfind("\n\n")
        if pos > max_len * 0.5:
            pos += 2
        else:
            pos = chunk.rfind("\n")
            if pos > max_len * 0.5:
                pos += 1
            else:
                pos = chunk.rfind(" ")
                if pos > max_len * 0.5:
                    pos += 1
                else:
                    pos = max_len
        chunks.append(remaining[:pos].rstrip())
        remaining = remaining[pos:].lstrip()
    if remaining:
        chunks.append(remaining)
    return chunks


def send_telegram_alert(message):
    bot_token = os.environ.get("BOT_TOKEN")
    chat_id = os.environ.get("CHAT_ID")
    if not bot_token or not chat_id:
        print("Telegram Error: BOT_TOKEN or CHAT_ID is missing")
        return

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    chunks = split_message_smart(message, max_len=3800)

    for i, msg in enumerate(chunks, 1):
        try:
            payload = {"chat_id": chat_id, "text": msg, "parse_mode": "Markdown"}
            response = requests.post(url, json=payload, timeout=30)
            if response.status_code == 400:
                payload.pop("parse_mode", None)
                response = requests.post(url, json=payload, timeout=30)
            response.raise_for_status()
            if len(chunks) > 1:
                print(f"Sent chunk {i}/{len(chunks)} ({len(msg)} chars)")
        except Exception as exc:
            print(f"Telegram Error on chunk {i}/{len(chunks)}: {exc}")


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

    ist = pytz.timezone("Asia/Kolkata")
    time_limit_ist = datetime.datetime.now(ist) - datetime.timedelta(hours=hours)

    collected = []
    for channel in channels:
        try:
            messages = await client.get_messages(channel, limit=5)
            for msg in messages:
                if msg.date and msg.date.astimezone(ist) >= time_limit_ist and msg.text:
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
    print(f"Saved new headlines -> Channels: {added_channels}, NewsAPI: {added_api}.")


def get_recent_news():
    setup_db()
    time_limit = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=12)

    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute(
            "SELECT headline, source FROM news WHERE time_added >= ? ORDER BY time_added DESC",
            (time_limit.isoformat(" "),),
        ).fetchall()

    lines = [f"- {row[0]} (Source: {row[1] or 'Unknown'})" for row in rows[:40]]
    return "\n".join(lines)[:5000]


def latin_ratio(text):
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return 0.0
    latin = sum(1 for ch in letters if ch.isascii())
    return latin / len(letters)


def call_groq_with_fallback(messages, max_tokens=900, temperature=0.4):
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        return None, "❌ AI Error: GROQ_API_KEY is missing"

    client = Groq(api_key=api_key)

    for attempt, model_name in enumerate(GROQ_MODELS):
        try:
            result = client.chat.completions.create(
                messages=messages,
                model=model_name,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            content = result.choices[0].message.content
            if content and content.strip():
                return content.strip(), None
        except RateLimitError:
            wait = min(2 ** attempt, 30)
            print(f"⚠️ 429 TPM Limit on {model_name}, waiting {wait}s...")
            time.sleep(wait)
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
            temperature=temperature,
            max_tokens=max_tokens,
        )
        content = result.choices[0].message.content
        if content and content.strip():
            return content.strip(), None
    except Exception as exc:
        return None, f"❌ AI Error: {exc}"

    return None, "❌ AI Error: அனைத்து மாடல்களின் TPM வரம்பும் தற்காலிகமாக நிறைந்துள்ளது."


def translate_news_to_tamil(news_text):
    """படி 1: ஆங்கிலம்/இந்தி செய்திகளை இயல்பான பேச்சுவழக்கு தமிழாக மொழிபெயர்க்கவும்"""
    prompt = f"""Translate the following news headlines into natural, conversational Tamil.

The headlines may be in English or Hindi. Detect the source language automatically and translate from that language into Tamil.

STRICT LANGUAGE RULES:
- Use natural Tamil clause flow (Subject-Object-Verb). Avoid Hindi-influenced word order.
- Prefer common spoken Tamil words over bookish/literary equivalents.
- Keep common English nouns (Nifty, Sensex, RBI, SEBI) in English only when unavoidable.
- Do NOT add any information that is not in the original headlines.
- Output ONLY the Tamil translation, one headline per line, no explanations.
- If a headline is already in Tamil, keep it as is.
- For company names, keep the English name and add the NSE/BSE symbol in brackets if known (e.g., "Akums Drugs (AKUMS)").

Headlines:
{news_text}"""

    messages = [{"role": "user", "content": prompt}]
    content, error = call_groq_with_fallback(messages, max_tokens=1200, temperature=0.3)
    if error:
        return None, error

    if latin_ratio(content) > MAX_LATIN_RATIO:
        print(f"⚠️ Latin ratio too high ({latin_ratio(content):.2f}), retrying translation...")
        retry_messages = [
            {"role": "user", "content": prompt + "\n\nIMPORTANT: The previous attempt had too much English. Use Tamil script for almost all words."}
        ]
        content2, error2 = call_groq_with_fallback(retry_messages, max_tokens=1200, temperature=0.2)
        if content2 and latin_ratio(content2) <= MAX_LATIN_RATIO:
            return content2, None
        if content2:
            return content2, None

    return content, None


def summarize_tamil_news(tamil_news):
    """படி 2: தமிழ் செய்திகளைச் சுருக்கி, மூன்று பிரிவுகளாக வகைப்படுத்தி, இறுதியில் ஒட்டுமொத்த மறுவரையறை சேர்க்கவும்"""
    prompt = f"""நீ ஒரு எளிய நிதி செய்தி தொகுப்பாளர். கீழே உள்ள தமிழ் செய்திகளை மட்டும் பயன்படுத்தி சுருக்கம் தாருங்கள்.
இந்தச் செய்திகள் ஆங்கிலம் அல்லது இந்தியிலிருந்து தமிழுக்கு மொழிபெயர்க்கப்பட்டவை.

மொழி விதிகள் (மிக முக்கியம்):
- இயல்பான தமிழ் தொடர் அமைப்பைப் பயன்படுத்தவும். இந்தி செல்வாக்கு கொண்ட வாக்கிய அமைப்பைத் தவிர்க்கவும்.
- பொதுவான பேச்சுவழக்கு தமிழ் சொற்களைப் பயன்படுத்தவும், புத்தகத் தமிழ் சொற்களைப் பயன்படுத்த வேண்டாம்.
- தேவையற்ற ஆங்கிலம் கலப்பைத் தவிர்க்கவும். ஆங்கில சொற்கள் தவிர்க்க முடியாதபோது மட்டுமே பயன்படுத்தவும்.
- ஒவ்வொரு வாக்கியமும் குறுகியதாக, பேசுவது போல் இருக்கட்டும்.
- "மகன் நிறுவனம்", "மகள் நிறுவனம்" போன்ற தவறான மொழிபெயர்ப்புகளைப் பயன்படுத்த வேண்டாம். "துணை நிறுவனம்" (subsidiary) என்ற சொல்லைப் பயன்படுத்தவும்.

பணிகள்:
1. ஒரே மாதிரியான செய்திகளை (duplicate) நீக்கவும்.
2. செய்திகளைக் கீழ்க்கண்ட மூன்று பிரிவுகளில் வகைப்படுத்தவும்:
   - 🟢 நல்லது (GOOD)
   - 🟡 சாதாரணம் / கவனம் (MODERATE)
   - 🔴 எச்சரிக்கை (DANGER)
3. ஒவ்வொரு பிரிவிலும் மிகச் சுருக்கமாக (1 அல்லது 2 புள்ளிகளில்) எழுதவும். புதிதாக எந்தத் தகவலையும் கற்பனையாகச் சேர்க்க வேண்டாம்.

முக்கியம்: சுருக்கத்தின் இறுதியில் கட்டாயம் "ஒட்டுமொத்த மறுவரையறை" என்ற தலைப்பில் 2-3 வாக்கியங்கள் எழுதவும். இந்தப் பகுதியில்:
- மேலே உள்ள செய்திகளின் ஒட்டுமொத்த போக்கை எளிய பேச்சுவழக்கு தமிழில் சொல்லவும்.
- எந்தெந்த செய்திகள் முதலீட்டாளர்களுக்கு உண்மையில் முக்கியம், எவை வெறும் சாதாரண அறிவிப்பு என்று தெளிவாகக் குறிப்பிடவும்.
- "இது வெறும் தகவல், வாங்குவதற்கான பரிந்துரை அல்ல" என்று ஒரு வாக்கியம் சேர்க்கவும்.

தமிழ் செய்திகள்:
{tamil_news}"""

    messages = [{"role": "user", "content": prompt}]
    content, error = call_groq_with_fallback(messages, max_tokens=900, temperature=0.4)
    if error:
        return None, error

    if latin_ratio(content) > MAX_LATIN_RATIO:
        print(f"⚠️ Summary Latin ratio too high ({latin_ratio(content):.2f}), retrying...")
        retry_messages = [
            {"role": "user", "content": prompt + "\n\nIMPORTANT: Use Tamil script for almost all words. Avoid English words except unavoidable proper nouns."}
        ]
        content2, error2 = call_groq_with_fallback(retry_messages, max_tokens=900, temperature=0.3)
        if content2:
            return content2, None

    return content, None


def summarize_with_ai(news_text):
    if not news_text or not news_text.strip():
        return "😴 கடந்த 12 மணி நேரத்தில் புதிய செய்திகள் எதுவும் இல்லை."

    print("Step 1: Translating headlines to colloquial Tamil...")
    tamil_news, error = translate_news_to_tamil(news_text)
    if error:
        return error

    print("Step 2: Summarizing Tamil news...")
    summary, error = summarize_tamil_news(tamil_news)
    if error:
        return error

    return summary


def run_summary():
    print("Fetching news from SOURCE_CHANNELS and NewsAPI...")
    collect_all_news(hours=12)

    print("Fetching news from Database...")
    news_text = get_recent_news()

    if not news_text:
        print("No news to summarize.")
        return

    print("AI is Translating and Summarizing...")
    summary = summarize_with_ai(news_text)

    if (
        summary
        and not summary.startswith("❌ AI Error")
        and "புதிய செய்திகள் எதுவும் இல்லை" not in summary
    ):
        send_telegram_alert(f"📰 *செய்தி சுருக்கம் (NEWS SUMMARY)*\n\n{summary}")
        print("Summary Sent to Telegram!")
    else:
        print(f"Summary not sent: {summary}")


if __name__ == "__main__":
    run_summary()
