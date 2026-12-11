import os
import pickle
import base64
from datetime import datetime, timedelta
import pytz
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from groq import Groq
import requests

# ரகசியங்கள்
BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
GCAL_TOKEN = os.environ.get("GCAL_TOKEN")
GCAL_CREDENTIALS = os.environ.get("GCAL_CREDENTIALS")

ai_client = Groq(api_key=GROQ_API_KEY)
SCOPES = ['https://www.googleapis.com/auth/calendar']

def get_calendar_service():
    creds = None
    if GCAL_TOKEN:
        creds = pickle.loads(base64.b64decode(GCAL_TOKEN))
    
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            creds_data = base64.b64decode(GCAL_CREDENTIALS).decode('utf-8')
            with open('client_secret.json', 'w') as f:
                f.write(creds_data)
            flow = InstalledAppFlow.from_client_secrets_file('client_secret.json', SCOPES)
            creds = flow.run_local_server(port=0)
            
    return build('calendar', 'v3', credentials=creds)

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

def get_todays_events(service):
    try:
        ist = pytz.timezone('Asia/Kolkata')
        now = datetime.now(ist)
        start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        end_of_day = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        
        events_result = service.events().list(
            calendarId='primary', 
            timeMin=start_of_day, 
            timeMax=end_of_day,
            singleEvents=True,
            orderBy='startTime'
        ).execute()
        
        events = events_result.get('items', [])
        
        events_list = []
        for event in events:
            start = event['start'].get('dateTime', event['start'].get('date'))
            summary = event.get('summary', 'No Title')
            desc = event.get('description', '')
            events_list.append(f"- {start} : {summary} ({desc})")
        
        return events_list
    except Exception as e:
        print(f"⚠️ Calendar Fetch Error: {e}")
        return []

def summarize_events_in_tamil(events):
    if not events:
        return "இன்று உங்கள் காலெண்டரில் நிகழ்வுகள் எதுவும் இல்லை."

    events_text = "\n".join(events)
    prompt = f"""
    Act as a Financial Analyst. Here are today's events from my calendar:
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

def run_google_calendar_summary():
    print("Fetching events from Google Calendar...")
    service = get_calendar_service()
    events = get_todays_events(service)
    
    print(f"Found {len(events)} events today.")
    summary = summarize_events_in_tamil(events)
    
    final_msg = f"📅 **இன்றைய காலெண்டர் நிகழ்வுகள்**\n\n{summary}"
    send_telegram_alert(final_msg)
    print("Alert Sent!")

if __name__ == "__main__":
    run_google_calendar_summary()
