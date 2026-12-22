import json
import os
import time
from datetime import datetime
from io import StringIO

import gspread
import pandas as pd
import requests
import yfinance as yf
from google.oauth2.service_account import Credentials

# --- CONFIGURATION ---
CSV_FILE = "ind_nifty500list.csv"
SPREADSHEET_ID = os.environ.get("GSHEET_ID", "").strip()
GCP_SA_KEY = os.environ.get("GCP_SA_KEY", "").strip()
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

# Strict precision mode: 0 rows vandhaalum noise varaadhu
LT_MIN_SCORE = 7        # 7/7 mandatory
SWING_MIN_SCORE = 7     # 7/7 mandatory
MAX_PICKS_PER_TAB = 30  # None koduthaa all strict matches varum

NSE_NIFTY500_URL = "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv"

FALLBACK_SYMBOLS = [
    "RELIANCE", "TCS", "HDFCBANK", "ICICIBANK", "INFY",
    "HINDUNILVR", "ITC", "SBIN", "BHARTIARTL", "LT",
]

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

HEADERS = [
    "Symbol",        # A (0)
    "Name",          # B (1)
    "Sector",        # C (2)
    "Price",         # D (3)
    "Avg Volume",    # E (4)
    "EMA 50",        # F (5)
    "EMA 200",       # G (6)
    "RSI (14)",      # H (7)
    "P/B",           # I (8)
    "PEG",           # J (9)
    "Dividend %",    # K (10)
    "Beta",          # L (11)
    "ROE %",         # M (12)
    "Debt/Equity",   # N (13)
    "Score",         # O (14)
    "Failed_Checks", # P (15)
    "Updated On",    # Q (16)
]

LT_INDICATOR_KEYS = [
    ("ROE", 12, "%"),
    ("P/B", 8, "x"),
    ("D/E", 13, "x"),
    ("PEG", 9, ""),
    ("Div", 10, "%"),
    ("EMA200", 6, ""),
    ("RSI", 7, ""),
]

SWING_INDICATOR_KEYS = [
    ("Vol", 4, ""),
    ("ROE", 12, "%"),
    ("D/E", 13, "x"),
    ("Beta", 11, ""),
    ("EMA50", 5, ""),
    ("EMA200", 6, ""),
    ("RSI", 7, ""),
]


def get_gspread_client():
    creds_dict = json.loads(GCP_SA_KEY)
    creds = Credentials.from_service_account_info(creds_dict, scopes=SCOPES)
    return gspread.authorize(creds)


def _extract_symbols_from_df(df: pd.DataFrame) -> list[str]:
    if df is None or df.empty:
        return []

    col = next((c for c in df.columns if str(c).strip().lower() == "symbol"), df.columns[0])
    series = df[col]
    if isinstance(series, pd.DataFrame):
        series = series.iloc[:, 0]

    symbols = []
    for raw in series.dropna().unique():
        sym = str(raw).strip().upper()
        if sym.endswith(".NS"):
            sym = sym[:-3]
        if sym and sym not in {"SYMBOL", "NAN", "NONE"}:
            symbols.append(sym)
    return symbols


def load_symbols(csv_path: str = CSV_FILE, refresh_remote: bool = True) -> list[str]:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "text/csv,text/plain,*/*",
        "Referer": "https://www.niftyindices.com/",
    }

    if refresh_remote:
        try:
            resp = requests.get(NSE_NIFTY500_URL, headers=headers, timeout=25)
            resp.raise_for_status()
            text = resp.text.strip()

            df = pd.read_csv(StringIO(text))
            symbols = _extract_symbols_from_df(df)

            if len(symbols) >= 100:
                parent = os.path.dirname(csv_path)
                if parent:
                    os.makedirs(parent, exist_ok=True)
                with open(csv_path, "w", encoding="utf-8", newline="") as f:
                    f.write(text)
                print(f"✅ Auto-downloaded {len(symbols)} symbols from NSE → cached at '{csv_path}'")
                return symbols
            print(f"⚠️ Unexpected NSE CSV row count ({len(symbols)}); falling back to local file.")
        except Exception as e:
            print(f"⚠️ NSE auto-download failed ({e}); falling back to local file.")

    if csv_path and os.path.exists(csv_path):
        try:
            df = pd.read_csv(csv_path)
            symbols = _extract_symbols_from_df(df)
            if symbols:
                print(f"📂 Loaded {len(symbols)} symbols from local fallback '{csv_path}'")
                return symbols
        except Exception as e:
            print(f"⚠️ Failed reading local CSV '{csv_path}': {e}")

    print(f"⚠️ Using built-in FALLBACK_SYMBOLS ({len(FALLBACK_SYMBOLS)} stocks).")
    return list(FALLBACK_SYMBOLS)


