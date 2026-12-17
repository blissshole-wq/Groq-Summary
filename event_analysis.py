import os
import yfinance as yf
import pandas as pd
from datetime import datetime, timedelta
import pytz
import requests
from groq import Groq
import pickle
import base64
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

# ரகசியங்கள்
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")
GCAL_TOKEN = os.environ.get("GCAL_TOKEN")
GCAL_CREDENTIALS = os.environ.get("GCAL_CREDENTIALS")

client = Groq(api_key=GROQ_API_KEY)
SCOPES = ['https://www.googleapis.com/auth/calendar']

def send_telegram_message(message):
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

def get_upcoming_events(service):
    ist = pytz.timezone('Asia/Kolkata')
    now = datetime.now(ist)
    time_min = now.isoformat()
    time_max = (now + timedelta(days=7)).isoformat()
    
    events_result = service.events().list(
        calendarId='primary',
        timeMin=time_min, timeMax=time_max,
        singleEvents=True, orderBy='startTime'
    ).execute()
    return events_result.get('items', [])

def analyze_event_impact(event_title, event_date):
    try:
        ticker = yf.Ticker("^NSEI")
        start = (datetime.strptime(event_date, "%Y-%m-%d") - timedelta(days=5)).strftime("%Y-%m-%d")
        end = (datetime.strptime(event_date, "%Y-%m-%d") + timedelta(days=5)).strftime("%Y-%m-%d")
        hist = ticker.history(start=start, end=end)
        
        if hist.empty:
            return None  # தரவு இல்லை என்றால் None திருப்பு
        
        event_day = hist[hist.index.strftime("%Y-%m-%d") == event_date]
        if event_day.empty:
            return None  # நிகழ்வு தேதி தரவில் இல்லை
        
        pre_days = hist[hist.index < event_day.index[0]]
        post_days = hist[hist.index > event_day.index[0]]
        
        # 👇 தரவு இல்லாதபோது 0 என்று எடுத்துக்கொள்ளவும்
        pre_change = ((pre_days['Close'].iloc[-1] - pre_days['Close'].iloc[0]) / pre_days['Close'].iloc[0]) * 100 if len(pre_days) > 0 else 0
        post_change = ((post_days['Close'].iloc[-1] - post_days['Close'].iloc[0]) / post_days['Close'].iloc[0]) * 100 if len(post_days) > 0 else 0
        
        prompt = f"""
        Act as a Financial Analyst. Analyze the market impact of this event:
        Event: {event_title}
        Date: {event_date}
        Pre-event 5-day Nifty change: {pre_change:.2f}%
        Post-event 5-day Nifty change: {post_change:.2f}%
        
        Write a short analysis in TAMIL (under 50 words):
        1. Pre-event drift?
        2. Post-event reaction?
        3. Bottom line for a trader?
        Use emojis.
        """
        chat_completion = client.chat.completions.create(
            messages=[{"role": "user", "content": prompt}],
            model="openai/gpt-oss-20b", temperature=0.4, max_tokens=300
        )
        return chat_completion.choices[0].message.content
    except Exception as e:
        print(f"⚠️ Analysis error for {event_title}: {e}")
        return None

def run_event_analysis():
    print("Fetching upcoming events from Calendar...")
    service = get_calendar_service()
    events = get_upcoming_events(service)
    
    if not events:
        print("No upcoming events found.")
        return

    print(f"Found {len(events)} events. Analyzing...")
    
    # 👇 அனைத்து பகுப்பாய்வுகளையும் ஒரே லிஸ்ட்டில் சேமிக்கிறோம்
    all_analyses = []
    
    for event in events:
        title = event.get('summary', 'Economic Event')
        start = event['start'].get('dateTime', event['start'].get('date'))
        event_date = start[:10]
        
        analysis = analyze_event_impact(title, event_date)
        if analysis:
            all_analyses.append(f"📊 **{title} ({event_date})**\n{analysis}")
        else:
            all_analyses.append(f"📊 **{title} ({event_date})**\n⚠️ தரவு இல்லை அல்லது பகுப்பாய்வு செய்ய முடியவில்லை.")
    
    # 👇 அனைத்தையும் ஒரே மெசேஜாக இணைத்து அனுப்புகிறோம்
    if all_analyses:
        final_msg = "📅 **வரவிருக்கும் பொருளாதார நிகழ்வுகள் - பகுப்பாய்வு**\n\n" + "\n\n---\n\n".join(all_analyses)
        send_telegram_message(final_msg)
        print("Compiled analysis sent!")

if __name__ == "__main__":
    run_event_analysis()
