import html
import json
import os
import time
from datetime import datetime
from urllib.parse import unquote
from zoneinfo import ZoneInfo

import pandas as pd
import requests
from bs4 import BeautifulSoup
from urllib.parse import unquote
import re


CHARTINK_URL = "https://chartink.com/screener/"
PROCESS_URL = "https://chartink.com/screener/process"
IST = ZoneInfo("Asia/Kolkata")
MAX_TELEGRAM_CHARS = 3800

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
SEEN_FILE = "seen_stocks.json"

STRATEGIES = {
    "5 mins INTRADAY SELLLL": {
        "mode": "intraday",
        "scan_clause": """{( {cash} (  daily close >  [0] 5 minute vwap and  1 day ago close <=  [=1] 5 minute vwap and  daily close <  [0] 5 minute vwap and  1 day ago close >=  [=1] 5 minute vwap and  [0] 5 minute close <  [-1] 5 minute low and  [0] 5 minute close >  [-1] 5 minute high and  [0] 5 minute close <  [-1] 5 minute max( 20 ,  [0] 5 minute high ) ) )","debug_clause":"groupcount( 1 where  daily close >  [0] 5 minute vwap),groupcount( 1 where  1 day ago close <=  [=1] 5 minute vwap),groupcount( 1 where  daily close <  [0] 5 minute vwap),groupcount( 1 where  1 day ago close >=  [=1] 5 minute vwap),groupcount( 1 where  [0] 5 minute close <  [-1] 5 minute low),groupcount( 1 where  [0] 5 minute close >  [-1] 5 minute high),groupcount( 1 where  [0] 5 minute close <  [-1] 5 minute max( 20 ,  [0] 5 minute high ))","column_clause":" Daily Close as 'scan-column-default-close',  Daily \"close - 1 candle ago close / 1 candle ago close * 100\" as 'scan-column-default-percent-change', filternumber( daily close >  1 day ago close,1) as 'default-percent-change-conditional-filters-color',  Daily Volume as 'scan-column-default-volume'"}""",
    },
    "5 min INTRADAY BUY": {
        "mode": "intraday",
        "scan_clause": """{( {cash} (  [0] 5 minute ema(  daily close , 9 ) >  [0] 5 minute ema(  daily close , 20 ) and  [0] 5 minute volume >  [0] 5 minute sma(  daily volume , 20 ) *  4 and  [0] 5 minute rsi( 14 ) >  65 and  [0] 5 minute rsi( 14 ) <  75 and  [0] 5 minute close >  [0] 5 minute open *  1.005 and  [0] 5 minute close >  1 day ago close *  1.02 and  [0] 5 minute close >  100 and  market cap >  1000 and  [0] 5 minute close >  [0] 5 minute max( 15 ,  daily high ) ) )","debug_clause":"groupcount( 1 where  [0] 5 minute ema(  daily close , 9 ) >  [0] 5 minute ema(  daily close , 20 )),groupcount( 1 where  [0] 5 minute volume >  [0] 5 minute sma(  daily volume , 20 ) *  4),groupcount( 1 where  [0] 5 minute rsi( 14 ) >  65),groupcount( 1 where  [0] 5 minute rsi( 14 ) <  75),groupcount( 1 where  [0] 5 minute close >  [0] 5 minute open *  1.005),groupcount( 1 where  [0] 5 minute close >  1 day ago close *  1.02),groupcount( 1 where  [0] 5 minute close >  100),groupcount( 1 where  market cap >  1000),groupcount( 1 where  [0] 5 minute close >  [0] 5 minute max( 15 ,  daily high ))","column_clause":" Daily Close as 'scan-column-default-close',  Daily \"close - 1 candle ago close / 1 candle ago close * 100\" as 'scan-column-default-percent-change', filternumber( daily close >  1 day ago close,1) as 'default-percent-change-conditional-filters-color',  Daily Volume as 'scan-column-default-volume'"}""",
    },
    "FUNDAMENTAL STOCKS": {
        "mode": "daily",
        "scan_clause": """{( {cash} (  yearly min( 5 ,  daily return on capital employed percentage ) >  30 and  yearly debt equity ratio <  1 and  yearly current ratio >  2 and  yearly min( 5 ,  yearly return on net worth percentage ) >  30 and  market cap >  2000 and  yearly operating profit margin percentage >  15 and  yearly close *  quarterly total number /  10000000 /  yearly sum(  daily net profit/reported profit after tax , 4 ) >  50 and  yearly interest cover >  5 and  yearly pe ratio >  35 and  quarterly sum(  daily net profit/reported profit after tax , 4 ) >  0 and(  quarterly indian promoter and group percentage +  quarterly total foreign promoter and group percentage ) >=  50 and  daily rsi( 14 ) >  35 and  daily rsi( 14 ) <  45 and  daily close <  daily sma(  daily close , 200 ) and  daily close <  daily sma(  daily close , 50 ) ) )","debug_clause":"groupcount( 1 where  yearly min( 5 ,  daily return on capital employed percentage ) >  30),groupcount( 1 where  yearly debt equity ratio <  1),groupcount( 1 where  yearly current ratio >  2),groupcount( 1 where  yearly min( 5 ,  yearly return on net worth percentage ) >  30),groupcount( 1 where  market cap >  2000),groupcount( 1 where  yearly operating profit margin percentage >  15),groupcount( 1 where  yearly close *  quarterly total number /  10000000 /  yearly sum(  daily net profit/reported profit after tax , 4 ) >  50),groupcount( 1 where  yearly interest cover >  5),groupcount( 1 where  yearly pe ratio >  35),groupcount( 1 where  quarterly sum(  daily net profit/reported profit after tax , 4 ) >  0),groupcount( 1 where(  quarterly indian promoter and group percentage +  quarterly total foreign promoter and group percentage ) >=  50),groupcount( 1 where  daily rsi( 14 ) >  35),groupcount( 1 where  daily rsi( 14 ) <  45),groupcount( 1 where  daily close <  daily sma(  daily close , 200 )),groupcount( 1 where  daily close <  daily sma(  daily close , 50 ))","column_clause":" Daily Close as 'scan-column-default-close',  Daily \"close - 1 candle ago close / 1 candle ago close * 100\" as 'scan-column-default-percent-change', filternumber( daily close >  1 day ago close,1) as 'default-percent-change-conditional-filters-color',  Daily Volume as 'scan-column-default-volume'"}""",
    },
    "SWING SHORT SELL": {
        "mode": "daily",
        "scan_clause": """{( {cash} (  daily close >  50 and  market cap >  1000 and  daily close <  daily ema(  daily close , 200 ) and  daily ema(  daily close , 20 ) <  daily ema(  daily close , 50 ) and  daily close <  daily ema(  daily close , 20 ) and  daily rsi( 14 ) <  40 and  daily volume >  daily sma(  daily volume , 20 ) *  2 and  daily close <  1 day ago close and  daily close <  daily open and  daily close <  daily open and  1 day ago close >  1 day ago open and  daily open <  1 day ago close and  daily close >  1 day ago open ) )","debug_clause":"groupcount( 1 where  daily close >  50),groupcount( 1 where  market cap >  1000),groupcount( 1 where  daily close <  daily ema(  daily close , 200 )),groupcount( 1 where  daily ema(  daily close , 20 ) <  daily ema(  daily close , 50 )),groupcount( 1 where  daily close <  daily ema(  daily close , 20 )),groupcount( 1 where  daily rsi( 14 ) <  40),groupcount( 1 where  daily volume >  daily sma(  daily volume , 20 ) *  2),groupcount( 1 where  daily close <  1 day ago close),groupcount( 1 where  daily close <  daily open),groupcount( 1 where  daily close <  daily open),groupcount( 1 where  1 day ago close >  1 day ago open),groupcount( 1 where  daily open <  1 day ago close),groupcount( 1 where  daily close >  1 day ago open)","column_clause":" Daily Close as 'scan-column-default-close',  Daily \"close - 1 candle ago close / 1 candle ago close * 100\" as 'scan-column-default-percent-change', filternumber( daily close >  1 day ago close,1) as 'default-percent-change-conditional-filters-color',  Daily Volume as 'scan-column-default-volume'"}""",
    },
    "INTRADAY SELL": {
        "mode": "intraday",
        "scan_clause": """{( {cash} (  [0] 5 minute close <  [0] 5 minute vwap and  [0] 5 minute ema(  daily close , 9 ) <  [0] 5 minute ema(  daily close , 20 ) and  [0] 5 minute volume >  (  [0] 5 minute sma(  daily volume , 20 ) *  4 ) and  [0] 5 minute rsi( 14 ) >  25 and  [0] 5 minute rsi( 14 ) <  35 and  [0] 5 minute close <  (  [0] 5 minute open *  0.995 ) and  [0] 5 minute close <  (  1 day ago close *  0.98 ) and  [0] 5 minute close >  50 and  market cap >  1000 and  [0] 5 minute close <  [0] 5 minute open and  [0] 5 minute open >  [0] 5 minute close and  [0] 5 minute close <  [-1] 5 minute open and  [0] 5 minute open >  [-1] 5 minute close ) )","debug_clause":"groupcount( 1 where  [0] 5 minute close <  [0] 5 minute vwap),groupcount( 1 where  [0] 5 minute ema(  daily close , 9 ) <  [0] 5 minute ema(  daily close , 20 )),groupcount( 1 where  [0] 5 minute volume >  (  [0] 5 minute sma(  daily volume , 20 ) *  4 )),groupcount( 1 where  [0] 5 minute rsi( 14 ) >  25),groupcount( 1 where  [0] 5 minute rsi( 14 ) <  35),groupcount( 1 where  [0] 5 minute close <  (  [0] 5 minute open *  0.995 )),groupcount( 1 where  [0] 5 minute close <  (  1 day ago close *  0.98 )),groupcount( 1 where  [0] 5 minute close >  50),groupcount( 1 where  market cap >  1000),groupcount( 1 where  [0] 5 minute close <  [0] 5 minute open),groupcount( 1 where  [0] 5 minute open >  [0] 5 minute close),groupcount( 1 where  [0] 5 minute close <  [-1] 5 minute open),groupcount( 1 where  [0] 5 minute open >  [-1] 5 minute close)","column_clause":" Daily Close as 'scan-column-default-close',  Daily \"close - 1 candle ago close / 1 candle ago close * 100\" as 'scan-column-default-percent-change', filternumber( daily close >  1 day ago close,1) as 'default-percent-change-conditional-filters-color',  Daily Volume as 'scan-column-default-volume'"}""",
    },
    "INTRADAY BUY": {
        "mode": "intraday",
        "scan_clause": """{( {cash} (  [0] 5 minute ema(  daily close , 9 ) >  [0] 5 minute ema(  daily close , 20 ) and  [0] 5 minute volume >  [0] 5 minute sma(  daily volume , 20 ) *  4 and  [0] 5 minute rsi( 14 ) >  65 and  [0] 5 minute rsi( 14 ) <  75 and  [0] 5 minute close >  [0] 5 minute open *  1.005 and  [0] 5 minute close >  1 day ago close *  1.02 and  [0] 5 minute close >  100 and  market cap >  1000 and  [0] 5 minute close >  [0] 5 minute max( 15 ,  daily high ) ) )","debug_clause":"groupcount( 1 where  [0] 5 minute ema(  daily close , 9 ) >  [0] 5 minute ema(  daily close , 20 )),groupcount( 1 where  [0] 5 minute volume >  [0] 5 minute sma(  daily volume , 20 ) *  4),groupcount( 1 where  [0] 5 minute rsi( 14 ) >  65),groupcount( 1 where  [0] 5 minute rsi( 14 ) <  75),groupcount( 1 where  [0] 5 minute close >  [0] 5 minute open *  1.005),groupcount( 1 where  [0] 5 minute close >  1 day ago close *  1.02),groupcount( 1 where  [0] 5 minute close >  100),groupcount( 1 where  market cap >  1000),groupcount( 1 where  [0] 5 minute close >  [0] 5 minute max( 15 ,  daily high ))","column_clause":" Daily Close as 'scan-column-default-close',  Daily \"close - 1 candle ago close / 1 candle ago close * 100\" as 'scan-column-default-percent-change', filternumber( daily close >  1 day ago close,1) as 'default-percent-change-conditional-filters-color',  Daily Volume as 'scan-column-default-volume'"}""",
    },
    "SWING LONGTERM QUALITY BREAKOUT": {
        "mode": "daily",
        "scan_clause": """{"( {cash} (  daily close >  100 and  daily volume >  200000 and  market cap >  2000 and  daily close >  daily sma(  daily close , 200 ) and  daily ema(  daily close , 50 ) >  daily ema(  daily close , 200 ) and  daily close >  daily ema(  daily close , 50 ) and  daily close >  1 day ago high and  daily volume >  daily sma(  daily volume , 20 ) *  1.5 and  daily rsi( 14 ) >  50 and  daily rsi( 14 ) <  70 and  daily adx( 14 ) >  25 and  daily close >  daily open and  daily macd histogram( 26 , 12 , 9 ) >  0 and  1 day ago macd histogram( 26 , 12 , 9 ) <  0 and  daily close >  daily vwap ) )","debug_clause":"groupcount( 1 where  daily close >  100),groupcount( 1 where  daily volume >  200000),groupcount( 1 where  market cap >  2000),groupcount( 1 where  daily close >  daily sma(  daily close , 200 )),groupcount( 1 where  daily ema(  daily close , 50 ) >  daily ema(  daily close , 200 )),groupcount( 1 where  daily close >  daily ema(  daily close , 50 )),groupcount( 1 where  daily close >  1 day ago high),groupcount( 1 where  daily volume >  daily sma(  daily volume , 20 ) *  1.5),groupcount( 1 where  daily rsi( 14 ) >  50),groupcount( 1 where  daily rsi( 14 ) <  70),groupcount( 1 where  daily adx( 14 ) >  25),groupcount( 1 where  daily close >  daily open),groupcount( 1 where  daily macd histogram( 26 , 12 , 9 ) >  0),groupcount( 1 where  1 day ago macd histogram( 26 , 12 , 9 ) <  0),groupcount( 1 where  daily close >  daily vwap)","column_clause":" Daily Close as 'scan-column-default-close',  Daily \"close - 1 candle ago close / 1 candle ago close * 100\" as 'scan-column-default-percent-change', filternumber( daily close >  1 day ago close,1) as 'default-percent-change-conditional-filters-color',  Daily Volume as 'scan-column-default-volume'"}""",
    },
    "SWING PULLBACK-TO-REVERSAL": {
        "mode": "daily",
        "scan_clause": """{"( {cash} (  daily close >  100 and  daily close >  daily sma(  daily close , 200 ) and  daily ema(  daily close , 20 ) >  daily ema(  daily close , 50 ) and  3 days ago rsi( 14 ) <  35 and  daily rsi( 14 ) >  45 and  daily rsi( 14 ) >  1 day ago rsi( 14 ) and  daily close >  (  daily open *  1.02 ) and  daily close >  daily sma(  daily close , 20 ) and  daily volume >  (  daily sma(  daily volume , 20 ) *  2 ) and  daily volume >  (  1 day ago volume *  1.5 ) and  daily close >  daily vwap ) )","debug_clause":"groupcount( 1 where  daily close >  100),groupcount( 1 where  daily close >  daily sma(  daily close , 200 )),groupcount( 1 where  daily ema(  daily close , 20 ) >  daily ema(  daily close , 50 )),groupcount( 1 where  3 days ago rsi( 14 ) <  35),groupcount( 1 where  daily rsi( 14 ) >  45),groupcount( 1 where  daily rsi( 14 ) >  1 day ago rsi( 14 )),groupcount( 1 where  daily close >  (  daily open *  1.02 )),groupcount( 1 where  daily close >  daily sma(  daily close , 20 )),groupcount( 1 where  daily volume >  (  daily sma(  daily volume , 20 ) *  2 )),groupcount( 1 where  daily volume >  (  1 day ago volume *  1.5 )),groupcount( 1 where  daily close >  daily vwap)","column_clause":" Daily Close as 'scan-column-default-close',  Daily \"close - 1 candle ago close / 1 candle ago close * 100\" as 'scan-column-default-percent-change', filternumber( daily close >  1 day ago close,1) as 'default-percent-change-conditional-filters-color',  Daily Volume as 'scan-column-default-volume'"}""",
    },
}


