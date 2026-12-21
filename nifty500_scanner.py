import json
import os
import time
from datetime import datetime
import gspread
import pandas as pd
import yfinance as yf
from google.oauth2.service_account import Credentials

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

    if vol < 500000:
        return False
    if roe is not None and roe < 0.12:
        return False
    if not is_fin and de is not None and de > 100:
        return False
    if beta is not None and not (0.8 <= beta <= 1.8):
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
