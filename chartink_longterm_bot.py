import json
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
import requests
from bs4 import BeautifulSoup
import html

CHARTINK_URL = "https://chartink.com/screener/"
PROCESS_URL = "https://chartink.com/screener/process"
IST = ZoneInfo("Asia/Kolkata")

# உங்கள் Chartink scanner-இன் scan_clause string-ஐ இங்கே இடவும்
SCAN_CLAUSE = """
( {cash} ( latest close > latest open and 1 candle ago close < 1 candle ago open ) )
""".strip()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
SEEN_FILE = "seen_stocks.json"


def get_ist_date_str() -> str:
    """தற்போதைய இந்திய நேரத்தின் (IST) தேதியை YYYY-MM-DD வடிவில் தரும்."""
    return datetime.now(IST).date().isoformat()


def fetch_chartink_results(scan_clause: str, retries: int = 2) -> pd.DataFrame:
    """CSRF token எடுத்து Chartink screener results-ஐ DataFrame-ஆக மாற்றும்."""
    last_err = None
    for attempt in range(retries + 1):
        try:
            with requests.Session() as session:
                session.headers.update({
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/124.0.0.0 Safari/537.36"
                    )
                })

                page = session.get(CHARTINK_URL, timeout=15)
                page.raise_for_status()

                soup = BeautifulSoup(page.text, "html.parser")
                csrf_meta = soup.find("meta", {"name": "csrf-token"})
                if not csrf_meta or not csrf_meta.get("content"):
                    raise RuntimeError("Chartink பக்கத்திலிருந்து CSRF token கிடைக்கவில்லை.")

                csrf_token = csrf_meta["content"]
                headers = {
                    "X-CSRF-TOKEN": csrf_token,
                    "Referer": CHARTINK_URL,
                    "X-Requested-With": "XMLHttpRequest",
                }
                payload = {"scan_clause": scan_clause}

                resp = session.post(PROCESS_URL, headers=headers, data=payload, timeout=20)
                resp.raise_for_status()

                data = resp.json().get("data", [])
                if not data:
                    return pd.DataFrame()

                return pd.DataFrame(data)
        except Exception as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(2 * (attempt + 1))

    raise RuntimeError(f"Chartink தரவை எடுக்க முடியவில்லை: {last_err}")


def load_seen_state(filepath: str, today_str: str) -> set:
    """இன்றைய IST தேதிக்கான seen symbols பட்டியலை ஏற்றும்."""
    if not os.path.exists(filepath):
        return set()

    try:
        with open(filepath, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict) and raw.get("date") == today_str:
            symbols = raw.get("symbols", [])
            if isinstance(symbols, list):
                return {str(s).strip() for s in symbols if str(s).strip()}
    except Exception:
        pass

    return set()


def save_seen_state(filepath: str, today_str: str, symbols: set) -> None:
    """அனுப்பப்பட்ட stock symbols-ஐ இன்றைய IST தேதியுடன் சேமிக்கும்."""
    payload = {
        "date": today_str,
        "symbols": sorted(symbols),
    }
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

MAX_TELEGRAM_CHARS = 3800

def split_telegram_message(lines: list[str], max_chars: int = MAX_TELEGRAM_CHARS) -> list[str]:
    """நீளமான alert வரிகளை Telegram 4096-char வரம்புக்குள் பல messages-ஆகப் பிரிக்கும்."""
    chunks = []
    current = []
    current_len = 0

    for line in lines:
        add_len = len(line) + (1 if current else 0)
        if current and (current_len + add_len > max_chars):
            chunks.append("\n".join(current))
            current = [line]
            current_len = len(line)
        else:
            current.append(line)
            current_len += add_len

    if current:
        chunks.append("\n".join(current))

    return chunks
def send_telegram_message(bot_token: str, chat_id: str, text: str) -> None:
    """Telegram Bot API மூலம் ஒற்றைச் செய்தி அனுப்பும்."""
    bot_token = (bot_token or "").strip()
    chat_id = (chat_id or "").strip()
    if not bot_token or not chat_id:
        raise ValueError("TELEGRAM_BOT_TOKEN மற்றும் TELEGRAM_CHAT_ID அமைக்கப்படவில்லை.")

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    resp = requests.post(url, json=payload, timeout=15)
    if not resp.ok:
        raise RuntimeError(f"Telegram API Error {resp.status_code}: {resp.text}")


def main() -> None:
    today_str = get_ist_date_str()
    df = fetch_chartink_results(SCAN_CLAUSE)

    if df.empty or "nsecode" not in df.columns:
        print(f"[{today_str}] தற்போது எந்த stocks-உம் scan-இல் பொருந்தவில்லை.")
        return

    seen_set = load_seen_state(SEEN_FILE, today_str)
    df["nsecode"] = df["nsecode"].astype(str).str.strip()
    new_rows = df[~df["nsecode"].isin(seen_set)]

    if new_rows.empty:
        print(f"[{today_str}] புதிய stocks எதுவும் வரவில்லை.")
        return

    lines = [f"<b>📌 Long-Term Scanner Alerts ({html.escape(today_str)})</b>\n"]
    for _, row in new_rows.iterrows():
        symbol = html.escape(str(row.get("nsecode", "N/A")))
        price = html.escape(str(row.get("close", "N/A")))
        pct = html.escape(str(row.get("per_chg", "N/A")))
        vol = html.escape(str(row.get("volume", "N/A")))
        lines.append(f"• <b>{symbol}</b> — ₹{price} ({pct}%) | Vol: {vol}")

    message = "\n".join(lines)
        chunks = split_telegram_message(lines)
    for idx, chunk in enumerate(chunks, start=1):
        header_prefix = f"<b>({idx}/{len(chunks)})</b>\n" if len(chunks) > 1 else ""
        send_telegram_message(TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, header_prefix + chunk)
        if len(chunks) > 1:
            time.sleep(0.5)

    updated_seen = seen_set.union(set(new_rows["nsecode"].dropna()))
    save_seen_state(SEEN_FILE, today_str, updated_seen)
    print(f"[{today_str}] {len(new_rows)} புதிய alerts அனுப்பப்பட்டன.")


if __name__ == "__main__":
    main()
