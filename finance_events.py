import os
import requests
from datetime import datetime
import pytz
from groq import Groq
import forexfactory
import pandas as pd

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
        # forexfactory மூலம் தரவை DataFrame ஆக எடுக்கிறோம்
        # இங்கே 'high' மற்றும் 'medium' தாக்கம் உள்ள நிகழ்வுகளை மட்டும் எடுக்கலாம்
        df = forexfactory.read(currencies=["USD"], impacts=["high", "medium"])
        
        # இன்றைய தேதியை மட்டும் வடிகட்டுதல்
        ist = pytz.timezone('Asia/Kolkata')
        today = datetime.now(ist).strftime('%Y-%m-%d')
        
        # datetime_utc காலம் UTC-வில் இருப்பதால், அதை IST-க்கு மாற்றி தேதியை ஒப்பிட வேண்டும்
        df['date_ist'] = pd.to_datetime(df['datetime_utc']).dt.tz_convert(ist).dt.strftime('%Y-%m-%d')
        today_events = df[df['date_ist'] == today]
        
        return today_events
    except Exception as e:
        print(f"⚠️ Event Fetch Error: {e}")
        return pd.DataFrame() # காலி DataFrame திருப்பி அனுப்பு

def summarize_events_in_tamil(events_df):
    if events_df.empty:
        return "இன்று முக்கியமான பொருளாதார நிகழ்வுகள் எதுவும் இல்லை."

    # நிகழ்வுகளை டெக்ஸ்ட் ஆக மாற்றுதல்
    events_list = []
    for _, row in events_df.iterrows():
        events_list.append(f"- {row['title']} (Impact: {row['impact']})")
    
    events_text = "\n".join(events_list)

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
