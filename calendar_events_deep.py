import os
from datetime import datetime
from urllib.parse import urlparse
import requests
import yfinance as yf

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-20b").strip()
ICS_URL = os.environ.get("ICS_URL", "").strip()
NEWS_API_KEY = os.environ.get("NEWS_API_KEY", "").strip()
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
CHAT_ID = os.environ.get("CHAT_ID", "").strip()


def clean_text(text: str) -> str:
  # ** மற்றும் extra blank lines நீக்கி Telegram-க்கு சுத்தமான உரை
  text = text.replace("**", "").replace("__", "")
  lines = [line.strip() for line in text.splitlines() if line.strip()]
  return "\n".join(lines)


def send_telegram_message(text: str):
  if not BOT_TOKEN or not CHAT_ID:
    print("BOT_TOKEN அல்லது CHAT_ID இல்லை; Telegram alert அனுப்பப்படவில்லை.")
    return

  # ஒரே alert-க்குள் வர 3900 எழுத்துகளுக்குள் சுருக்கி அனுப்புதல்
  safe_text = text[:3900]
  url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
  payload = {
      "chat_id": CHAT_ID,
      "text": safe_text,
  }
  try:
    resp = requests.post(url, json=payload, timeout=15)
    resp.raise_for_status()
    print("ஒரே Telegram alert வெற்றிகரமாக அனுப்பப்பட்டது!")
  except Exception as e:
    print(f"Telegram alert அனுப்புவதில் பிழை: {e}")


def fetch_market_snapshot() -> str:
  tickers = {
      "Nifty 50": "^NSEI",
      "Bank Nifty": "^NSEBANK",
      "USD/INR": "INR=X",
      "Gold": "GC=F",
      "Crude Oil": "CL=F",
  }
  lines = []
  for label, symbol in tickers.items():
    try:
      tk = yf.Ticker(symbol)
      hist = tk.history(period="5d")
      if hist is None or hist.empty:
        lines.append(f"- {label}: N/A")
        continue

      closes = hist["Close"].dropna()
      if len(closes) >= 2:
        prev_close = float(closes.iloc[-2])
        last_close = float(closes.iloc[-1])
        chg = last_close - prev_close
        pct = (chg / prev_close) * 100 if prev_close else 0.0
        sign = "+" if chg >= 0 else ""
        lines.append(
            f"- {label}: {last_close:,.2f} ({sign}{chg:,.2f} / {sign}{pct:.2f}%)"
        )
      else:
        last_close = float(closes.iloc[-1])
        lines.append(f"- {label}: {last_close:,.2f}")
    except Exception as e:
      lines.append(f"- {label}: err ({e})")

  return "\n".join(lines)


def fetch_ics_events(ics_url: str) -> str:
  if not ics_url:
    return "ICS URL இல்லை."
  parsed = urlparse(ics_url)
  if parsed.scheme not in ("http", "https"):
    return "தவறான ICS URL."
  try:
    resp = requests.get(ics_url, timeout=15)
    resp.raise_for_status()
    summaries = []
    for line in resp.text.splitlines():
      if line.startswith("SUMMARY:"):
        summaries.append(line.replace("SUMMARY:", "", 1).strip())
    return "\n".join(f"- {s}" for s in summaries[:10]) or "இன்றைய நிகழ்வுகள் இல்லை."
  except Exception as e:
    return f"Calendar பிழை: {e}"


