import os
import pickle
import base64
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
import requests
from datetime import datetime

SCOPES = ['https://www.googleapis.com/auth/calendar']

def get_calendar_service():
    creds = None
    # Base64-ல் இருந்து token-ஐ decode செய்கிறோம்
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

def add_event_to_calendar(service, title, description, start_time, end_time):
    event = {
        'summary': title,
        'description': description,
        'start': {
            'dateTime': start_time,
            'timeZone': 'Asia/Kolkata',
        },
        'end': {
            'dateTime': end_time,
            'timeZone': 'Asia/Kolkata',
        },
    }
    try:
        event = service.events().insert(calendarId='primary', body=event).execute()
        print(f"✅ Event added: {event.get('htmlLink')}")
    except Exception as e:
        print(f"❌ Error adding event: {e}")

def run_calendar_adder():
    print("Fetching Economic Events to add to Google Calendar...")
    # இங்கே உங்கள் Economic Events API (உ.ம்: Finnhub அல்லது வேறு) மூலம் தரவை எடுக்க வேண்டும்
    # உதாரணத்திற்கு, ஒரு பொதுவான நிகழ்வைச் சேர்க்கிறோம்.
    
    service = get_calendar_service()
    
    # உதாரண நிகழ்வு (இதை API மூலம் தானாக மாற்றலாம்)
    add_event_to_calendar(
        service, 
        title="RBI Policy Meeting", 
        description="Impact: High. Watch for interest rate changes.", 
        start_time="2026-12-15T10:00:00+05:30", 
        end_time="2026-12-15T11:00:00+05:30"
    )
    print("Done!")

if __name__ == "__main__":
    run_calendar_adder()