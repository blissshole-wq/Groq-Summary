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


def send_telegram_message(text: str):
  if not BOT_TOKEN or not CHAT_ID:
    print("BOT_TOKEN அல்லது CHAT_ID இல்லை; Telegram alert அனுப்பப்படவில்லை.")
    return

  url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
  # Telegram 4096 எழுத்து வரம்பைத் தாண்டாமல் பிரித்து அனுப்புதல்
  chunks = [text[i : i + 3900] for i in range(0, len(text), 3900)]
  for chunk in chunks:
    payload = {
        "chat_id": CHAT_ID,
        "text": chunk,
    }
    try:
      resp = requests.post(url, json=payload, timeout=15)
      resp.raise_for_status()
      print("Telegram alert வெற்றிகரமாக அனுப்பப்பட்டது!")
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
        lines.append(f"- {label}: தரவு கிடைக்கவில்லை")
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
      lines.append(f"- {label}: பிழை ({e})")

  return "\n".join(lines)


def fetch_ics_events(ics_url: str) -> str:
  if not ics_url:
    return "ICS Calendar URL கொடுக்கப்படவில்லை."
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
    return "\n".join(f"- {s}" for s in summaries[:20]) or "இன்றைய நிகழ்வுகள் இல்லை."
  except Exception as e:
    return f"Calendar நிகழ்வுகளை எடுக்க முடியவில்லை: {e}"


def fetch_news_headlines(api_key: str) -> str:
  if not api_key:
    return "News API key கொடுக்கப்படவில்லை."
  try:
    url = "https://newsapi.org/v2/top-headlines"
    params = {
        "language": "en",
        "category": "business",
        "pageSize": 8,
        "apiKey": api_key,
    }
    resp = requests.get(url, params=params, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    articles = data.get("articles", [])
    out = []
    for a in articles:
      title = a.get("title")
      if title:
        out.append(f"- {title}")
    return "\n".join(out) or "புதிய செய்திகள் இல்லை."
  except Exception as e:
    return f"செய்திகளை எடுக்க முடியவில்லை: {e}"


def build_prompt(market_data: str, events_data: str, news_data: str) -> str:
  today_str = datetime.now().strftime("%Y-%m-%d")
  return f"""நீங்கள் ஒரு அனுபவமிக்க இந்திய பங்குச் சந்தை மற்றும் macro ஆய்வாளர். தேதி: {today_str}.

கீழே உள்ள உண்மையான தரவுகளை வைத்து, இன்றைய நிகழ்வுகளின் பின்னணி (backstory) மற்றும் அதனால் சொத்துகள், துறைகள் எப்படி மாறின என்பதை வர்த்தகர்களுக்கு எளிய, இயல்பான தமிழில் சுருக்கமாக விளக்கவும்.

[LIVE / LATEST MARKET DATA - yfinance]
{market_data}

[CALENDAR EVENTS]
{events_data}

[BUSINESS NEWS HEADLINES]
{news_data}

கட்டாய விதிகள்:
1. இயல்பான, எளிமையான தமிழில் (உள்ளூர் பேச்சு நடைக்கு நெருக்கமாக) எழுதுங்கள். செயற்கையான வார்த்தைக்கு வார்த்தை மொழிபெயர்ப்பு வேண்டாம்.
2. எல்லா technical terms-க்கும் முதலில் தமிழ் வார்த்தை சொல்லி, அடைப்புக்குறிக்குள் `()` ஆங்கிலத்தில் எழுதுங்கள் (எ.கா: வட்டி விகித முடிவு (interest rate decision), பணவீக்கம் (inflation), ஆதரவு நிலை (support), எதிர்ப்பு நிலை (resistance), நிறுத்த இழப்பு (stop-loss)).
3. வெறும் எண்களை மட்டும் பட்டியலிடாமல், ஒவ்வொரு நிகழ்வின் பின்னணியையும் (backstory — ஏன் இந்த முடிவு/நகர்வு வந்தது, அது சந்தையில் என்ன தாக்கத்தை உருவாக்குகிறது) தெளிவாகச் சொல்லுங்கள்.
4. [LIVE / LATEST MARKET DATA] எண்களை மட்டுமே பயன்படுத்துங்கள். புதிய விலை அளவுகளை நீங்களாகக் கற்பனை செய்து எழுதாதீர்கள்.
5. Stop-loss எப்போதும் 1%–2% (அல்லது முக்கிய ஆதரவு/எதிர்ப்பு அருகே) எனச் சொல்லுங்கள்; `pips` என்று எழுதாமல் `points` அல்லது `%` மட்டுமே பயன்படுத்துங்கள்.
6. Telegram-இல் எளிதாகப் படிக்க நீளமான table-களைத் தவிர்த்து, சுருக்கமான bullet points பயன்படுத்துங்கள்.

கீழ்க்கண்ட 4 தலைப்புகளில் சுருக்கமாகப் பதிலளியுங்கள்:
1. இன்றைய Calendar Events & Backstory (பின்னணிக் கதை)
2. Gold, Oil, Nifty & Dollar — எப்படி மாறின? (காரணம் + தாக்கம்)
3. கவனிக்க வேண்டிய Sectors & Stocks (ஏன் கவனிக்க வேண்டும்?)
4. இறுதி முடிவு (Bottom Line — Intraday, Swing & Risk Warning)
"""


def analyse_with_groq(prompt: str) -> str:
  if not GROQ_API_KEY:
    return "GROQ_API_KEY அமைக்கப்படவில்லை."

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
                  "நீங்கள் எளிய தமிழில் தெளிவாகவும் சுருக்கமாகவும் பதில் சொல்லும்"
                  " சந்தை ஆய்வாளர்."
              ),
          },
          {"role": "user", "content": prompt},
      ],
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

  final_message = (
      f"📊 MARKET & CALENDAR BRIEF ({datetime.now().strftime('%d-%m-%Y')})\n\n"
      f"{market_data}\n\n"
      f"{analysis}"
  )

  print(final_message)
  send_telegram_message(final_message)


if __name__ == "__main__":
  main()