def get_ist_now() -> datetime:
    return datetime.now(IST)


def is_market_open_ist(now_ist: datetime) -> bool:
    if now_ist.weekday() >= 5:
        return False
    current_mins = now_ist.hour * 60 + now_ist.minute
    return (9 * 60 + 15) <= current_mins <= (15 * 60 + 35)


def normalize_scan_clause(raw_clause: str) -> str:
    text = (raw_clause or "").strip()

    # {"( {cash} ... )","debug_clause":...,"column_clause":...} வடிவத்தை சரிசெய்தல்
    if text.startswith("{") and '"debug_clause"' in text:
        m = re.match(r'^\{\s*"(\(\s*\{cash\}.*?\))"\s*,\s*"debug_clause"', text, re.S)
        if m:
            text = m.group(1)

    # கடைசியில் உள்ள அதிகப்படியான ) / JSON எச்சங்களை நீக்குதல்
    text = re.sub(r'"\s*\}\s*\)?\s*$', "", text)
    if text.startswith('"') and text.endswith('"'):
        try:
            text = json.loads(text)
        except Exception:
            text = text.strip('"')

    return re.sub(r"\s+", " ", text).strip()


def fetch_chartink_results(scan_clause: str, retries: int = 2, debug: bool = True) -> pd.DataFrame:
    clean_clause = normalize_scan_clause(scan_clause)
    if not clean_clause:
        return pd.DataFrame()

    last_err = None
    xhr_headers = {
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "Origin": "https://chartink.com",
        "Referer": CHARTINK_URL,
        "X-Requested-With": "XMLHttpRequest",
    }

    for attempt in range(retries + 1):
        try:
            with requests.Session() as session:
                session.headers.update({
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/124.0.0.0 Safari/537.36"
                    ),
                    "Accept-Language": "en-US,en;q=0.9",
                })

                page = session.get(CHARTINK_URL, timeout=15)
                page.raise_for_status()

                soup = BeautifulSoup(page.text, "html.parser")
                csrf_meta = soup.find("meta", {"name": "csrf-token"})
                csrf_token = csrf_meta.get("content", "").strip() if csrf_meta else ""
                if not csrf_token:
                    raise RuntimeError("CSRF token கிடைக்கவில்லை.")

                headers = {**xhr_headers, "X-CSRF-TOKEN": csrf_token}
                resp = session.post(
                    PROCESS_URL,
                    headers=headers,
                    data={"scan_clause": clean_clause},
                    timeout=20,
                )
                resp.raise_for_status()

                content_type = resp.headers.get("Content-Type", "")
                try:
                    payload = resp.json()
                except ValueError as json_err:
                    snippet = resp.text[:250].replace("\n", " ")
                    raise RuntimeError(f"JSON அல்ல ({content_type}): {snippet}") from json_err

                data = payload.get("data") or []
                if debug and not data:
                    print(
                        f"[Chartink Debug] status={resp.status_code} "
                        f"keys={list(payload.keys())} sample={str(payload)[:200]}"
                    )

                return pd.DataFrame(data) if data else pd.DataFrame()

        except Exception as exc:
            last_err = exc
            if debug:
                print(f"[Chartink Retry {attempt + 1}/{retries + 1}] {exc}")
            if attempt < retries:
                time.sleep(2 * (attempt + 1))

    raise RuntimeError(f"Chartink தரவை எடுக்க முடியவில்லை: {last_err}")


