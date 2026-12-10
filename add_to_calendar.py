import os
import json
import pickle
import base64
from datetime import datetime, timedelta
import pytz
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ['https://www.googleapis.com/auth/calendar']

def get_calendar_service():
    creds = None
    token_b64 = os.environ.get("GCAL_TOKEN")
    if token_b64:
        creds = pickle.loads(base64.b64decode(token_b64))
    
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            creds_b64 = os.environ.get("GCAL_CREDENTIALS")
            creds_data = base64.b64decode(creds_b64).decode('utf-8')
            with open('client_secret.json', 'w') as f:
                f.write(creds_data)
            flow = InstalledAppFlow.from_client_secrets_file('client_secret.json', SCOPES)
            creds = flow.run_local_server(port=0)
            
    return build('calendar', 'v3', credentials=creds)

def add_event(service, title, desc, start_date, calendar_id='blissshole@gmail.com'):
    start_time = f"{start_date}T10:00:00+05:30"
    end_time = f"{start_date}T11:00:00+05:30"
    
    # 👇 ஏற்கனவே இந்த நிகழ்வு உள்ளதா என்று செக் செய்கிறோம்
    events_result = service.events().list(
        calendarId=calendar_id,
        timeMin=start_time,
        timeMax=end_time,
        q=title, # தலைப்பு மூலம் தேடுகிறோம்
        singleEvents=True
    ).execute()
    
    existing_events = events_result.get('items', [])
    if existing_events:
        print(f"⏭️ Event already exists, skipping: {title}")
        return

    # இல்லையென்றால், புதிதாகச் சேர்க்கிறோம்
    event = {
        'summary': title,
        'description': desc,
        'start': {'dateTime': start_time, 'timeZone': 'Asia/Kolkata'},
        'end': {'dateTime': end_time, 'timeZone': 'Asia/Kolkata'},
    }
    try:
        event = service.events().insert(calendarId=calendar_id, body=event).execute()
        print(f"✅ Event added: {title} on {start_date}")
    except Exception as e:
        print(f"❌ Error adding {title}: {e}")

def run_adder():
    print("Adding events from JSON to Google Calendar...")
    service = get_calendar_service()
    
    # JSON ஃபைலைப் படிக்கிறோம்
    if not os.path.exists('events_list.json'):
        print("❌ events_list.json file not found!")
        return

    with open('events_list.json', 'r') as f:
        events = json.load(f)
        
    for e in events:
    # உங்கள் 'map la' காலெண்டரின் ID-ஐ இங்கே போடுங்கள்
        MAP_LA_CALENDAR_ID = 'blissshole@gmail.com' 
        add_event(service, e['title'], f"Impact: {e['impact']} - {e['description']}", e['date'], calendar_id=MAP_LA_CALENDAR_ID)
    
    print("Done!")

if __name__ == "__main__":
    run_adder()
