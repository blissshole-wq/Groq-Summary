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

# ============================================================
# CONFIGURATION
# ============================================================
CSV_FILE = "ind_nifty500list.csv"
SPREADSHEET_ID = os.environ.get("GSHEET_ID", "").strip()
GCP_SA_KEY = os.environ.get("GCP_SA_KEY", "").strip()
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

NSE_NIFTY500_URL = "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv"
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

# Sheet Names
SHEET_ALL_SCAN = "STRICT_MASTER_SCAN"
SHEET_BUYABLE = "STRICT_TOP_PICKS"

HEADERS = [
    "Symbol", "Name", "Sector", "Price", "Avg Volume",
    "EMA 50", "EMA 200", "RSI (14)",
    "P/E", "P/B", "PEG", "Dividend %", "Beta",
    "ROE %", "Operating Margin %", "Debt/Equity",
    "Current Ratio", "Interest Coverage",
    "Net Income", "Operating Cash Flow", "OCF/NI Ratio",
    "Entry Price", "Stop Loss", "Target 1", "Target 2",
    "Passed Checks", "Failed Checks", "Decision", "Reasons", "Updated On"
]


# ============================================================
# HELPERS
# ============================================================
def to_float(v):
    try:
        if v is None:
            return None
        s = str(v).replace("%", "").replace(",", "").strip()
        if s == "" or s.lower() in ("nan", "none", "n/a"):
            return None
        return float(s)
    except Exception:
        return None


def safe_div(a, b):
    if a is None or b is None or b == 0:
        return None
    return a / b


def get_gspread_client():
    creds_dict = json.loads(GCP_SA_KEY)
    creds = Credentials.from_service_account_info(creds_dict, scopes=SCOPES)
    return gspread.authorize(creds)


def _extract_symbols_from_df(df):
    if df is None or df.empty:
        return []
    col = next((c for c in df.columns if str(c).strip().lower() == "symbol"), df.columns[0])
    series = df[col]
    if isinstance(series, pd.DataFrame):
        series = series.iloc[:, 0]
    out = []
    for raw in series.dropna().unique():
        sym = str(raw).strip().upper().replace(".NS", "")
        if sym and sym not in {"SYMBOL", "NAN", "NONE"}:
            out.append(sym)
    return out


def load_symbols(csv_path=CSV_FILE):
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://www.niftyindices.com/",
    }
    try:
        r = requests.get(NSE_NIFTY500_URL, headers=headers, timeout=25)
        r.raise_for_status()
        df = pd.read_csv(StringIO(r.text))
        syms = _extract_symbols_from_df(df)
        if len(syms) >= 100:
            with open(csv_path, "w", encoding="utf-8") as f:
                f.write(r.text)
            print(f"✅ Downloaded {len(syms)} NSE symbols")
            return syms
    except Exception as e:
        print(f"⚠️ NSE download failed: {e}")

    if os.path.exists(csv_path):
        try:
            df = pd.read_csv(csv_path)
            syms = _extract_symbols_from_df(df)
            if syms:
                print(f"📂 Loaded {len(syms)} symbols from local")
                return syms
        except Exception as e:
            print(f"⚠️ Local CSV failed: {e}")

    raise RuntimeError("Unable to load Nifty 500 symbol list.")


# ============================================================
# DATA FETCH (yfinance)
# ============================================================
def _latest(df, row_name):
    try:
        if df is None or df.empty:
            return None
        if row_name in df.index:
            val = df.loc[row_name].iloc[0]
            return float(val) if pd.notna(val) else None
    except Exception:
        return None
    return None


