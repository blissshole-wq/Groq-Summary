import json
import os
import time
from datetime import datetime
import gspread
import pandas as pd
import yfinance as yf
from google.oauth2.service_account import Credentials

from io import StringIO
import os
import pandas as pd
import requests

# --- CONFIGURATION ---
CSV_FILE = "ind_nifty500list.csv"  # Repo-la indha name-la Nifty 500 CSV vekkavum
SPREADSHEET_ID = os.environ.get("GSHEET_ID", "").strip()
GCP_SA_KEY = os.environ.get("GCP_SA_KEY", "").strip()  # Service Account JSON string

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


def get_gspread_client():
    creds_dict = json.loads(GCP_SA_KEY)
    creds = Credentials.from_service_account_info(creds_dict, scopes=SCOPES)
    return gspread.authorize(creds)


def load_symbols(csv_path: str):
    df = pd.read_csv(csv_path)
    # NSE CSV-la column name 'Symbol' endru irukkum
    col = "Symbol" if "Symbol" in df.columns else df.columns[0]
    return [str(s).strip() for s in df[col].dropna().unique() if str(s).strip()]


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
            "roe": info.get("returnOnEquity"),           # Decimal: 0.15 = 15%
            "pb": info.get("priceToBook"),
            "peg": info.get("pegRatio"),
            "de": info.get("debtToEquity"),              # Percentage: 50 = 0.5x
            "div_yield": info.get("dividendYield"),      # Decimal: 0.01 = 1%
            "beta": info.get("beta"),
            "avg_vol": info.get("averageVolume") or 0,
            "market_cap": info.get("marketCap") or 0,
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
            return None  # 200 EMA-ku minimum 200 candles venum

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


def passes_long_term(m: dict) -> bool:
    roe = m["roe"]
    pb = m["pb"]
    peg = m["peg"]
    de = m["de"]
    is_fin = m["is_financial"]

    if roe is None or roe < 0.15:
        return False
    if pb is None or (pb > 3.0 if is_fin else pb > 5.0):
        return False
    if not is_fin and (de is None or de > 50):
        return False
    if peg is not None and not (0 < peg <= 1.5):
        return False
    return True


def passes_swing(m: dict) -> bool:
    roe = m["roe"]
    de = m["de"]
    beta = m["beta"]
    vol = m["avg_vol"]
    is_fin = m["is_financial"]
    tech = m.get("tech")

    # Fundamental + liquidity checks
    if vol < 500000:
        return False
    if roe is not None and roe < 0.12:
        return False
    if not is_fin and de is not None and de > 100:
        return False
    if beta is not None and not (0.8 <= beta <= 1.8):
        return False

    # Technical checks (50 EMA, 200 EMA, RSI 14)
    if not tech:
        return False
    ema_50 = tech["ema_50"]
    ema_200 = tech["ema_200"]
    rsi = tech["rsi_14"]
    price = m["price"] or tech["last_close"]

    if not (ema_50 > ema_200):
        return False
    if price < ema_50:
        return False
    if rsi is None or not (50 <= rsi <= 70):
        return False

    return True


def format_row(m: dict, scan_date: str):
    return [
        m["symbol"],
        m["name"],
        m["sector"],
        round(m["price"], 2) if m["price"] else "",
        round(m["pb"], 2) if m["pb"] is not None else "",
        round(m["peg"], 2) if m["peg"] is not None else "",
        round(m["div_yield"] * 100, 2) if m["div_yield"] is not None else "",
        round(m["beta"], 2) if m["beta"] is not None else "",
        round(m["roe"] * 100, 2) if m["roe"] is not None else "",
        round(m["de"] / 100, 2) if m["de"] is not None else "",
        int(m["avg_vol"]),
        scan_date,
    ]

NSE_NIFTY500_URL = "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv"

# இணையம்/NSE block ஆனால் குறைந்தபட்சம் ஓடக்கூடிய fallback பட்டியல்
FALLBACK_SYMBOLS = [
    "RELIANCE", "TCS", "HDFCBANK", "ICICIBANK", "INFY",
    "HINDUNILVR", "ITC", "SBIN", "BHARTIARTL", "LT",
]


def _extract_symbols_from_df(df: pd.DataFrame) -> list[str]:
    """CSV DataFrame-இலிருந்து சுத்தமான NSE Symbol பட்டியலை எடுக்கிறது."""
    if df is None or df.empty:
        return []

    # 'Symbol' அல்லது 'SYMBOL' column-ஐக் கண்டறிகிறது
    col = next((c for c in df.columns if str(c).strip().lower() == "symbol"), df.columns[0])
    symbols = []
    for raw in df[col].dropna().unique():
        sym = str(raw).strip().upper()
        # .NS அல்லது தேவையற்ற இடைவெளிகளை நீக்குகிறது
        if sym.endswith(".NS"):
            sym = sym[:-3]
        if sym and sym not in {"SYMBOL", "NAN", "NONE"}:
            symbols.append(sym)
    return symbols

swing_headers = [
    "Symbol", "Name", "Sector", "Price",
    "EMA 50", "EMA 200", "RSI (14)",
    "P/B", "ROE %", "Debt/Equity", "Avg Volume", "Updated On"
]