def load_seen_by_strategy(filepath: str, today_str: str) -> dict[str, set[str]]:
    if not os.path.exists(filepath):
        return {}
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict) and raw.get("date") == today_str:
            strategies_map = raw.get("strategies", {})
            if isinstance(strategies_map, dict):
                return {
                    str(k): {str(s).strip() for s in v if str(s).strip()}
                    for k, v in strategies_map.items()
                    if isinstance(v, list)
                }
    except Exception:
        pass
    return {}


def save_seen_by_strategy(filepath: str, today_str: str, seen_map: dict[str, set[str]]) -> None:
    payload = {
        "date": today_str,
        "strategies": {k: sorted(v) for k, v in seen_map.items()},
    }
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def split_telegram_message(lines: list[str], max_chars: int = MAX_TELEGRAM_CHARS) -> list[str]:
    chunks, current, current_len = [], [], 0
    for line in lines:
        add_len = len(line) + (1 if current else 0)
        if current and (current_len + add_len > max_chars):
            chunks.append("\n".join(current))
            current, current_len = [line], len(line)
        else:
            current.append(line)
            current_len += add_len
    if current:
        chunks.append("\n".join(current))
    return chunks


def send_telegram_message(bot_token: str, chat_id: str, text: str) -> None:
    bot_token = (bot_token or "").strip()
    chat_id = (chat_id or "").strip()
    if not bot_token or not chat_id:
        raise ValueError("TELEGRAM_BOT_TOKEN மற்றும் TELEGRAM_CHAT_ID அமைக்கப்படவில்லை.")

    resp = requests.post(
        f"https://api.telegram.org/bot{bot_token}/sendMessage",
        json={
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
        timeout=15,
    )
    if not resp.ok:
        raise RuntimeError(f"Telegram API Error {resp.status_code}: {resp.text}")

def send_telegram_if_matches(strategy_name: str, df: pd.DataFrame, scan_error: str | None = None) -> None:
    if scan_error:
        print(f"[SKIP ALERT] {strategy_name} -> scan_error: {scan_error}")
        return

    if df is None or df.empty:
        return  # 0 stocks: Telegram-க்கு எதுவும் அனுப்ப வேண்டாம்

    lines = [f"📊 *{strategy_name}* ({len(df)} stocks)"]
    for _, row in df.head(15).iterrows():
        symbol = row.get("nsecode") or row.get("symbol") or "N/A"
        price = row.get("close") or row.get("price") or ""
        pct = row.get("per_chg") or row.get("pchange") or ""
        lines.append(f"• `{symbol}` | {price} | {pct}%")

    send_telegram("\n".join(lines))

def run_single_strategy(
    strat_name: str,
    config: dict,
    today_str: str,
    now_ist: datetime,
    seen_map: dict[str, set[str]],
) -> None:
    scan_clause = (config.get("scan_clause") or "").strip()
    mode = config.get("mode", "daily")

    if not scan_clause or scan_clause.startswith("PASTE_"):
        print(f"[{strat_name}] scan_clause இன்னும் அமைக்கப்படவில்லை — skip செய்யப்பட்டது.")
        return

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

    lines = [f"<b>📊 {html.escape(strat_name)}</b> ({html.escape(today_str)})\n"]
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

def format_direct_alert(strategy_name, stocks):
    lines = [f"🚨 *{strategy_name}* ({len(stocks)} stocks)\n"]
    for s in stocks[:20]:
        symbol = s.get("nsecode", "N/A")
        close = s.get("close", 0)
        chg = s.get("per_chg", 0)
        vol = s.get("volume", 0)
        lines.append(f"• `{symbol}` | ₹{close} ({chg:+.2f}%) | Vol: {vol:,}")

    if len(stocks) > 20:
        lines.append(f"\n_...மேலும் {len(stocks) - 20} stocks_")

        return "\n".join(lines)


def main() -> None:
    now_ist = get_ist_now()
    today_str = now_ist.date().isoformat()
    seen_map = load_seen_by_strategy(SEEN_FILE, today_str)

    for idx, (strat_name, config) in enumerate(STRATEGIES.items()):
        run_single_strategy(strat_name, config, today_str, now_ist, seen_map)
        if idx < len(STRATEGIES) - 1:
            time.sleep(1.5)

    save_seen_by_strategy(SEEN_FILE, today_str, seen_map)


if __name__ == "__main__":
    main()
