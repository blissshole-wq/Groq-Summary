import os
import yfinance as yf
import pandas as pd
from datetime import datetime, timedelta
import pytz
import requests
from groq import Groq
import config

# ரகசியங்கள்
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")

client = Groq(api_key=GROQ_API_KEY)

def get_market_data_around_event(event_date):
    """நிகழ்வு தேதிக்கு முன்னும் பின்னும் Nifty தரவை எடுக்கிறது"""
    ticker = yf.Ticker("^NSEI")
    # நிகழ்வு தேதிக்கு 5 நாட்கள் முன்பு முதல் 5 நாட்கள் பின்பு வரை
    start = (datetime.strptime(event_date, "%Y-%m-%d") - timedelta(days=5)).strftime("%Y-%m-%d")
    end = (datetime.strptime(event_date, "%Y-%m-%d") + timedelta(days=5)).strftime("%Y-%m-%d")
    
    hist = ticker.history(start=start, end=end)
    if hist.empty:
        return None
    
    # நிகழ்வு தேதிக்கு முந்தைய மற்றும் பிந்தைய விலை மாற்றங்களைக் கணக்கிடு
    event_day = hist[hist.index.strftime("%Y-%m-%d") == event_date]
    if event_day.empty:
        return None
    
    pre_days = hist[hist.index < event_day.index[0]]
    post_days = hist[hist.index > event_day.index[0]]
    
    pre_change = ((pre_days['Close'].iloc[-1] - pre_days['Close'].iloc[0]) / pre_days['Close'].iloc[0]) * 100 if len(pre_days) > 0 else 0
    post_change = ((post_days['Close'].iloc[-1] - post_days['Close'].iloc[0]) / post_days['Close'].iloc[0]) * 100 if len(post_days) > 0 else 0
    
    return {
        "event_date": event_date,
        "pre_5day_change": round(pre_change, 2),
        "post_5day_change": round(post_change, 2),
        "event_day_volume": int(event_day['Volume'].iloc[0]) if not event_day.empty else 0
    }

def analyze_event_impact(event_title, event_date):
    """AI மூலம் நிகழ்வின் தாக்கத்தை பகுப்பாய்வு செய்கிறது"""
    data = get_market_data_around_event(event_date)
    if not data:
        return None
    
    prompt = f"""
    Act as a Financial Analyst. Analyze the market impact of this event:
    Event: {event_title}
    Date: {event_date}
    
    Market Data around the event:
    - 5 days before the event, Nifty changed by: {data['pre_5day_change']}%
    - 5 days after the event, Nifty changed by: {data['post_5day_change']}%
    
    Write a short analysis in TAMIL:
    1. Was there a pre-event drift (anticipation)? [citation:1][citation:14]
    2. How did the market react after the event?
    3. What is the bottom line / conclusion for a trader?
    
    Use emojis. Keep it under 100 words.
    """
    
    try:
        chat_completion = client.chat.completions.create(
            messages=[{"role": "user", "content": prompt}],
            model="openai/gpt-oss-20b",
            temperature=0.4, max_tokens=500
        )
        return chat_completion.choices[0].message.content
    except Exception as e:
        return f"⚠️ AI எரர்: {e}"

def run_event_analysis():
    print("Analyzing economic events impact...")
    # Calendar-ல் இருந்து இன்றைய/நாளைய நிகழ்வுகளை எடுக்க வேண்டும்
    # (இங்கே உங்கள் Calendar API/ICS படிக்கும் லாஜிக்)
    
    # உதாரணத்திற்கு:
    events = [
        {"title": "RBI Policy Meeting", "date": "2026-12-17"},
        {"title": "US FOMC Meeting", "date": "2026-12-18"}
    ]
    
    for event in events:
        analysis = analyze_event_impact(event["title"], event["date"])
        if analysis:
            send_telegram_message(f"📊 **{event['title']} - Impact Analysis**\n\n{analysis}")
            print(f"Analysis sent for {event['title']}")

if __name__ == "__main__":
    run_event_analysis()
