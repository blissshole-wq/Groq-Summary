import os
import requests
from datetime import datetime, timedelta
import pytz
from groq import Groq
from icalendar import Calendar
import urllib.request

# ரகசியங்கள்
BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
ICS_URL = os.environ.get("ICS_URL") # 👈 உங்கள் Google Calendar ICS லிங்க்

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

def get_events_from_ics():
    try:
        # ICS ஃபைலை டவுன்லோட் செய்கிறோம்
        ics_data = urllib.request.urlopen(ICS_URL).read()
        gcal = Calendar.from_ical(ics_data)
        
        today = datetime.now(pytz.timezone('Asia/Kolkata')).date()
        tomorrow = today + timedelta(days=1)
        
        events_list = []
        for component in gcal.walk():
            if component.name == "VEVENT":
                event_date = component.get('dtstart').dt
                if isinstance(event_date, datetime):
                    event_date = event_date.date()
                
                # இன்று அல்லது நாளைக்கான நிகழ்வுகளை மட்டும் எடுக்கிறோம்
                if event_date == today or event_date == tomorrow:
                    summary = component.get('summary')
                    events_list.append(f"- {event_date} : {summary}")
        
        return events_list
    except Exception as e:
        print(f"⚠️ ICS Error: {e}")
        return []

def summarize_events_in_tamil(events):
    if not events:
        return "இன்று அல்லது நாளைக்கு முக்கியமான நிகழ்வுகள் எதுவும் இல்லை."

    events_text = "\n".join(events)

    # AI-க்கு நாம் கொடுக்கும் கட்டளை
    prompt = f"""
    Act as a Financial Analyst. Here are the upcoming events from my calendar:
    {events_text}
    
    Write a short summary in TAMIL for a trader.
    - Explain what these specific events mean in simple Tamil. (Do not say there are no events; analyze the ones provided).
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
def run_calendar_events():
    print("Fetching Events from ICS...")
    events = get_events_from_ics()
    
    print(f"Found {len(events)} events for today/tomorrow.")
    summary = summarize_events_in_tamil(events)
    
    final_msg = f"📅 **வரவிருக்கும் பொருளாதார நிகழ்வுகள்**\n\n{summary}"
    send_telegram_alert(final_msg)
    print("Alert Sent!")

if __name__ == "__main__":
    run_calendar_events()
