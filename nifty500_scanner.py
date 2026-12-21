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

SWING_MIN_SCORE = 5   # 7-இல் குறைந்தது 5 நிபந்தனைகள் pass ஆனால் Swing_Picks-இல் வரும்
LT_MIN_SCORE = 3      # 4-இல் குறைந்தது 3 நிபந்தனைகள் pass ஆனால் LongTerm_Picks-இல் வரும்

NSE_NIFTY500_URL = "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv"

FALLBACK_SYMBOLS = [
    "RELIANCE", "TCS", "HDFCBANK", "ICICIBANK", "INFY",
    "HINDUNILVR", "ITC", "SBIN", "BHARTIARTL", "LT",
]

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


def get_gspread_client():
    creds_dict = json.loads(GCP_SA_KEY)
    creds = Credentials.from_service_account_info(creds_dict, scopes=SCOPES)
    return gspread.authorize(creds)


def _extract_symbols_from_df(df: pd.DataFrame) -> list[str]:
    """CSV DataFrame-இலிருந்து சுத்தமான NSE Symbol பட்டியலை எடுக்கிறது."""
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
    """NSE-இலிருந்து auto-download செய்து cache செய்கிறது; தோல்வியடைந்தால் local/fallback."""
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

        if not info or ("regularMarketPrice" not in info and "currentPrice" not in info):
            return None

        sector = info.get("sector", "") or ""
        is_financial = "Financial" in sector or "Bank" in sector

        return {
            "symbol": symbol,
            "name": info.get("shortName", symbol),
            "sector": sector,
            "is_financial": is_financial,
            "price": info.get("currentPrice") or info.get("regularMarketPrice") or 0,
            "roe": info.get("returnOnEquity"),       # Decimal: 0.15 = 15%
            "pb": info.get("priceToBook"),
            "peg": info.get("pegRatio"),
            "de": info.get("debtToEquity"),          # Percentage: 50 = 0.5x
            "div_yield": info.get("dividendYield"),  # Decimal: 0.01 = 1%
            "beta": info.get("beta"),
            "avg_vol": info.get("averageVolume") or 0,
            "market_cap": info.get("marketCap") or 0,
            "tech": None,
        }
    except Exception as e:
        print(f"Error fetching {symbol}: {e}")
        return None


def compute_technicals(symbol: str):
    """Fetch 1y daily close and compute 50 EMA, 200 EMA, RSI(14)."""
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


def calculate_lt_score(m: dict) -> tuple[int, int, str]:
    roe = m["roe"]
    pb = m["pb"]
    peg = m["peg"]
    de = m["de"]
    is_fin = m["is_financial"]

    checks = {
        "ROE>=15%": roe is not None and roe >= 0.15,
        "PB_ok": pb is not None and (pb <= 3.0 if is_fin else pb <= 5.0),
        "DE<=50%": True if is_fin else (de is not None and de <= 50),
        "PEG_0_1.5": (peg is None) or (0 < peg <= 1.5),
    }
    passed = sum(checks.values())
    failed = [k for k, v in checks.items() if not v]
    return passed, len(checks), ", ".join(failed) if failed else "None"


def calculate_swing_score(m: dict) -> tuple[int, int, str]:
    roe = m["roe"]
    de = m["de"]
    beta = m["beta"]
    vol = m["avg_vol"]
    is_fin = m["is_financial"]
    tech = m.get("tech") or {}

    ema_50 = tech.get("ema_50")
    ema_200 = tech.get("ema_200")
    rsi = tech.get("rsi_14")
    price = m["price"] or tech.get("last_close") or 0

    checks = {
        "Vol>=500k": vol >= 500_000,
        "ROE>=12%": (roe is not None) and (roe >= 0.12),
        "DE<=100%": True if is_fin else (de is not None and de <= 100),
        "Beta_0.8_1.8": (beta is not None) and (0.8 <= beta <= 1.8),
        "EMA50>200": (ema_50 is not None and ema_200 is not None) and (ema_50 > ema_200),
        "Price>EMA50": (ema_50 is not None) and (price > ema_50),
        "RSI_50_70": (rsi is not None) and (50 <= rsi <= 70),
    }
    passed = sum(checks.values())
    failed = [k for k, v in checks.items() if not v]
    return passed, len(checks), ", ".join(failed) if failed else "None"