def fetch_stock_metrics(symbol: str):
    try:
        ticker = yf.Ticker(f"{symbol}.NS")
        info = ticker.info or {}

        price = info.get("currentPrice") or info.get("regularMarketPrice")
        if not info or price is None:
            return None

        sector = info.get("sector", "") or ""
        is_financial = "Financial" in sector or "Bank" in sector

        return {
            "symbol": symbol,
            "name": info.get("shortName", symbol),
            "sector": sector,
            "is_financial": is_financial,
            "price": float(price),
            "roe": info.get("returnOnEquity"),       # Decimal: 0.15 = 15%
            "pb": info.get("priceToBook"),
            "peg": info.get("pegRatio"),
            "de": info.get("debtToEquity"),          # Percentage: 50 = 0.5x
            "div_yield": info.get("dividendYield"),  # Decimal: 0.01 = 1%
            "beta": info.get("beta"),
            "avg_vol": info.get("averageVolume") or 0,
            "tech": None,
        }
    except Exception as e:
        print(f"Error fetching {symbol}: {e}")
        return None


def compute_technicals(symbol: str):
    try:
        hist = yf.Ticker(f"{symbol}.NS").history(period="1y", interval="1d", auto_adjust=True)
        if hist is None or hist.empty:
            return None

        close = hist["Close"].dropna()
        if len(close) < 200:
            return None

        ema_50 = close.ewm(span=50, adjust=False).mean().iloc[-1]
        ema_200 = close.ewm(span=200, adjust=False).mean().iloc[-1]

        delta = close.diff()
        gain = delta.clip(lower=0)
        loss = -delta.clip(upper=0)
        avg_gain = gain.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
        avg_loss = loss.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()

        rs = avg_gain / avg_loss.replace(0, float("nan"))
        rsi = (100 - (100 / (1 + rs))).iloc[-1]
        if pd.isna(rsi):
            rsi = 100.0 if avg_loss.iloc[-1] == 0 else None

        return {
            "last_close": float(close.iloc[-1]),
            "ema_50": float(ema_50),
            "ema_200": float(ema_200),
            "rsi_14": float(rsi) if rsi is not None else None,
        }
    except Exception as e:
        print(f"Technical error for {symbol}: {e}")
        return None


def evaluate_long_term(m: dict) -> tuple[int, int, str]:
    roe = m["roe"]
    pb = m["pb"]
    peg = m["peg"]
    de = m["de"]
    div_yield = m["div_yield"]
    is_fin = m["is_financial"]
    tech = m.get("tech") or {}

    ema_200 = tech.get("ema_200")
    rsi = tech.get("rsi_14")
    price = m["price"] or tech.get("last_close") or 0

    pb_limit = 2.5 if is_fin else 4.0
    checks = {
        "ROE>=18%": (roe is not None) and (roe >= 0.18),
        f"PB<={pb_limit}": (pb is not None) and (0 < pb <= pb_limit),
        "DE<=30%": True if is_fin else ((de is not None) and (de <= 30)),
        "PEG_0_1.2": (peg is not None) and (0 < peg <= 1.2),
        "Div>=0.5%": (div_yield is not None) and (div_yield >= 0.005),
        "Price>EMA200": (ema_200 is not None) and (price > ema_200),
        "RSI_40_65": (rsi is not None) and (40 <= rsi <= 65),
    }
    passed = sum(checks.values())
    failed = [k for k, ok in checks.items() if not ok]
    return passed, len(checks), ", ".join(failed) if failed else "None"


