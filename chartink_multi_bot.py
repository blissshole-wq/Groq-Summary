import html
import json
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import requests
from bs4 import BeautifulSoup

CHARTINK_URL = "https://chartink.com/screener/"
PROCESS_URL = "https://chartink.com/screener/process"
IST = ZoneInfo("Asia/Kolkata")
MAX_TELEGRAM_CHARS = 3800

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
SEEN_FILE = "seen_stocks.json"

# உங்கள் 8 strategies-இன் உண்மையான scan_clause strings-ஐ இங்கே இடவும்
STRATEGIES = {
    "5 mins INTRADAY SELLLL": {
        "mode": "intraday",
        "scan_clause": "PASTE_5_MIN_INTRADAY_SELLLL_CLAUSE_HERE",
    },
    "5 min INTRADAY BUY": {
        "mode": "intraday",
        "scan_clause": "PASTE_5_MIN_INTRADAY_BUY_CLAUSE_HERE",
    },
    "FUNDAMENTAL STOCKS": {
        "mode": "daily",
        "scan_clause": "PASTE_FUNDAMENTAL_STOCKS_CLAUSE_HERE",
    },
    "SWING SHORT SELL": {
        "mode": "daily",
        "scan_clause": "PASTE_SWING_SHORT_SELL_CLAUSE_HERE",
    },
    "INTRADAY SELL": {
        "mode": "intraday",
        "scan_clause": "PASTE_INTRADAY_SELL_CLAUSE_HERE",
    },
    "INTRADAY BUY": {
        "mode": "intraday",
        "scan_clause": "PASTE_INTRADAY_BUY_CLAUSE_HERE",
    },
    "SWING LONGTERM QUALITY BREAKOUT": {
        "mode": "daily",
        "scan_clause": "PASTE_SWING_LONGTERM_QUALITY_BREAKOUT_CLAUSE_HERE",
    },
    "SWING PULLBACK-TO-REVERSAL": {
        "mode": "daily",
        "scan_clause": "PASTE_SWING_PULLBACK_TO_REVERSAL_CLAUSE_HERE",
    },
}


def get_ist_now() -> datetime:
    """தற்போதைய இந்திய நேரத்தை (IST) தரும்."""
    return datetime.now(IST)


def is_market_open_ist(now_ist: datetime) -> bool:
    """வார நாட்களில் (Mon-Fri) சந்தை நேரம் (09:15 AM - 03:35 PM IST) உள்ளதா எனப் பார்க்கும்."""
    if now_ist.weekday() >= 5:  # Sat=5, Sun=6
        return False
    current_mins = now_ist.hour * 60 + now_ist.minute
    start_mins = 9 * 60 + 15   # 09:15
    end_mins = 15 * 60 + 35    # 15:35
    return start_mins <= current_mins <= end_mins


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


def load_seen_by_strategy(filepath: str, today_str: str) -> dict[str, set[str]]:
    """இன்றைய தேதிக்கான strategy-வாரியான seen symbols dictionary-ஐ ஏற்றும்."""
    if not os.path.exists(filepath):
        return {}

    try:
        with open(filepath, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict) and raw.get("date") == today_str:
            strategies_map = raw.get("strategies", {})
            if isinstance(strategies_map, dict):
                cleaned: dict[str, set[str]] = {}
                for strat_name, sym_list in strategies_map.items():
                    if isinstance(sym_list, list):
                        cleaned[str(strat_name)] = {
                            str(s).strip() for s in sym_list if str(s).strip()
                        }
                return cleaned
    except Exception:
        pass

    return {}


def save_seen_by_strategy(filepath: str, today_str: str, seen_map: dict[str, set[str]]) -> None:
    """strategy-வாரியான seen symbols-ஐ இன்றைய IST தேதியுடன் சேமிக்கும்."""
    payload = {
        "date": today_str,
        "strategies": {k: sorted(v) for k, v in seen_map.items()},
    }
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def split_telegram_message(lines: list[str], max_chars: int = MAX_TELEGRAM_CHARS) -> list[str]:
    """நீளமான செய்தியை Telegram 4096-char வரம்புக்குள் பல messages-ஆகப் பிரிக்கும்."""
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


def run_single_strategy(
    strat_name: str,
    config: dict,
    today_str: str,
    now_ist: datetime,
    seen_map: dict[str, set[str]],
) -> None:
    """ஒரே ஒரு strategy-ஐ இயக்கி புதிய alerts இருந்தால் Telegram-க்கு அனுப்பும்."""
    scan_clause = (config.get("scan_clause") or "").strip()
    mode = config.get("mode", "daily")

    if not scan_clause or scan_clause.startswith("PASTE_"):
        print(f"[{strat_name}] scan_clause இன்னும் அமைக்கப்படவில்லை — skip செய்யப்பட்டது.")
        return

    # சந்தை நேரத்திற்கு வெளியே Intraday strategies ஓடுவதைத் தவிர்க்கும்
    if mode == "intraday" and not is_market_open_ist(now_ist):
        print(f"[{strat_name}] Intraday strategy — சந்தை நேரத்திற்கு வெளியே இருப்பதால் skip.")
        return

    try:
        df = fetch_chartink_results(scan_clause)
    except Exception as exc:
        print(f"[{strat_name}] Fetch error: {exc}")
        return

    if df.empty or "nsecode" not in df.columns:
        print(f"[{strat_name}] பொருந்தும் stocks இல்லை.")
        return

    df["nsecode"] = df["nsecode"].astype(str).str.strip()
    seen_set = seen_map.get(strat_name, set())
    new_rows = df[~df["nsecode"].isin(seen_set)]

    if new_rows.empty:
        print(f"[{strat_name}] புதிய stocks எதுவும் இல்லை.")
        return

    lines = [
        f"<b>📊 {html.escape(strat_name)}</b> ({html.escape(today_str)})\n"
    ]
    for _, row in new_rows.iterrows():
        symbol = html.escape(str(row.get("nsecode", "N/A")))
        price = html.escape(str(row.get("close", "N/A")))
        pct = html.escape(str(row.get("per_chg", "N/A")))
        vol = html.escape(str(row.get("volume", "N/A")))
        lines.append(f"• <b>{symbol}</b> — ₹{price} ({pct}%) | Vol: {vol}")

    chunks = split_telegram_message(lines)
    for idx, chunk in enumerate(chunks, start=1):
        prefix = f"<b>({idx}/{len(chunks)})</b>\n" if len(chunks) > 1 else ""
        send_telegram_message(TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, prefix + chunk)
        if len(chunks) > 1:
            time.sleep(0.5)

    seen_map[strat_name] = seen_set.union(set(new_rows["nsecode"].dropna()))
    print(f"[{strat_name}] {len(new_rows)} புதிய alerts அனுப்பப்பட்டன.")


def main() -> None:
    now_ist = get_ist_now()
    today_str = now_ist.date().isoformat()
    seen_map = load_seen_by_strategy(SEEN_FILE, today_str)

    for idx, (strat_name, config) in enumerate(STRATEGIES.items()):
        run_single_strategy(strat_name, config, today_str, now_ist, seen_map)
        # Chartink-க்கு தொடர்ச்சியான requests இடையே சிறு இடைவெளி
        if idx < len(STRATEGIES) - 1:
            time.sleep(1.5)

    save_seen_by_strategy(SEEN_FILE, today_str, seen_map)


if __name__ == "__main__":
    main()
