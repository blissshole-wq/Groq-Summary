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
        # 👇 நிகழ்வின் வகையைப் பொறுத்து சரியான டிக்கரைத் தேர்ந்தெடு
        if event_title.startswith("NSE"):
            # NSE நிகழ்வு என்றால், அந்தப் பங்கின் தரவை எடு
            stock_name = event_title.split(" ")[1]  # உ.ம்: "GAIL"
            ticker_symbol = f"{stock_name}.NS"
        elif event_title.startswith("USD"):
            ticker_symbol = "^GSPC"  # S&P 500
        elif event_title.startswith("EUR"):
            ticker_symbol = "^STOXX50E"  # Euro Stoxx 50
        else:
            ticker_symbol = "^NSEI"  # Nifty (default)

        ticker = yf.Ticker(ticker_symbol)
        start = (datetime.strptime(event_date, "%Y-%m-%d") - timedelta(days=10)).strftime("%Y-%m-%d")
        end = (datetime.strptime(event_date, "%Y-%m-%d") + timedelta(days=10)).strftime("%Y-%m-%d")
        hist = ticker.history(start=start, end=end)
        
        if hist.empty:
            # 👇 தரவு இல்லையென்றால், AI-யிடம் பொதுவாகக் கேட்கிறோம்
            prompt = f"""
            Act as a Financial Analyst. Analyze the market impact of this event:
            Event: {event_title}
            Date: {event_date}
            
            Historical data for {ticker_symbol} is not available for this date.
            Use your general knowledge about this event and write a short analysis in TAMIL (under 50 words):
            1. What is this event?
            2. How does it usually impact the Indian market (Nifty/Sensex)?
            3. Bottom line for a trader?
            Use emojis.
            """
        else:
            event_date_dt = pd.to_datetime(event_date).date()
            hist.index = pd.to_datetime(hist.index).date
            closest_day = min(hist.index, key=lambda x: abs((x - event_date_dt).days))
            
            event_day = hist[hist.index == closest_day]
            pre_days = hist[hist.index < closest_day]
            post_days = hist[hist.index > closest_day]
            
            pre_change = ((pre_days['Close'].iloc[-1] - pre_days['Close'].iloc[0]) / pre_days['Close'].iloc[0]) * 100 if len(pre_days) > 0 else 0
            post_change = ((post_days['Close'].iloc[-1] - post_days['Close'].iloc[0]) / post_days['Close'].iloc[0]) * 100 if len(post_days) > 0 else 0
            
            prompt = f"""
            Act as a Financial Analyst. Analyze the market impact of this event:
            Event: {event_title}
            Date: {event_date}
            Ticker: {ticker_symbol}
            Pre-event 5-day change: {pre_change:.2f}%
            Post-event 5-day change: {post_change:.2f}%
            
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
    print("Fetching events from Calendar...")
    service = get_calendar_service()
    
    ist = pytz.timezone('Asia/Kolkata')
    now = datetime.now(ist)
    
    # 👇 கடந்த 7 நாட்களில் நடந்த நிகழ்வுகளை மட்டும் எடுக்கிறோம்
    past_min = (now - timedelta(days=7)).isoformat()
    past_max = now.isoformat()
    
    # 👇 வரவிருக்கும் 7 நாட்களுக்கான நிகழ்வுகளைத் தனியாக எடுக்கிறோம்
    future_min = now.isoformat()
    future_max = (now + timedelta(days=7)).isoformat()
    
    past_events = service.events().list(
        calendarId='primary',
        timeMin=past_min, timeMax=past_max,
        singleEvents=True, orderBy='startTime'
    ).execute().get('items', [])
    
    future_events = service.events().list(
        calendarId='primary',
        timeMin=future_min, timeMax=future_max,
        singleEvents=True, orderBy='startTime'
    ).execute().get('items', [])
    
    all_analyses = []
    
    # 1. கடந்த நிகழ்வுகளைப் பகுப்பாய்வு செய்
    if past_events:
        print(f"Analyzing {len(past_events)} past events...")
        for event in past_events:
            title = event.get('summary', 'Economic Event')
            start = event['start'].get('dateTime', event['start'].get('date'))
            event_date = start[:10]
            
            analysis = analyze_event_impact(title, event_date)
            if analysis:
                all_analyses.append(f"📊 **{title} ({event_date})**\n{analysis}")
            else:
                all_analyses.append(f"📊 **{title} ({event_date})**\n⚠️ தரவு இல்லை.")
    
    # 2. வரவிருக்கும் நிகழ்வுகளைப் பட்டியலிடு
    if future_events:
        upcoming_list = []
        for event in future_events:
            title = event.get('summary', 'Economic Event')
            start = event['start'].get('dateTime', event['start'].get('date'))
            event_date = start[:10]
            upcoming_list.append(f"🔔 **{title}** - {event_date}")
        
        all_analyses.append("📅 **வரவிருக்கும் பொருளாதார நிகழ்வுகள்:**\n" + "\n".join(upcoming_list))
    
    # 3. அனைத்தையும் ஒரே மெசேஜாக அனுப்பு
    if all_analyses:
        final_msg = "📈 **பொருளாதார நிகழ்வுகள் - பகுப்பாய்வு**\n\n" + "\n\n---\n\n".join(all_analyses)
        send_telegram_message(final_msg)
        print("Compiled analysis sent!")
    else:
        print("No events found.")

if __name__ == "__main__":
    run_event_analysis()