def fetch_all(symbol):
    try:
        ticker = yf.Ticker(f"{symbol}.NS")
        info = ticker.info or {}
        price = info.get("currentPrice") or info.get("regularMarketPrice") or info.get("regularMarketPreviousClose")
        if not price or price <= 0:
            return None

        sector = info.get("sector", "") or ""
        is_fin = ("Financial" in sector) or ("Bank" in sector)

        # Financial Statements
        fin = ticker.financials
        bs = ticker.balance_sheet
        cf = ticker.cashflow

        revenue = _latest(fin, "Total Revenue")
        net_inc = _latest(fin, "Net Income")
        assets = _latest(bs, "Total Assets")
        equity = _latest(bs, "Stockholders Equity")
        ocf = _latest(cf, "Operating Cash Flow")

        ocf_ni_ratio = safe_div(ocf, net_inc)

        # Technicals (1y daily)
        hist = ticker.history(period="1y", interval="1d", auto_adjust=True)
        ema_50 = ema_200 = rsi = atr = None
        last_close = None
        if hist is not None and not hist.empty and "Close" in hist:
            close = hist["Close"].dropna()
            high = hist["High"].dropna()
            low = hist["Low"].dropna()
            if len(close) >= 200:
                ema_50 = float(close.ewm(span=50, adjust=False).mean().iloc[-1])
                ema_200 = float(close.ewm(span=200, adjust=False).mean().iloc[-1])

                delta = close.diff()
                gain = delta.clip(lower=0)
                loss = -delta.clip(upper=0)
                ag = gain.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
                al = loss.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
                rs = ag / al.replace(0, float("nan"))
                rsi_val = (100 - (100 / (1 + rs))).iloc[-1]
                rsi = float(rsi_val) if pd.notna(rsi_val) else None

                # ATR (14) for Stop Loss & Targets
                tr = pd.concat([
                    high - low,
                    (high - close.shift()).abs(),
                    (low - close.shift()).abs()
                ], axis=1).max(axis=1)
                atr = float(tr.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean().iloc[-1])

                last_close = float(close.iloc[-1])

        # Fundamental Ratios from info
        roe = info.get("returnOnEquity")
        op_margin = info.get("operatingMargins")
        de = info.get("debtToEquity")
        cur_ratio = info.get("currentRatio")
        pe = info.get("trailingPE")
        pb = info.get("priceToBook")
        peg = info.get("pegRatio")
        div_yield = info.get("dividendYield")
        beta = info.get("beta")
        avg_vol = info.get("averageVolume") or 0

        # Interest Coverage = EBIT / Interest Expense
        ebit = _latest(fin, "EBIT") or _latest(fin, "Operating Income")
        int_exp = _latest(fin, "Interest Expense")
        int_cov = safe_div(ebit, abs(int_exp)) if int_exp else None

        return {
            "symbol": symbol,
            "name": info.get("shortName", symbol),
            "sector": sector,
            "is_fin": is_fin,
            "price": float(price),
            "avg_vol": float(avg_vol),
            "ema_50": ema_50,
            "ema_200": ema_200,
            "rsi": rsi,
            "atr": atr,
            "pe": pe,
            "pb": pb,
            "peg": peg,
            "div_yield": div_yield,
            "beta": beta,
            "roe": roe,
            "op_margin": op_margin,
            "de": de,
            "cur_ratio": cur_ratio,
            "int_cov": int_cov,
            "revenue": revenue,
            "net_inc": net_inc,
            "ocf": ocf,
            "ocf_ni_ratio": ocf_ni_ratio,
            "last_close": last_close,
        }
    except Exception as e:
        print(f"❌ {symbol}: {e}")
        return None