def format_row(m: dict, scan_date: str, score: int, total: int, failed: str) -> list:
    tech = m.get("tech") or {}
    return [
        m["symbol"],
        m["name"],
        m["sector"],
        round(m["price"] or tech.get("last_close") or 0, 2),
        round(m["avg_vol"]),
        round(tech["ema_50"], 2) if tech.get("ema_50") is not None else "",
        round(tech["ema_200"], 2) if tech.get("ema_200") is not None else "",
        round(tech["rsi_14"], 2) if tech.get("rsi_14") is not None else "",
        scan_date,
        "",  # Reserved J
        "",  # Reserved K
        round(m["pb"], 2) if m["pb"] is not None else "",                     # L: P/B
        round(m["peg"], 2) if m["peg"] is not None else "",                   # M: PEG
        round(m["div_yield"] * 100, 2) if m["div_yield"] is not None else "", # N: Dividend %
        round(m["beta"], 2) if m["beta"] is not None else "",                 # O: Beta
        round(m["roe"] * 100, 2) if m["roe"] is not None else "",             # P: ROE %
        round(m["de"] / 100, 2) if m["de"] is not None else "",               # Q: Debt/Equity
        f"{score}/{total}",                                                   # R: Score
        failed,                                                               # S: Failed_Conditions
    ]


HEADERS = [
    "Symbol", "Name", "Sector", "Price", "Avg Volume",
    "EMA 50", "EMA 200", "RSI (14)", "Updated On", "", "",
    "P/B", "PEG", "Dividend %", "Beta", "ROE %", "Debt/Equity",
    "Score", "Failed_Conditions",
]


def write_to_sheet(gc, tab_name: str, rows: list):
    sh = gc.open_by_key(SPREADSHEET_ID)
    try:
        ws = sh.worksheet(tab_name)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=tab_name, rows="550", cols="22")

    ws.clear()
    ws.update("A1", [HEADERS] + rows)
    print(f"✅ Wrote {len(rows)} rows to '{tab_name}'")


def main():
    if not SPREADSHEET_ID or not GCP_SA_KEY:
        raise ValueError("Missing GSHEET_ID or GCP_SA_KEY environment variables.")

    symbols = load_symbols(CSV_FILE)
    print(f"Scanning {len(symbols)} symbols from {CSV_FILE}...")

    long_term_items = []
    swing_items = []
    scan_date = datetime.now().strftime("%Y-%m-%d")

    for i, sym in enumerate(symbols, start=1):
        m = fetch_stock_metrics(sym)
        if m:
            # Technicals (EMA 50, EMA 200, RSI 14) ippo fetch aagum!
            m["tech"] = compute_technicals(sym)

            lt_score, lt_total, lt_failed = calculate_lt_score(m)
            if lt_score >= LT_MIN_SCORE:
                long_term_items.append((lt_score, format_row(m, scan_date, lt_score, lt_total, lt_failed)))

            sw_score, sw_total, sw_failed = calculate_swing_score(m)
            if sw_score >= SWING_MIN_SCORE:
                swing_items.append((sw_score, format_row(m, scan_date, sw_score, sw_total, sw_failed)))

        if i % 25 == 0:
            print(f"Progress: {i}/{len(symbols)} | LT: {len(long_term_items)} | Swing: {len(swing_items)}")

        time.sleep(0.25)

    # High score stocks mela varra maari sort panrom
    long_term_items.sort(key=lambda x: x[0], reverse=True)
    swing_items.sort(key=lambda x: x[0], reverse=True)

    long_term_picks = [row for _, row in long_term_items]
    swing_picks = [row for _, row in swing_items]

    gc = get_gspread_client()
    write_to_sheet(gc, "LongTerm_Picks", long_term_picks)
    write_to_sheet(gc, "Swing_Picks", swing_picks)
    print("🎉 Done!")


if __name__ == "__main__":
    main()
