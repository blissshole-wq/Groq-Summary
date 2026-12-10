import os
import requests
from datetime import datetime
import pytz
from groq import Groq
import investpy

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
        events = []
        ist = pytz.timezone('Asia/Kolkata')
        today = datetime.now(ist).strftime('%d/%m/%Y')
        
        # இந்தியா மற்றும் அமெரிக்கா இரண்டிற்கும் நிகழ்வுகளை எடுக்கிறோம்
        for country in ['india', 'united states']:
            try:
                df = investpy.economic_calendar(countries=[country])
                today_events = df[df['date'] == today]
                
                for _, row in today_events.iterrows():
                    # Importance ஃபில்டர் (high, medium)
                    importance = row.get('importance', 'low')
                    if importance in ['high', 'medium']:
                        events.append(f"- {row['time']} : {row['event']} (Country: {country.title()}, Impact: {importance})")
            except Exception as e:
                print(f"⚠️ {country} events error: {e}")
                continue
        
        print(f"DEBUG: Found {len(events)} events for today.")
        return events
    except Exception as e:
        print(f"⚠️ Event Fetch Error: {e}")
        return []

def summarize_events_in_tamil(events):
    if not events:
        return "இன்று முக்கியமான பொருளாதார நிகழ்வுகள் எதுவும் இல்லை."

    events_text = "\n".join(events)

    prompt = f"""
    Act as a Financial Analyst. Here are today's important Economic Events (India & US):
    {events_text}
    
    Write a short summary in TAMIL for a trader.
    - Explain what these specific events mean in simple Tamil.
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
    print("Fetching Economic Events (India + US)...")
    events = get_economic_events()
    
    print(f"Found {len(events)} important events today.")
    summary = summarize_events_in_tamil(events)
    
    final_msg = f"📅 **இன்றைய பொருளாதார நிகழ்வுகள்**\n\n{summary}"
    send_telegram_alert(final_msg)
    print("Alert Sent!")

if __name__ == "__main__":
    run_economic_calendar()