def evaluate_swing(m: dict) -> tuple[int, int, str]:
    roe = m["roe"]
    de = m["de"]
    beta = m["beta"]
    vol = m["avg_vol"] or 0
    is_fin = m["is_financial"]
    tech = m.get("tech") or {}

    ema_50 = tech.get("ema_50")
    ema_200 = tech.get("ema_200")
    rsi = tech.get("rsi_14")
    price = m["price"] or tech.get("last_close") or 0

    checks = {
        "Vol>=500k": vol >= 500_000,
        "ROE>=12%": (roe is not None) and (roe >= 0.12),
        "DE<=100%": True if is_fin else ((de is not None) and (de <= 100)),
        "Beta_0.8_1.8": (beta is not None) and (0.8 <= beta <= 1.8),
        "EMA50>200": (ema_50 is not None and ema_200 is not None) and (ema_50 > ema_200),
        "Price>EMA50": (ema_50 is not None) and (price > ema_50),
        "RSI_50_70": (rsi is not None) and (50 <= rsi <= 70),
    }
    passed = sum(checks.values())
    failed = [k for k, ok in checks.items() if not ok]
    return passed, len(checks), ", ".join(failed) if failed else "None"


def format_row(m: dict, scan_date: str, score: int, total: int, failed: str) -> list:
    tech = m.get("tech") or {}
    return [
        m["symbol"],
        m["name"],
        m["sector"],
        round(m["price"] or tech.get("last_close") or 0, 2),
        int(m["avg_vol"] or 0),
        round(tech["ema_50"], 2) if tech.get("ema_50") is not None else "",
        round(tech["ema_200"], 2) if tech.get("ema_200") is not None else "",
        round(tech["rsi_14"], 2) if tech.get("rsi_14") is not None else "",
        round(m["pb"], 2) if m["pb"] is not None else "",
        round(m["peg"], 2) if m["peg"] is not None else "",
        round(m["div_yield"] * 100, 2) if m["div_yield"] is not None else "",
        round(m["beta"], 2) if m["beta"] is not None else "",
        round(m["roe"] * 100, 2) if m["roe"] is not None else "",
        round(m["de"] / 100, 2) if m["de"] is not None else "",
        f"{score}/{total}",
        failed,
        scan_date,
    ]


def read_previous_rows(gc, tab_name: str) -> list[list]:
    """Sheet-ஐ clear செய்வதற்கு முன் முந்தைய snapshot-ஐப் படிக்கும்."""
    sh = gc.open_by_key(SPREADSHEET_ID)
    try:
        ws = sh.worksheet(tab_name)
        vals = ws.get_all_values()
        return vals[1:] if len(vals) > 1 else []
    except gspread.WorksheetNotFound:
        return []


def write_to_sheet(gc, tab_name: str, rows: list):
    sh = gc.open_by_key(SPREADSHEET_ID)
    try:
        ws = sh.worksheet(tab_name)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=tab_name, rows="550", cols=str(len(HEADERS) + 2))

    ws.clear()
    ws.update("A1", [HEADERS] + rows)
    print(f"✅ Wrote {len(rows)} rows to '{tab_name}'")


def _try_float(val) -> float | None:
    try:
        s = str(val).replace("%", "").replace(",", "").strip()
        if not s:
            return None
        return float(s)
    except Exception:
        return None


def _fmt_delta(prev_s: str, curr_s: str, suffix: str = "") -> str:
    p = _try_float(prev_s)
    c = _try_float(curr_s)
    if p is None or c is None:
        return ""
    diff = c - p
    if abs(diff) < 1e-6:
        return ""
    sign = "+" if diff > 0 else ""
    return f"{sign}{diff:.2f}{suffix}"