def format_swing_row(m: dict, scan_date: str):
    t = m["tech"]
    return [
        m["symbol"],
        m["name"],
        m["sector"],
        round(m["price"] or t["last_close"], 2),
        round(t["ema_50"], 2),
        round(t["ema_200"], 2),
        round(t["rsi_14"], 2) if t["rsi_14"] is not None else "",
        round(m["pb"], 2) if m["pb"] is not None else "",
        round(m["roe"] * 100, 2) if m["roe"] is not None else "",
        round(m["de"] / 100, 2) if m["de"] is not None else "",
        int(m["avg_vol"]),
        scan_date,
    ]


def load_symbols(csv_path: str = CSV_FILE, refresh_remote: bool = True) -> list[str]:
    """
    1. refresh_remote=True எனில் NSE-இலிருந்து சமீபத்திய CSV-ஐ auto-download செய்து
       csv_path-இல் cache செய்கிறது (வெற்றி பெற்றால்).
    2. Download தோல்வியடைந்தால் உள்ளூர் (local) csv_path கோப்பைப் படிக்கிறது.
    3. அதுவும் இல்லையென்றால் FALLBACK_SYMBOLS பட்டியலைப் பயன்படுத்துகிறது.
    """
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

            if len(symbols) >= 100:  # முழு Nifty 500 CSV வந்ததா என உறுதி செய்கிறது
                # அடுத்த run-களுக்கு local fallback-ஆக சேமிக்கிறது
                parent = os.path.dirname(csv_path)
                if parent:
                    os.makedirs(parent, exist_ok=True)
                with open(csv_path, "w", encoding="utf-8", newline="") as f:
                    f.write(text)
                print(f"✅ Auto-downloaded {len(symbols)} symbols from NSE → cached at '{csv_path}'")
                return symbols
            else:
                print(f"⚠️ Unexpected NSE CSV row count ({len(symbols)}); falling back to local file.")
        except Exception as e:
            print(f"⚠️ NSE auto-download failed ({e}); falling back to local file.")

    # Local fallback
    if csv_path and os.path.exists(csv_path):
        try:
            df = pd.read_csv(csv_path)
            symbols = _extract_symbols_from_df(df)
            if symbols:
                print(f"📂 Loaded {len(symbols)} symbols from local fallback '{csv_path}'")
                return symbols
        except Exception as e:
            print(f"⚠️ Failed reading local CSV '{csv_path}': {e}")

    # Final safety fallback
    print(f"⚠️ Using built-in FALLBACK_SYMBOLS ({len(FALLBACK_SYMBOLS)} stocks).")
    return list(FALLBACK_SYMBOLS)


def write_to_sheet(gc, tab_name: str, rows: list):
    sh = gc.open_by_key(SPREADSHEET_ID)
    try:
        ws = sh.worksheet(tab_name)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=tab_name, rows="200", cols="15")

    headers = [
        "Symbol", "Name", "Sector", "Price",
        "P/B", "PEG", "Dividend %", "Beta",
        "ROE %", "Debt/Equity", "Avg Volume", "Updated On"
    ]
    ws.clear()
    ws.update("A1", [headers] + rows)
    print(f"✅ Wrote {len(rows)} rows to '{tab_name}'")

def calculate_swing_score(data):
    checks = {
        "Vol>=500k": data.get("avg_volume", 0) >= 500_000,
        "ROE>=12%": data.get("roe", 0) >= 12.0,
        "DE<=100%": data.get("debt_to_equity", 999) <= 100.0,
        "Beta_0.8_1.8": 0.8 <= data.get("beta", 0) <= 1.8,
        "EMA50>200": data.get("ema50", 0) > data.get("ema200", 0),
        "Price>EMA50": data.get("price", 0) > data.get("ema50", 0),
        "RSI_50_70": 50 <= data.get("rsi14", 0) <= 70,
    }
    score = sum(checks.values())
    failed = [k for k, v in checks.items() if not v]
    return score, len(checks), ", ".join(failed) if failed else "None"



def main():
    if not SPREADSHEET_ID or not GCP_SA_KEY:
        raise ValueError("Missing GSHEET_ID or GCP_SA_KEY environment variables.")

    symbols = load_symbols(CSV_FILE)
    print(f"Scanning {len(symbols)} symbols from {CSV_FILE}...")

    long_term_picks = []
    swing_picks = []
    scan_date = datetime.now().strftime("%Y-%m-%d")

    for i, sym in enumerate(symbols, start=1):
        m = fetch_stock_metrics(sym)
        if m:
            if passes_long_term(m):
                long_term_picks.append(format_row(m, scan_date))
            if passes_swing(m):
                swing_picks.append(format_row(m, scan_date))

        if i % 25 == 0:
            print(f"Progress: {i}/{len(symbols)} | LT: {len(long_term_picks)} | Swing: {len(swing_picks)}")
        # Rate-limit avoid panna chinna pause
        time.sleep(0.25)

    gc = get_gspread_client()
    write_to_sheet(gc, "LongTerm_Picks", long_term_picks)
    write_to_sheet(gc, "Swing_Picks", swing_picks)
    print("🎉 Done!")


if __name__ == "__main__":
    main()
