import os
import requests
from datetime import datetime
import pytz
from groq import Groq
from finance_calendar import EconomicCalendar
import os
try:
    from finance_calendar import EconomicCalendar
except ImportError:
    os.system("pip install finance_calendar")
    from finance_calendar import EconomicCalendar

# ரகசியங்கள்
BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")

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
        # இன்றைய தேதிக்கான நிகழ்வுகளை எடுக்கிறோம்
        ist = pytz.timezone('Asia/Kolkata')
        today = datetime.now(ist).strftime('%Y-%m-%d')
        
        # FinanceCalendar மூலம் தரவை எடுத்தல்
        cal = EconomicCalendar()
        events = cal.get_calendar() 
        
        # இன்றைய நிகழ்வுகளை மட்டும் வடிகட்டுதல்
        today_events = [e for e in events if e['date'] == today]
        
        # முக்கியமான நிகழ்வுகளை மட்டும் தேர்ந்தெடுத்தல் (High Impact)
        important_events = [e for e in today_events if e.get('impact') in ['High', 'Medium']]
        
        return important_events
    except Exception as e:
        print(f"⚠️ Event Fetch Error: {e}")
        return []

def summarize_events_in_tamil(events):
    if not events:
        return "இன்று முக்கியமான பொருளாதார நிகழ்வுகள் எதுவும் இல்லை."

    events_text = "\n".join([f"- {e['time']} : {e['event']} (Impact: {e['impact']})" for e in events])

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
    print("Fetching Economic Events...")
    events = get_economic_events()
    
    print(f"Found {len(events)} important events today.")
    summary = summarize_events_in_tamil(events)
    
    final_msg = f"📅 **இன்றைய பொருளாதார நிகழ்வுகள் (Economic Calendar)**\n\n{summary}"
    send_telegram_alert(final_msg)
    print("Alert Sent!")

if __name__ == "__main__":
    run_economic_calendar()
