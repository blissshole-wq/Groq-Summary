import os
import re
import time
from groq import APIError, Groq, RateLimitError
import pandas as pd
import pandas_ta_classic as ta
import requests
import yfinance as yf

# ரகசியங்கள்
BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
NEWS_API_KEY = os.environ.get("NEWS_API_KEY")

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
        resp = requests.post(url, json=payload, timeout=20)
        # Markdown குறியீடுகளில் பிழை வந்தால் சாதாரண text-ஆக உடனே அனுப்பும்
        if resp.status_code == 400:
            payload.pop("parse_mode", None)
            requests.post(url, json=payload, timeout=20)


def normalize_ns_symbol(symbol):
    clean = symbol.strip().upper()
    special_map = {
        "360 ONE": "360ONE",
        "AMBER ENTERP.": "AMBER",
        "AEGIS LOGISTICS": "AEGISLOG",
        "BAJAJ-AUTO": "BAJAJ-AUTO",
    }
    if clean in special_map:
        return f"{special_map[clean]}.NS"
    clean_alnum = re.sub(r"[^A-Z0-9-]", "", clean)
    return f"{clean_alnum}.NS"


def call_groq_with_fallback(prompt, temperature=0.3, max_tokens=300):
    safe_prompt = prompt[:6000]

    for model_name in GROQ_MODELS:
        try:
            chat_completion = ai_client.chat.completions.create(
                messages=[{"role": "user", "content": safe_prompt}],
                model=model_name,
                temperature=temperature,
                max_tokens=max_tokens,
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
            messages=[{"role": "user", "content": safe_prompt}],
            model=GROQ_MODELS[-1],
            temperature=temperature,
            max_tokens=max_tokens,
        )
        content = chat_completion.choices[0].message.content
        if content and content.strip():
            return content.strip()
    except Exception as e:
        print(f"⚠️ Final retry error: {e}")

    return None


def check_technical_setup(symbol):
    try:
        yf_symbol = normalize_ns_symbol(symbol)
        ticker = yf.Ticker(yf_symbol)
        df = ticker.history(period="3mo", interval="1d")

        if df is None or df.empty or len(df) < 20:
            return False, "Data not found"

        df = df.copy()
        df["SMA_20"] = ta.sma(df["Close"], length=20)
        df["RSI"] = ta.rsi(df["Close"], length=14)

        latest_close = df["Close"].iloc[-1]
        sma_20 = df["SMA_20"].iloc[-1]
        rsi = df["RSI"].iloc[-1]

        if pd.isna(latest_close) or pd.isna(sma_20) or pd.isna(rsi):
            return False, "Insufficient indicator data"

        if latest_close > sma_20 and rsi < 60:
            return True, f"Price: ₹{latest_close:.2f} | RSI: {rsi:.2f}"
        return False, f"Failed Tech Check (RSI: {rsi:.2f})"
    except Exception as e:
        return False, f"Tech error: {e}"


def get_news_sentiment(symbol):
    if not NEWS_API_KEY:
        print("⚠️ NEWS_API_KEY இல்லை.")
        return None

    try:
        query = f'"{symbol}" stock OR share OR NSE'
        url = (
            "https://newsapi.org/v2/everything"
            f"?q={requests.utils.quote(query)}"
            f"&apiKey={NEWS_API_KEY}&language=en&pageSize=3&sortBy=publishedAt"
        )
        response = requests.get(url, timeout=20).json()

        articles = response.get("articles", [])
        if not articles:
            return None

        news_lines = []
        for a in articles[:3]:
            title = (a.get("title") or "")[:140]
            desc = (a.get("description") or "")[:180]
            news_lines.append(f"- {title}: {desc}")

        news_text = "\n".join(news_lines)

        prompt = f"""Analyze the following news headlines for the stock '{symbol}':
{news_text}

Is the news directly related to the company '{symbol}'?
If NOT related, reply with exactly: "IRRELEVANT"

If related, what is the sentiment? Reply in exactly this format:
[Positive/Negative/Neutral] - [1 line reason]"""

        result = call_groq_with_fallback(prompt, temperature=0.3, max_tokens=200)
        if not result:
            return None

        if "IRRELEVANT" in result.upper():
            return None
        return result

    except Exception as e:
        print(f"⚠️ News error for {symbol}: {e}")
        return None


def run_confluence_scanner():
    print("Starting Confluence Scanner...")

    fundamental_stocks = [
        "HAL", "TATAPOWER", "NMDC", "RELIANCE", "TCS",
        "SBIN", "BANKBARODA", "CANARABANK", "PFC", "RECLTD",
        "GILLETTE", "CARTRADE", "NEULANDLAB", "GALLANTT", "360 ONE",
        "NATIONALUM", "Amber Enterp.", "PTCIL", "ACUTAAS", "Aegis Logistics",
        "HINDZINC", "GODFRYPHLP", "BRIGADE", "MCX", "HSCL",
        "HEROMOTOR", "BAJAJHLDNG", "GRANULES", "OBEROIRLTY", "CHOICEIN",
        "NETWEB", "BPCL", "CUB", "APLAPOLLO", "MARUTI",
        "IFCI", "Bajaj-auto", "ATHER", "JWL", "POLYCAB",
        "MINDACORP", "NAVA", "VOLTAS", "PIIND", "BIKAJI",
        "ZYDUSWELL", "LUPIN", "THERMAX", "HBLENGINE", "MMTC",
        "RADICO", "VEDL", "NACL", "GLAXO", "SUNPHARMA",
        "POLYMED", "MARICO", "ITI", "ATGL", "PAYTM",
        "ETERNAL", "NAVINFLUOR", "DIXON", "AUROPHARMA", "KALYANKJIL",
        "MSUMI", "PRESTIGE",
    ]

    best_buy_picks = []

    for stock in fundamental_stocks:
        print(f"Checking {stock}...")
        is_tech_good, details = check_technical_setup(stock)

        if is_tech_good:
            print(f"  - {stock} Tech is GOOD. Checking News...")
            sentiment = get_news_sentiment(stock)

            if sentiment:
                best_buy_picks.append(
                    f"✅ *{stock}*\nChart: {details}\nNews: {sentiment}"
                )
            else:
                print(f"  - {stock} News is irrelevant or missing. Skipping.")

            # NewsAPI மற்றும் Groq rate limits பாதுகாப்பிற்காக சிறிய இடைவெளி
            time.sleep(1.5)

    if best_buy_picks:
        alert_message = (
            "🔥 *CONFLUENCE BUY ALERTS!* (Tech + News)\n\n"
            + "\n\n".join(best_buy_picks)
        )
        send_telegram_alert(alert_message)
        print("Alerts sent to Telegram!")
    else:
        print("No Confluence setups found today.")


if __name__ == "__main__":
    run_confluence_scanner()