def _seven_indicator_changes(prev_row: list, curr_row: list, indicator_keys: list) -> list[str]:
    changes = []

    # Price (col 3)
    p_price = prev_row[3] if len(prev_row) > 3 else ""
    c_price = curr_row[3] if len(curr_row) > 3 else ""
    d_price = _fmt_delta(p_price, c_price, "")
    if d_price:
        changes.append(f"Price {d_price}")

    for label, idx, suffix in indicator_keys:
        p_val = prev_row[idx] if len(prev_row) > idx else ""
        c_val = curr_row[idx] if len(curr_row) > idx else ""

        p_num = _try_float(p_val)
        c_num = _try_float(c_val)
        if p_num is not None and c_num is not None and abs(c_num - p_num) < 1e-6:
            continue
        if str(p_val).strip() == str(c_val).strip():
            continue

        delta = _fmt_delta(p_val, c_val, suffix)
        if delta:
            changes.append(f"{label} {p_val}→{c_val} ({delta})")
        else:
            changes.append(f"{label} {p_val}→{c_val}")

    return changes


def build_7ind_diff_section(
    tab_name: str,
    prev_rows: list[list],
    curr_rows: list[list],
    indicator_keys: list,
    current_failed_map: dict,
    scan_date: str,
    skip_if_no_diff: bool = False,
) -> str:
    prev_map = {str(r[0]).strip(): r for r in prev_rows if r and str(r[0]).strip()}
    curr_map = {str(r[0]).strip(): r for r in curr_rows if r and str(r[0]).strip()}

    new_syms = [s for s in curr_map if s not in prev_map]
    repeat_syms = [s for s in curr_map if s in prev_map]
    dropped_syms = [s for s in prev_map if s not in curr_map]

    repeat_with_changes = []
    repeat_unchanged = []
    for s in repeat_syms:
        ch = _seven_indicator_changes(prev_map[s], curr_map[s], indicator_keys)
        if ch:
            repeat_with_changes.append((s, ch))
        else:
            repeat_unchanged.append(s)

    if skip_if_no_diff and not new_syms and not dropped_syms and not repeat_with_changes:
        return f"📊 *{tab_name}* (`{scan_date}`) | Active: {len(curr_map)} — மாற்றம் இல்லை"

    if not curr_map and not dropped_syms:
        return f"📊 *{tab_name}* (`{scan_date}`) | Active: 0 — matches இல்லை"

    lines = [f"📊 *{tab_name}* (`{scan_date}`) | Active: {len(curr_map)} | 7-Ind Diff"]

    if new_syms:
        lines.append(f"🆕 *New ({len(new_syms)} — 7/7 pass):*")
        for s in new_syms[:10]:
            r = curr_map[s]
            lines.append(
                f"  • `{s}` ₹{r[3]} | EMA200 {r[6]} | RSI {r[7]} | PEG {r[9]} | Div {r[10]}% | ROE {r[12]}% | D/E {r[13]}"
            )

    if repeat_with_changes:
        lines.append(f"🔁 *Repeat ({len(repeat_with_changes)}) — ஏன் மீண்டும் வந்தது (7-Ind மாற்றம்):*")
        for s, ch in repeat_with_changes[:10]:
            lines.append(f"  • `{s}` (still 7/7): " + ", ".join(ch[:6]))

    if repeat_unchanged:
        lines.append(
            f"⏸ *Unchanged 7/7 ({len(repeat_unchanged)}):* "
            + ", ".join(f"`{s}`" for s in repeat_unchanged[:10])
        )

    if dropped_syms:
        lines.append(f"❌ *Dropped ({len(dropped_syms)}) — இன்று வராத காரணம்:*")
        for s in dropped_syms[:10]:
            p = prev_map[s]
            reason = current_failed_map.get(s)
            if reason:
                lines.append(f"  • `{s}` (prev ₹{p[3]}, RSI {p[7]}) — *Fail:* {reason}")
            else:
                lines.append(
                    f"  • `{s}` (prev ₹{p[3]}, RSI {p[7]}, EMA200 {p[6]}) — 7/7 miss / data fetch failed"
                )

    return "\n".join(lines)


