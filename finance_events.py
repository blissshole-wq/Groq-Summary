import os
import requests
from datetime import datetime
import pytz
from groq import Groq

# ரகசியங்கள்
BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
FINNHUB_API_KEY = os.environ.get("FINNHUB_API_KEY") # 👈 புதிய கீ

ai_client = Groq(api_key=GROQ_API_KEY)

def send_telegram_alert(message):
    if len(message) > 4000:
        messages = [message[i:i+4000] for i in range(0, len(message), 4000)]
        for msg in messages:
            url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
            payload = {"chat_id": CHAT_ID, "text": msg, "parse_mode": "Markdown"}
            requests.post(url, json=payload)
    else:
        url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
        payload = {"chat_id": CHAT_ID, "text": message, "parse_mode": "Markdown"}
        requests.post(url, json=payload)

def get_economic_events():
    try:
        # இன்றைய தேதியைக் கண்டறிகிறோம்
        ist = pytz.timezone('Asia/Kolkata')
        today_date = datetime.now(ist)
        
        # Finnhub API-க்கான தேதி வடிவம் (YYYY-MM-DD)
        from_date = today_date.strftime('%Y-%m-%d')
        to_date = from_date # இன்றைய நிகழ்வுகள் மட்டும்
        
        # Finnhub Economic Calendar API
        url = f"https://finnhub.io/api/v1/calendar/economic?from={from_date}&to={to_date}&token={FINNHUB_API_KEY}"
        
        response = requests.get(url)
        data = response.json()
        
        events = data.get("economicCalendar", [])
        
        # முக்கியமான நிகழ்வுகளை மட்டும் வடிகட்டுதல் (High/Medium Impact)
        # Finnhub-ல் 'impact' 1 (Low), 2 (Medium), 3 (High) என்று இருக்கும்
        important_events = [e for e in events if e.get('impact') in [2, 3]]
        
        return important_events
    except Exception as e:
        print(f"⚠️ Event Fetch Error: {e}")
        return []

def summarize_events_in_tamil(events):
    if not events:
        return "இன்று முக்கியமான பொருளாதார நிகழ்வுகள் எதுவும் இல்லை."

    events_text = ""
    for e in events:
        # impact 3 = High, impact 2 = Medium
        impact_level = "High" if e.get('impact') == 3 else "Medium"
        events_text += f"- {e.get('time')} : {e.get('event')} (Impact: {impact_level})\n"

    prompt = f"""
    Act as a Financial Analyst. Here are today's important Economic Events:
    {events_text}
    
    Write a short summary in TAMIL for a trader.
    - Explain what these events are in simple Tamil.
    - How will they impact the Indian Stock Market (Nifty/Sensex)?
    - Use English technical terms in brackets where necessary.
    - Use emojis.
    """

    try:
        chat_completion = ai_client.chat.completions.create(
            messages=[
                {"role": "system", "content": "You are a Financial Analyst writing in Tamil."},
                {"role": "user", "content": prompt}
            ],
            model="openai/gpt-oss-20b",
            temperature=0.5,
            max_tokens=1500
        )
        return chat_completion.choices[0].message.content
    except Exception as e:
        return f"⚠️ AI எரர்: {e}"

def run_economic_calendar():
    print("Fetching Economic Events from Finnhub...")
    events = get_economic_events()
    response = requests.get(url)
        data = response.json()
        
        events = data.get("economicCalendar", [])
        print(f"DEBUG: Total events from API: {len(events)}") # 👈 இதைச் சேர்க்கவும்
        
        # முக்கியமான நிகழ்வுகளை மட்டும் வடிகட்டுதல்
        important_events = [e for e in events if e.get('impact') in [2, 3]]
        print(f"DEBUG: Important events after filter: {len(important_events)}") # 👈 இதைச் சேர்க்கவும்
        
        return important_events
    print(f"Found {len(events)} important events today.")
    summary = summarize_events_in_tamil(events)
    
    final_msg = f"📅 **இன்றைய பொருளாதார நிகழ்வுகள் (Economic Calendar)**\n\n{summary}"
    send_telegram_alert(final_msg)
    print("Alert Sent!")

if __name__ == "__main__":
    run_economic_calendar()