# ============================================================
# ULTRA-STRICT 14/14 FILTER
# ============================================================
def strict_14_filter(m):
    roe = m["roe"]
    pb = m["pb"]
    peg = m["peg"]
    de = m["de"]
    div_y = m["div_yield"]
    beta = m["beta"]
    pe = m["pe"]
    ema50 = m["ema_50"]
    ema200 = m["ema_200"]
    rsi = m["rsi"]
    price = m["price"] or m["last_close"] or 0
    ocf_ni = m["ocf_ni_ratio"]
    op_margin = m["op_margin"]
    cur_ratio = m["cur_ratio"]
    int_cov = m["int_cov"]
    is_fin = m["is_fin"]

    pb_limit = 2.5 if is_fin else 4.0
    de_limit = 100 if is_fin else 30

    checks = {
        # 1. Core 7/7 long-term checks
        "ROE>=18%":       roe is not None and roe >= 0.18,
        "PB<=limit":      pb is not None and 0 < pb <= pb_limit,
        "DE<=limit":      de is not None and de <= de_limit,
        "PEG_0_1.2":      peg is not None and 0 < peg <= 1.2,
        "Div>=0.5%":      div_y is not None and div_y >= 0.005,
        "Price>EMA200":   ema200 is not None and price > ema200,
        "RSI_45_65":      rsi is not None and 45 <= rsi <= 65,

        # 2. Trend & Quality
        "EMA50>EMA200":   ema50 is not None and ema200 is not None and ema50 > ema200,
        "PE<=25":         pe is not None and 0 < pe <= 25,
        "OpMargin>=10%":  op_margin is not None and op_margin >= 0.10,
        "CurRatio>=1.2":  cur_ratio is not None and cur_ratio >= 1.2,
        "IntCov>=3x":     int_cov is not None and int_cov >= 3.0,

        # 3. OCF/NI & Net Income (மிக முக்கியம்)
        "OCF/NI>=0.8":    ocf_ni is not None and ocf_ni >= 0.8,
        "NetIncome>0":    m["net_inc"] is not None and m["net_inc"] > 0,
    }

    passed = sum(checks.values())
    total = len(checks)
    failed = [k for k, ok in checks.items() if not ok]
    return passed, total, failed


# ============================================================
# ENTRY / SL / TARGET CALCULATION
# ============================================================
def build_trade_plan(m):
    price = m["price"] or m["last_close"] or 0
    atr = m["atr"] or (price * 0.02)
    ema50 = m["ema_50"] or price

    entry = round(price, 2)
    # Trailing / Initial SL: max(EMA50 - 0.5 ATR, price - 2.5 ATR)
    sl_ema = ema50 - 0.5 * atr
    sl_atr = price - 2.5 * atr
    stop_loss = round(max(sl_ema, sl_atr), 2)
    if stop_loss >= entry:
        stop_loss = round(entry * 0.94, 2)

    risk = entry - stop_loss
    t1 = round(entry + 1.5 * risk, 2)
    t2 = round(entry + 2.5 * risk, 2)
    return entry, stop_loss, t1, t2


def build_reasons(m):
    reasons = []
    if m["roe"] and m["roe"] >= 0.20:
        reasons.append(f"ROE {round(m['roe']*100,1)}%")
    if m["op_margin"] and m["op_margin"] >= 0.15:
        reasons.append(f"OpMargin {round(m['op_margin']*100,1)}%")
    if m["peg"] and 0 < m["peg"] <= 1:
        reasons.append(f"PEG {round(m['peg'],2)}")
    if m["pb"] and m["pb"] <= 2.5:
        reasons.append(f"P/B {round(m['pb'],2)}")
    if m["ocf_ni_ratio"] and m["ocf_ni_ratio"] >= 1.0:
        reasons.append(f"OCF/NI {round(m['ocf_ni_ratio'],2)} (Real cash)")
    if m["de"] is not None and m["de"] <= 30:
        reasons.append(f"Low Debt (D/E {round(m['de']/100,2)})")
    if m["ema_50"] and m["ema_200"] and m["price"] > m["ema_50"] > m["ema_200"]:
        reasons.append("Price>EMA50>EMA200")
    return "; ".join(reasons) if reasons else "Strict Confluence"