def send_combined_7ind_alert(sections: list[str]) -> None:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("⚠️ TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID இல்லை — combined alert skipped.")
        return

    payload_text = "\n\n".join(s for s in sections if s).strip()
    if not payload_text:
        return

    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
            json={
                "chat_id": TELEGRAM_CHAT_ID,
                "text": payload_text[:4000],
                "parse_mode": "Markdown",
                "disable_web_page_preview": True,
            },
            timeout=15,
        )
        resp.raise_for_status()
        print("📨 Combined 7-Ind diff Telegram alert sent.")
    except Exception as e:
        print(f"⚠️ Combined Telegram alert failed: {e}")



def main():
    if not SPREADSHEET_ID or not GCP_SA_KEY:
        raise ValueError("Missing GSHEET_ID or GCP_SA_KEY environment variables.")

    symbols = load_symbols(CSV_FILE)
    print(f"Scanning {len(symbols)} symbols from {CSV_FILE}...")

    long_term_items = []
    swing_items = []
    lt_failed_map = {}
    sw_failed_map = {}
    scan_date = datetime.now().strftime("%Y-%m-%d")

    for i, sym in enumerate(symbols, start=1):
        m = fetch_stock_metrics(sym)
        if m:
            m["tech"] = compute_technicals(sym)

            lt_score, lt_total, lt_failed = evaluate_long_term(m)
            lt_failed_map[sym] = f"{lt_score}/{lt_total} ({lt_failed})"
            if lt_score >= LT_MIN_SCORE:
                long_term_items.append((lt_score, m["avg_vol"], format_row(m, scan_date, lt_score, lt_total, lt_failed)))

            sw_score, sw_total, sw_failed = evaluate_swing(m)
            sw_failed_map[sym] = f"{sw_score}/{sw_total} ({sw_failed})"
            if sw_score >= SWING_MIN_SCORE:
                swing_items.append((sw_score, m["avg_vol"], format_row(m, scan_date, sw_score, sw_total, sw_failed)))

        if i % 25 == 0:
            print(f"Progress: {i}/{len(symbols)} | LT: {len(long_term_items)} | Swing: {len(swing_items)}")

        time.sleep(0.25)

    long_term_items.sort(key=lambda x: (x[0], x[1]), reverse=True)
    swing_items.sort(key=lambda x: (x[0], x[1]), reverse=True)

    long_term_picks = [row for _, _, row in long_term_items]
    swing_picks = [row for _, _, row in swing_items]

    if MAX_PICKS_PER_TAB is not None:
        long_term_picks = long_term_picks[:MAX_PICKS_PER_TAB]
        swing_picks = swing_picks[:MAX_PICKS_PER_TAB]

    gc = get_gspread_client()
    prev_lt_rows = read_previous_rows(gc, "LongTerm_Picks")
    prev_sw_rows = read_previous_rows(gc, "Swing_Picks")

    write_to_sheet(gc, "LongTerm_Picks", long_term_picks)
    write_to_sheet(gc, "Swing_Picks", swing_picks)

    send_7ind_diff_alert(
        "LongTerm_Picks",
        prev_lt_rows,
        long_term_picks,
        LT_INDICATOR_KEYS,
        lt_failed_map,
        scan_date,
        skip_if_no_diff=False,
    )
    send_7ind_diff_alert(
        "Swing_Picks",
        prev_sw_rows,
        swing_picks,
        SWING_INDICATOR_KEYS,
        sw_failed_map,
        scan_date,
        skip_if_no_diff=True,
    )
        lt_section = build_7ind_diff_section(
        "LongTerm_Picks",
        prev_lt_rows,
        long_term_picks,
        LT_INDICATOR_KEYS,
        lt_failed_map,
        scan_date,
        skip_if_no_diff=False,
    )
    sw_section = build_7ind_diff_section(
        "Swing_Picks",
        prev_sw_rows,
        swing_picks,
        SWING_INDICATOR_KEYS,
        sw_failed_map,
        scan_date,
        skip_if_no_diff=False,  # Swing-இல் மாற்றம் இல்லாவிட்டாலும் ஒரே message-இல் காட்டும்
    )
    send_combined_7ind_alert([lt_section, sw_section])
   
    print("🎉 Done!")


if __name__ == "__main__":
    main()
