import json
import os
from datetime import datetime
from urllib.parse import urlparse
import requests
import yfinance as yf

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-20b").strip()
ICS_URL = os.environ.get("ICS_URL", "").strip()
NEWS_API_KEY = os.environ.get("NEWS_API_KEY", "").strip()


def fetch_market_snapshot() -> str:
  """yfinance மூலம் முக்கிய indices, currency மற்றும் commodities விலைகளை எடுக்கிறது."""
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
  return f"""நீங்கள் ஒரு அனுபவமிக்க இந்திய பங்குச் சந்தை மற்றும் macro analyst. தேதி: {today_str}.

கீழே உள்ள உண்மையான தரவுகளை வைத்து வர்த்தகர்களுக்கு எளிய, நேரடியான சுருக்கம் தரவும்.

[LIVE / LATEST MARKET DATA - yfinance]
{market_data}

[CALENDAR EVENTS]
{events_data}

[BUSINESS NEWS HEADLINES]
{news_data}

எழுதுவதற்கான கட்டாய விதிகள்:
1. மொழி நடை: இயல்பான, எளிமையான தமிழில் (உள்ளூர் பேச்சு நடைக்கு நெருக்கமாக, செயற்கையான/வார்த்தைக்கு வார்த்தை மொழிபெயர்ப்பு இல்லாமல்) எழுதுங்கள்.
2. Technical terms: எல்லா market / trading technical terms-க்கும் தமிழ் வார்த்தையை முதலில் சொல்லி, பக்கத்தில் அடைப்புக்குறிக்குள் `()` ஆங்கிலத்தில் எழுதுங்கள். உதாரணம்: விலைக் கணிப்பு (implied volatility), வட்டி விகித முடிவு (interest rate decision), ஆதரவு நிலை (support), எதிர்ப்பு நிலை (resistance), நிறுத்த இழப்பு (stop-loss), இலாப நட்ட விகிதம் (risk-reward).
3. தவறான எண்கள் / யூகங்கள் கூடாது: மேலே [LIVE / LATEST MARKET DATA] பகுதியில் கொடுத்த எண்களை மட்டுமே அடிப்படையாகக் கொள்ளுங்கள். தெரியாத புது விலை அளவுகளை நீங்களாகக் கற்பனை செய்து எழுதாதீர்கள்.
4. அலகுகள் (Units): இந்தியச் சந்தை (Nifty, Bank Nifty) நிறுத்த இழப்பு (stop-loss) மற்றும் இலக்குகளுக்கு `pips` என்று எழுதாமல் `points` அல்லது `%` என்று மட்டும் எழுதுங்கள்.
5. சுருக்கம் (Concise): இழுக்காமல், முக்கியமான விஷயங்களை மட்டும் சுருக்கமாகவும் தெளிவாகவும் சொல்லுங்கள்.

கீழ்க்கண்ட 4 தலைப்புகளில் மட்டும் பதிலளியுங்கள்:
1. முக்கிய நிகழ்வுகள் & சந்தை நிலை
2. நிகழ்வுக்கு முன் / பின் நகர்வு (Pre & Post Event)
3. கவனிக்க வேண்டிய துறைகள் (Sectors)
4. இறுதி முடிவு (Bottom Line) — இதில் Intraday மற்றும் Swing அணுகுமுறை, ஆபத்து எச்சரிக்கை (risk warning) ஆகியவற்றைச் சுருக்கமாகச் சொல்லுங்கள்.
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
                  " சந்தை ஆய்வாளர். Technical terms-ஐ () குறியீட்டுக்குள்"
                  " ஆங்கிலத்தில் குறிப்பிடுங்கள்."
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

  print("=== MARKET SNAPSHOT ===")
  print(market_data)
  print("\n=== ANALYSIS ===")
  print(analysis)


if __name__ == "__main__":
  main()
