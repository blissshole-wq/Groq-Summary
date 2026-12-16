import asyncio
import os
import time
from datetime import datetime, timedelta
import pytz
import requests
from groq import APIError, Groq, RateLimitError
from telethon import TelegramClient
from telethon.sessions import StringSession
import yfinance as yf
import config

# ரகசியங்கள்
TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
API_ID = int(os.environ.get("API_ID", 0))
API_HASH = os.environ.get("API_HASH", "")
STRING_SESSION = os.environ.get("STRING_SESSION", "")

# உங்கள் கணக்கில் அனுமதிக்கப்பட்ட 8K TPM மாடல்கள் (Fallback வரிசை)
GROQ_MODELS = [
    "openai/gpt-oss-120b",
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-20b",
]

client = Groq(api_key=GROQ_API_KEY)
tele_client = TelegramClient(StringSession(STRING_SESSION), API_ID, API_HASH)


def send_telegram_message(message):
    if not TOKEN or not CHAT_ID:
        print("❌ ERROR: BOT_TOKEN அல்லது CHAT_ID இல்லை!")
        return

    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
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


def call_groq_with_fallback(prompt, temperature=0.3, max_tokens=700):
    # பாதுகாப்புக்காக prompt அளவை ~10,000 எழுத்துக்களுக்குள் கட்டுப்படுத்துகிறோம்
    safe_prompt = prompt[:10000]

    for idx, model_name in enumerate(GROQ_MODELS):
        try:
            chat_completion = client.chat.completions.create(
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

    # அனைத்து மாடல்களும் பிஸியாக இருந்தால் 6 வினாடிகள் காத்திருந்து கடைசி முயற்சி
    time.sleep(6)
    try:
        chat_completion = client.chat.completions.create(
            messages=[{"role": "user", "content": safe_prompt}],
            model=GROQ_MODELS[-1],
            temperature=temperature,
            max_tokens=max_tokens,
        )
        content = chat_completion.choices[0].message.content
        if content and content.strip():
            return content.strip()
    except Exception as e:
        return f"⚠️ AI எரர்: {e}"

    return "⚠️ AI எரர்: அனைத்து மாடல்களின் TPM வரம்பும் தற்காலிகமாக நிறைந்துள்ளது."


def get_live_volume_data(symbol):
    try:
        ticker = yf.Ticker(f"{symbol}.NS")
        hist = ticker.history(period="5d")
        if hist.empty:
            return None
        latest_close = hist["Close"].iloc[-1]
        latest_volume = hist["Volume"].iloc[-1]
        avg_volume_5d = hist["Volume"].mean()
        volume_spike = "HIGH" if latest_volume > (avg_volume_5d * 1.5) else "NORMAL"
        return {
            "price": round(float(latest_close), 2),
            "volume": int(latest_volume),
            "avg_volume": int(avg_volume_5d),
            "spike": volume_spike,
        }
    except Exception as e:
        print(f"⚠️ Volume data error for {symbol}: {e}")
        return None


async def fetch_recent_messages(hours=12):
    await tele_client.connect()
    if not await tele_client.is_user_authorized():
        print("❌ ERROR: STRING_SESSION செல்லாதது!")
        await tele_client.disconnect()
        return ""

    ist = pytz.timezone("Asia/Kolkata")
    now = datetime.now(ist)
    time_limit = now - timedelta(hours=hours)

    all_messages = []
    for channel in config.SOURCE_CHANNELS:
        try:
            messages = await tele_client.get_messages(channel, limit=3)
            for msg in messages:
                if msg.date and msg.date.astimezone(ist) > time_limit and msg.text:
                    short_text = msg.text.strip()[:100]
                    all_messages.append(short_text)
        except Exception as e:
            print(f"❌ {channel} படிக்க முடியவில்லை: {e}")

    await tele_client.disconnect()

    final_text = "\n---\n".join(all_messages)
    return final_text[:2500]


def generate_entry_alerts(combined_text):
    prompt = f"""Act as a Smart Money Tracker (Institutional Investor). Analyze these messages:
{combined_text}

Task:
1. Identify which sector is OVERHEATED (profit-taking risk).
2. Identify which sector is UNDERVALUED (where money might rotate).
3. Pick 1 BEST stock to buy today based on this rotation.
4. MANDATORY: You MUST provide the Stock Name, Entry Price, Target, Stop Loss, and Reason. If you cannot find a clear setup, reply exactly: "NO_ENTRY_ALERT".

Format:
🎯 **Stock Name** (Sector)
- Entry: [Price]
- Target: [Price]
- Stop Loss: [Price]
- Money Flow Reason: [Explain rotation in Tamil]

If no clear rotation, reply exactly: "NO_ENTRY_ALERT"."""

    result = call_groq_with_fallback(prompt, temperature=0.4, max_tokens=700)
    print(f"DEBUG ENTRY AI Response: {result}")

    if result.startswith("⚠️ AI எரர்"):
        return result
    if "NO_ENTRY_ALERT" in result or "Stock Name" not in result:
        return "NO_ENTRY_ALERT"
    return result


def generate_exit_alerts(combined_text):
    portfolio_text = ", ".join(config.MY_PORTFOLIO)

    prompt = f"""Act as an Expert Risk Manager. Analyze these messages:
{combined_text}

My portfolio stocks: {portfolio_text}

Task:
1. Check for NEGATIVE news/downgrades for my stocks.
2. If found, issue an EXIT ALERT with reason.
3. MANDATORY: You MUST include the Stock Name and the Reason. If you cannot find a specific stock and reason, reply exactly: "NO_EXIT_ALERT".

Format:
🚨 **Stock Name**
- Reason: [Explanation]
- Action: [Exit Immediately]

If no negative news, reply exactly: "NO_EXIT_ALERT"."""

    result = call_groq_with_fallback(prompt, temperature=0.3, max_tokens=700)
    print(f"DEBUG EXIT AI Response: {result}")

    if result.startswith("⚠️ AI எரர்"):
        return result
    if "NO_EXIT_ALERT" in result or "Stock Name" not in result:
        return "NO_EXIT_ALERT"
    return result


async def main():
    print("Running Master Analysis (Manual Mode)...")

    # 1. Entry Alerts
    print("Generating Entry Alerts...")
    messages_entry = await fetch_recent_messages(hours=12)

    entry_success = False

    if messages_entry:
        result_entry = generate_entry_alerts(messages_entry)
        print(f"DEBUG MAIN - Entry Result: {result_entry}")

        if (
            result_entry
            and result_entry.strip() != ""
            and "NO_ENTRY_ALERT" not in result_entry
            and not result_entry.startswith("⚠️ AI எரர்")
        ):
            send_telegram_message(
                f"🌅 **இன்ட்ராடே ஸ்மார்ட் என்ட்ரி அலர்ட்**\n\n{result_entry}"
            )
            print("Entry Alert Sent!")
            entry_success = True
        else:
            print(f"No valid entry alert generated: {result_entry}")

    # 2. Exit Alerts
    if entry_success:
        # இரண்டு Groq அழைப்புகளுக்கும் இடையில் சிறிய இடைவெளி (RPM & TPM பாதுகாப்பு)
        time.sleep(3)
        print("Checking Exit Alerts...")
        messages_exit = await fetch_recent_messages(hours=1)
        if messages_exit:
            result_exit = generate_exit_alerts(messages_exit)
            print(f"DEBUG MAIN - Exit Result: {result_exit}")

            if (
                result_exit
                and result_exit.strip() != ""
                and "NO_EXIT_ALERT" not in result_exit
                and "NO_ENTRY_ALERT" not in result_exit
                and not result_exit.startswith("⚠️ AI எரர்")
            ):
                send_telegram_message(
                    f"🚨 **இன்ட்ராடே எக்ஸிட் அலர்ட்**\n\n{result_exit}"
                )
                print("Exit Alert Sent!")
            else:
                print(f"No valid exit alert generated: {result_exit}")
    else:
        print("Skipping Exit Alerts because there was no Entry Alert.")


if __name__ == "__main__":
    asyncio.run(main())