def fetch_news_headlines(api_key: str) -> str:
  if not api_key:
    return "News API key இல்லை."
  try:
    url = "https://newsapi.org/v2/top-headlines"
    params = {
        "language": "en",
        "category": "business",
        "pageSize": 5,
        "apiKey": api_key,
    }
    resp = requests.get(url, params=params, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    articles = data.get("articles", [])
    out = [f"- {a['title']}" for a in articles if a.get("title")]
    return "\n".join(out) or "புதிய செய்திகள் இல்லை."
  except Exception as e:
    return f"செய்தி பிழை: {e}"


def build_prompt(market_data: str, events_data: str, news_data: str) -> str:
  today_str = datetime.now().strftime("%d-%m-%Y")
  return f"""தேதி: {today_str}. கீழே உள்ள தரவுகளை வைத்து வர்த்தகர்களுக்கு மிகச் சுருக்கமாக (மொத்தம் 180-230 வார்த்தைகளுக்குள்) பதில் தரவும்.

[MARKET DATA]
{market_data}

[EVENTS]
{events_data}

[NEWS]
{news_data}

கண்டிப்பான விதிகள்:
1. ** (star/bold) குறியீடுகளை ஒருபோதும் பயன்படுத்தாதீர்கள்.
2. இயல்பான, எளிமையான உள்ளூர் தமிழில் எழுதுங்கள். நேரடி மொழிபெயர்ப்பு வேண்டாம்.
3. Technical terms-க்கு தமிழ் வார்த்தை + அடைப்புக்குறிக்குள் () ஆங்கிலம் எழுதுங்கள் (எ.கா: ஆதரவு (support), எதிர்ப்பு (resistance), நிறுத்த இழப்பு (stop-loss), வட்டி முடிவு (interest rate decision), பணவீக்கம் (inflation)).
4. ஒவ்வொரு வரியும் குட்டியாக இருக்க வேண்டும். பாதியில் வாக்கியத்தை நிறுத்தாமல் முழுமையாக முடிக்க வேண்டும்.
5. [MARKET DATA] எண்களை மட்டுமே பயன்படுத்துங்கள். Stop-loss எப்போதும் 1%-2% மட்டுமே; Nifty/Bank Nifty-க்கு pips வேண்டாம், points அல்லது % மட்டும்.
6. தவறான துறை-பங்கு இணைப்பு வேண்டாம் (உதாரணம்: Gold-க்கு GAIL/REC வேண்டாம்).

கீழ்க்கண்ட 4 தலைப்புகளில் சுருக்கமாக எழுதுங்கள்:
1. Backstory & நிகழ்வுகள் (ஏன் முக்கியம்?)
2. Gold, Oil, Nifty & Dollar தாக்கம்
3. கவனிக்க வேண்டிய Sectors & Stocks
4. இறுதி முடிவு (Intraday, Swing & Risk)
"""


def analyse_with_groq(prompt: str) -> str:
  if not GROQ_API_KEY:
    return "GROQ_API_KEY இல்லை."

  url = "https://api.groq.com/openai/v1/chat/completions"
  headers = {
      "Authorization": f"Bearer {GROQ_API_KEY}",
      "Content-Type": "application/json",
  }
      payload = {
        "model": GROQ_MODEL,
        "messages": [
            {
                "role": "system",
                "content": (
                    "நீங்கள் எளிய உள்ளூர் தமிழில் தெளிவாகவும் முழுமையாகவும் பதில்"
                    " சொல்லும் சந்தை ஆய்வாளர். ** குறியீடு பயன்படுத்த வேண்டாம்."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        "max_tokens": 1800,  # 550-இல் இருந்து 1800 ஆக உயர்த்தவும்
        "temperature": 0.3,
  }

  resp = requests.post(url, headers=headers, json=payload, timeout=30)
  resp.raise_for_status()
  result = resp.json()
  return result["choices"][0]["message"]["content"].strip()


def main():
  market_data = fetch_market_snapshot()
  events_data = fetch_ics_events(ICS_URL)
  news_data = fetch_news_headlines(NEWS_API_KEY)

  prompt = build_prompt(market_data, events_data, news_data)
  analysis = analyse_with_groq(prompt)

  raw_message = (
      f"MARKET BRIEF ({datetime.now().strftime('%d-%m-%Y')})\n"
      f"{market_data}\n\n"
      f"{analysis}"
  )
  final_message = clean_text(raw_message)

  print(final_message)
  send_telegram_message(final_message)


if __name__ == "__main__":
  main()