def format_row(m, passed, total, failed, entry, sl, t1, t2, scan_date):
    ocf_ni = m["ocf_ni_ratio"]
    return [
        m["symbol"], m["name"], m["sector"],
        round(m["price"], 2), int(m["avg_vol"]),
        round(m["ema_50"], 2) if m["ema_50"] else "",
        round(m["ema_200"], 2) if m["ema_200"] else "",
        round(m["rsi"], 2) if m["rsi"] else "",
        round(m["pe"], 2) if m["pe"] else "",
        round(m["pb"], 2) if m["pb"] else "",
        round(m["peg"], 2) if m["peg"] else "",
        round(m["div_yield"] * 100, 2) if m["div_yield"] else "",
        round(m["beta"], 2) if m["beta"] else "",
        round(m["roe"] * 100, 2) if m["roe"] else "",
        round(m["op_margin"] * 100, 2) if m["op_margin"] else "",
        round(m["de"] / 100, 2) if m["de"] is not None else "",
        round(m["cur_ratio"], 2) if m["cur_ratio"] else "",
        round(m["int_cov"], 2) if m["int_cov"] else "",
        int(m["net_inc"]) if m["net_inc"] else "",
        int(m["ocf"]) if m["ocf"] else "",
        round(ocf_ni, 2) if ocf_ni is not None else "",
        entry, sl, t1, t2,
        f"{passed}/{total}",
        ", ".join(failed) if failed else "None",
        "BUYABLE" if passed == total else "WATCH",
        build_reasons(m),
        scan_date,
    ]


# ============================================================
# WRITE SHEET (STRICT_MASTER_SCAN & STRICT_TOP_PICKS)
# ============================================================
def write_sheet(gc, tab_name, rows):
    sh = gc.open_by_key(SPREADSHEET_ID)
    try:
        ws = sh.worksheet(tab_name)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=tab_name, rows="600", cols=str(len(HEADERS) + 3))
    ws.clear()
    
    # தரவை எழுதுதல்
    ws.update("A1", [HEADERS] + rows)
    
    # Passed Count column (AE) header + ARRAYFORMULA
    if tab_name == SHEET_ALL_SCAN:
        ws.update("AE1", [["Passed Count"]])
        ws.update(
            "AE2",
            [["=ARRAYFORMULA(IF(Z2:Z=\"\", \"\", VALUE(LEFT(Z2:Z, FIND(\"/\", Z2:Z)-1))))"]],
            value_input_option="USER_ENTERED",
        )
    print(f"✅ Wrote {len(rows)} rows to '{tab_name}' with Passed Count formula")

# ============================================================
# MAIN
# ============================================================
def main():
    if not SPREADSHEET_ID or not GCP_SA_KEY:
        raise ValueError("Missing GSHEET_ID or GCP_SA_KEY")

    symbols = load_symbols()
    print(f"Scanning {len(symbols)} symbols (14/14 strict mode)...")

    scan_date = datetime.now().strftime("%Y-%m-%d %H:%M")
    all_rows = []
    strict_picks = []

    for i, sym in enumerate(symbols, start=1):
        m = fetch_all(sym)
        if not m:
            continue

        passed, total, failed = strict_14_filter(m)
        entry, sl, t1, t2 = build_trade_plan(m)
        row = format_row(m, passed, total, failed, entry, sl, t1, t2, scan_date)
        all_rows.append((passed, m["avg_vol"], row))

        if passed == total:
            strict_picks.append((passed, m["avg_vol"], row))
            print(f"🎯 STRICT 14/14: {sym} (Entry {entry}, SL {sl})")

        if i % 25 == 0:
            print(f"Progress {i}/{len(symbols)} | Strict 14/14 = {len(strict_picks)}")
        time.sleep(0.25)

    # Sort all rows by passed count desc, then Avg Volume desc
    all_rows.sort(key=lambda x: (x[0], x[1]), reverse=True)
    sorted_all_rows = [r[2] for r in all_rows]

    # Sort strict picks and keep top 3 (final 1-2 selection happens in Apps Script)
    strict_picks.sort(key=lambda x: x[1], reverse=True)
    top_rows = [r[2] for r in strict_picks[:3]]

    gc = get_gspread_client()
    write_sheet(gc, SHEET_ALL_SCAN, sorted_all_rows)
    write_sheet(gc, SHEET_BUYABLE, top_rows)

    print(f"🎉 Done! Strict 14/14 picks: {len(strict_picks)} (wrote top {len(top_rows)} to {SHEET_BUYABLE})")


if __name__ == "__main__":
    main()
