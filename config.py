# config.py
"""
Nifty 500 + Portfolio scanner configuration.
MY_PORTFOLIO-ஐ தானாக சுத்தம் செய்து NSE குறியீடுகளாக மாற்றுகிறது.
"""

import os
import re

# --- NSE / yfinance ---
CSV_FILE = os.environ.get("CSV_FILE", "ind_nifty500list.csv")
NSE_NIFTY500_URL = "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv"

# --- Scoring (7/7 strict) ---
LT_MIN_SCORE = 7
SWING_MIN_SCORE = 7
MAX_PICKS_PER_TAB = 30

# --- Sleep (rate limit) ---
SLEEP_SECONDS = 0.35

# --- Fallback symbols ---
FALLBACK_SYMBOLS = [
    "RELIANCE", "TCS", "HDFCBANK", "ICICIBANK", "INFY",
    "HINDUNILVR", "ITC", "SBIN", "BHARTIARTL", "LT",
]

# --- Google Sheets / Telegram ---
SPREADSHEET_ID = os.environ.get("GSHEET_ID", "").strip()
GCP_SA_KEY = os.environ.get("GCP_SA_KEY", "").strip()
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

# --- Sheet columns ---
HEADERS = [
    "Symbol", "Name", "Sector", "Price", "Avg Volume",
    "EMA 50", "EMA 200", "RSI (14)", "P/B", "PEG",
    "Dividend %", "Beta", "ROE %", "Debt/Equity",
    "Score", "Failed_Checks", "Updated On",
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

# ============================================================
# PORTFOLIO: கைமுறை பட்டியல் + NSE குறியீடு சரிசெய்தல்
# ============================================================

PORTFOLIO_SYMBOL_FIX = {
    "360 ONE": "360ONE",
    "AMBER ENTERP.": "AMBER",
    "AMBER ENTERP": "AMBER",
    "BAJAJ-AUTO": "BAJAJ-AUTO",
    "BAJAJ AUTO": "BAJAJ-AUTO",
    "BAJAJAUTO": "BAJAJ-AUTO",
    "HEROMOTOR": "HEROMOTOCO",
    "HERO MOTOR": "HEROMOTOCO",
    "AEGIS LOGISTICS": "AEGISLOG",
    "ATHER": "ATHERENERG",
}

MY_PORTFOLIO_RAW = [
    "ITC", "SBIN", "TATAMOTORS", "INFY", "HDFCBANK", "HAL", "TATAPOWER", "NMDC", "RELIANCE", "TCS",
    "SBIN", "BANKBARODA", "CANARABANK", "PFC", "RECLTD", "GILLETTE", "CARTRADE", "NEULANDLAB", "GALLANTT", "360 ONE",
    "NATIONALUM", "Amber Enterp.", "PTCIL", "ACUTAAS", "Aegis Logistics", "HINDZINC", "GODFRYPHLP", "BRIGADE", "MCX", "HSCL",
    "HEROMOTOR", "BAJAJHLDNG", "GRANULES", "OBEROIRLTY", "CHOICEIN", "NETWEB", "BPCL", "CUB", "APLAPOLLO", "MARUTI",
    "IFCI", "Bajaj-auto", "ATHER", "JWL", "POLYCAB", "MINDACORP", "NAVA",
    "VOLTAS", "PIIND", "BIKAJI", "ZYDUSWELL", "LUPIN", "THERMAX", "HBLENGINE", "MMTC", "RADICO", "VEDL", "NACL",
    "GLAXO", "SUNPHARMA", "POLYMED", "MARICO", "ITI", "ATGL",
    "PAYTM", "ETERNAL", "NAVINFLUOR", "DIXON", "AUROPHARMA", "KALYANKJIL", "MSUMI", "THERMAX", "PRESTIGE",
]


def _normalize_symbol(raw: str) -> str:
    s = str(raw).strip().upper()
    if s.endswith(".NS"):
        s = s[:-3]
    return PORTFOLIO_SYMBOL_FIX.get(s, s)


def load_portfolio(raw_list=None) -> list[str]:
    source = raw_list if raw_list is not None else MY_PORTFOLIO_RAW
    cleaned, seen, bad = [], set(), []
    for raw in source:
        sym = _normalize_symbol(raw)
        if not sym:
            continue
        if not re.fullmatch(r"[A-Z0-9&\-]+", sym):
            bad.append(str(raw))
            continue
        if sym in seen:
            continue
        seen.add(sym)
        cleaned.append(sym)
    if bad:
        print(f"⚠️ தவறான வடிவம் (வெளியேற்றப்பட்டது): {bad}")
    return cleaned


MY_PORTFOLIO = load_portfolio()


if __name__ == "__main__":
    print(f"✅ MY_PORTFOLIO: {len(MY_PORTFOLIO)} symbols")
    print(MY_PORTFOLIO)
    print(f"⚠️ Raw: {len(MY_PORTFOLIO_RAW)} → Clean: {len(MY_PORTFOLIO)}")


# config.py-ல் கீழே சேர்க்கவும்

# உங்கள் Source சேனல்களின் ID-கள்
SOURCE_CHANNELS = [
    -1001433580056,
    -1001156134454,
    -1001239146675,
    -1001879109805,
    -1001799055981,
    -1001488098286,
    -1001616926726,
    -1001529711774,
    -1001839163868,
    -1003074099143,
    -1001422168463,
    -1001213817086,
    
]




