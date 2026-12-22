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
    if not text:
        return ""
    # Remove leading "Groq summary:" (with or without colon/newline)
    text = re.sub(r"^\s*Groq\s*summary\s*:?\s*", "", text, flags=re.IGNORECASE)
    lines = []
    for line in text.strip().splitlines():
        stripped = line.strip()
        low = stripped.lower()
        if low.startswith("groq summary"):
            continue
        if "கொடுக்கப்பட்ட செய்தித் தலைப்புகளின் அடிப்படையில்" in line:
            continue
        if low.startswith("here is") or low.startswith("இதோ"):
            continue
        # Normalize bullet: if line is content (not header/emoji) and doesn't start with "*", add "* "
        if stripped and not stripped.startswith(("*", "🟢", "🟡", "🔴", "📌", "📰", "#")):
            line = "* " + stripped
        lines.append(line)
    return "\n".join(lines).strip()
def summarize_with_ai(news_text):
    if not news_text or not news_text.strip():
        return "😴 கடந்த 12 மணி நேரத்தில் புதிய செய்திகள் எதுவும் இல்லை."

    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        return "❌ AI Error: GROQ_API_KEY is missing"

    client = Groq(api_key=api_key)
    prompt = f"""நீ ஒரு நிதி செய்தி தொகுப்பாளர். கீழே உள்ள செய்தித் தலைப்புகளை மட்டும் வைத்து, **பேச்சு வழக்கு எளிய தமிழில்** சுருக்கம் தர வேண்டும்.

கண்டிப்பாக பின்பற்ற வேண்டியவை:

1. **மொழி நடை**: பேச்சுத் தமிழ் (spoken Tamil). அதிகாரப்பூர்வ/இலக்கியத் தமிழ் வேண்டாம்.
   - ✅ சரி: "CanFinHomes ₹8.5/பங்கு இடைக்கால டிவிடென்ட் அறிவித்திருக்கு."
   - ❌ தவறு: "CanFinHomes FY26-27-க்கு ஒருங்கிணைந்த பங்கீடு ₹8.5/பங்கு என அறிவித்துள்ளது."
   - ✅ சரி: "Ratnaveer Precision சொன்னது: எங்க கம்பெனியில எந்த அதிகாரியும் தேடல்/சோதனை நடத்தல."
   - ❌ தவறு: "Ratnaveer Precision நிறுவனத்தின் வளாகங்களில் எந்தொரு அதிகாரியும் தேடல் அல்லது சோதனை நடத்தவில்லை என்று தெளிவுபடுத்தியுள்ளது."

2. **வாக்கிய அமைப்பு**: குறுகிய வாக்கியங்கள், 10-15 சொற்களுக்கு மேல் இல்லாமல். ஒரு செய்தி = ஒரு வரி.

3. **தொழில்நுட்பச் சொற்கள்**: ஆங்கிலத்திலேயே விடுங்கள் (Stoploss, Target, Entry, CE, PE, IPO, Dividend, Breakdown, Free fall). அவற்றை தமிழில் மொழிபெயர்க்க வேண்டாம்.
   - ❌ தவறு: "ஒருங்கிணைந்த பங்கீடு"
   - ✅ சரி: "இடைக்கால Dividend"

4. **"அனுபவப்படுவதாக", "தெரிவிக்கப்பட்டுள்ளது", "கையொப்பமிட்டுள்ளது", "மீண்டும் உறுதிப்படுத்தியுள்ளது"** போன்ற இலக்கியச் சொற்களை பயன்படுத்த வேண்டாம். அவற்றுக்கு பதிலாக:
   - "சொல்லுது", "அறிவித்திருக்கு", "செய்திருக்கு", "உள்ளது", "ஆகியுள்ளது" — ஆனால் இவற்றையும் எளிமையாக: "ஆகிடுச்சு", "இருக்கு", "சொன்னாங்க".

5. **பிரிவுகள்**:
   - 🟢 நல்லது (GOOD)
   - 🟡 கவனம் (MODERATE)
   - 🔴 எச்சரிக்கை (DANGER)
   - 📌 Trade Signals (பொது) — Stoploss, Entry, Target, CE/PE போன்றவை. இவை உங்கள் சொந்த trade அல்ல, பொது சேனல் சிக்னல்கள்.

6. **Meta விளக்கங்கள் வேண்டாம்**: "Groq summary", "கொடுக்கப்பட்ட செய்திகளின் அடிப்படையில்" போன்றவை எழுத வேண்டாம். நேரடியாக செய்தியைத் தொடங்கவும்.

7. **ஒரே செய்தி இரண்டு முறை வரக் கூடாது**. Duplicate நீக்கவும்.

8. **கற்பனை செய்தி வேண்டாம்** — கொடுக்கப்பட்ட தலைப்புகளில் உள்ளதை மட்டும் சொல்லவும்.

9. Trade Signals section-இல் ஒரு சிக்னலைப் பற்றிய அனைத்து details-ஐயும் (Symbol, Expiry, Stoploss, Entry, Target, Source) ஒரே bullet-ஆகக் கொடுக்கவும். தனித்தனி bullet-ஆகப் பிரிக்க வேண்டாம்.

10. Stoploss trigger ஆனதும் Target என்று ஒரே சிக்னலில் contradiction இருந்தால், "SL hit ஆனது; Target 39/52 (reached ஆகல)" என்று தெளிவாக்கவும்.

11. "Groq summary:" என்ற prefix எழுத வேண்டாம்.

13. Category logic consistent ஆக இருக்க வேண்டும்:
    - 🟢 GOOD: நிறுவனத்தின் நல்ல செய்தி (dividend, credit rating reaffirm, IPO allotment, business expansion, order win)
    - 🟡 MODERATE: நடுநிலை/கவனம் (business sale, M&A, talks, market gap, neutral update)
    - 🔴 DANGER: எச்சரிக்கை (market fall, breakdown, free fall, security warning, trap, regulatory action, insider selling)

14. "expiry-ல enjoy பண்ணுங்க", "கவனமா இருங்க" போன்ற ஆலோசனை/உணர்ச்சி வார்த்தைகளைச் சேர்க்க வேண்டாம் — செய்தியை மட்டும் சொல்லவும்.

15. Source headline-ல் இல்லாத எந்தத் தகவலையும் (எ.கா. "Gold buying-ல trap") சேர்க்க வேண்டாம். Source-ல் இருந்தால் மட்டுமே சேர்க்கவும்.

16. Bullet format: ஒவ்வொரு செய்தியும் "* " என்று தொடங்க வேண்டும் (Markdown bold-க்கு).

17. Trade Signals-ல் Source-ல் கொடுக்கப்பட்ட அனைத்து details-ஐயும் (Entry, SL, Target, Expiry, Source name) சேர்க்கவும். Source-ல் இல்லாததைச் சேர்க்க வேண்டாம், ஆனால் இருப்பதை விட்டுவிட வேண்டாம்.

18. Record Date, Ex-date போன்ற தகவல்கள் எந்த நிறுவனத்துடன் தொடர்புடையதோ அதே bullet-ல் இணைக்கவும்.
   ✅ சரி: "CanFinHomes: ₹8.5/பங்கு இடைக்கால Dividend; Record Date 29 Dec 2026."
   ❌ தவறு: "CanFinHomes Dividend அறிவிப்பு." / "Record Date 29 Dec 2026."

19. Source-ல் "breakdown", "free fall" இரண்டும் இருந்தால் இரண்டையும் சேர்க்கவும் — ஒன்றை மட்டும் விட்டுவிட வேண்டாம்.

20. Telegram Markdown-க்கு ஒவ்வொரு செய்தி bullet-ம் "* " என்று தொடங்க வேண்டும் (asterisk + space). Indent (spaces) மட்டும் போட்டால் bold ஆகாது.

21. Trade Signal-ல் "@ 5" போன்ற குறிப்புகள் தெளிவில்லை என்றால், "SL @ 5" அல்லது "Stoploss @ 5" என்று விரிவாக எழுதவும். Source-ல் உள்ளதை மட்டும் வைத்து, தெளிவாக்கவும்.

22. FII/DII data-வை MODERATE-ல் வைக்கவும் — FII sell + DII buy என்பது neutral/கவனம் தேவை, DANGER அல்ல.

23. Stock market-க்கு தொடர்பில்லாத செய்திகள் (எ.கா. Apple security warning) NewsAPI-ல் வந்தால், "Tech/General" என்று தனி பிரிவில் வைக்கவும் அல்லது MODERATE-ல் வைக்கவும் — DANGER-ல் வேண்டாம்.

செய்திகள் பட்டியல்:
{news_text}"""
    
    messages = [
    {
        "role": "system",
        "content": "நீ பேச்சு வழக்கு தமிழில் மட்டும் எழுதும் நிதி செய்தி தொகுப்பாளர். இலக்கிய/அதிகாரப்பூர்வ தமிழ் பயன்படுத்தக் கூடாது. ஆங்கில தொழில்நுட்பச் சொற்களை அப்படியே வைக்கவும்."
    },
    {"role": "user", "content": prompt}
]
    FORMAL_TO_SPOKEN = {
    "அனுபவப்படுவதாக": "இருக்கு",
    "தெரிவிக்கப்பட்டுள்ளது": "சொல்லுது",
    "கையொப்பமிட்டுள்ளது": "சைன் பண்ணிருக்கு",
    "மீண்டும் உறுதிப்படுத்தியுள்ளது": "மறுபடியும் உறுதி பண்ணிருக்கு",
    "அறிவித்துள்ளது": "அறிவிச்சிருக்கு",
    "தெளிவுபடுத்தியுள்ளது": "தெளிவு பண்ணிருக்கு",
    "ஒப்பந்தம்": "டீல்",
    "பங்கீடு": "டிவிடென்ட்",
    "வளாகங்களில்": "கம்பெனியில",
}
    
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
    news_text = get_recent_news()   # ← முதலில் மதிப்பு வழங்க வேண்டும்

    
    
    if not news_text:
        print("No news to summarize.")
        return

     

    print("AI is Summarizing...")
    summary = summarize_with_ai(news_text)  # ← பின்னர் அழைக்க வேண்டும்
    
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
