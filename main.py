import os
import pytz
from datetime import datetime, timedelta
import requests
from groq import Groq
from telethon import TelegramClient
from telethon.sessions import StringSession
import yfinance as yf # 👈 புதிதாகச் சேர்க்கப்பட்டது

# ரகசியங்கள்
TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
API_ID = int(os.environ.get("API_ID", 0))
API_HASH = os.environ.get("API_HASH", "")
STRING_SESSION = os.environ.get("STRING_SESSION", "")

# உங்கள் Source சேனல்களின் ID-கள்
SOURCE_CHANNELS = [
    -1001096581370,
    -1002897476578,
    -1001330148120,
    -1001498073945,
    -1001823497790,
    -1001291324441,
    -1003808911367,
    -1001450185719,
    -1001490398856,
    -1001345563500,
    -1001274268284,
    -1001421618043,
    -1001299805329,
    -1001247488093
]

client = Groq(api_key=GROQ_API_KEY)
tele_client = TelegramClient(StringSession(STRING_SESSION), API_ID, API_HASH)

def send_telegram_message(message):
    if len(message) > 4000:
        messages = [message[i:i+4000] for i in range(0, len(message), 4000)]
        for msg in messages:
            url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
            payload = {"chat_id": CHAT_ID, "text": msg, "parse_mode": "Markdown"}
            requests.post(url, json=payload)
    else:
        url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
        payload = {"chat_id": CHAT_ID, "text": message, "parse_mode": "Markdown"}
        response = requests.post(url, json=payload)
        print("Status:", response.status_code, response.text)

def get_live_market_data():
    """Yahoo Finance மூலம் நேரடி சந்தை எண்களை எடுக்கிறது"""
    try:
        nifty = yf.Ticker("^NSEI").history(period="1d")
        sensex = yf.Ticker("^BSESN").history(period="1d")
        
        nifty_close = round(nifty['Close'].iloc[-1], 2)
        sensex_close = round(sensex['Close'].iloc[-1], 2)
        
        nifty_prev = round(nifty['Open'].iloc[-1], 2)
        sensex_prev = round(sensex['Open'].iloc[-1], 2)
        
        nifty_change = round(nifty_close - nifty_prev, 2)
        sensex_change = round(sensex_close - sensex_prev, 2)

        return f"Live Data: Nifty is at {nifty_close} (Change: {nifty_change}), Sensex is at {sensex_close} (Change: {sensex_change})."
    except Exception as e:
        print(f"⚠️ Market Data Error: {e}")
        return "Live Data: Nifty and Sensex numbers are currently unavailable."

async def fetch_recent_news():
    await tele_client.connect()
    if not await tele_client.is_user_authorized():
        print("❌ ERROR: STRING_SESSION செல்லாதது!")
        return ""

    all_news = []
    ist = pytz.timezone('Asia/Kolkata')
    now = datetime.now(ist)
    time_limit = now - timedelta(hours=12) 
    
    print("📥 செய்திகள் சேகரிக்கப்படுகின்றன...")
    for channel in SOURCE_CHANNELS:
        try:
            messages = await tele_client.get_messages(channel, limit=1) 
            for msg in messages:
                if msg.date.astimezone(ist) > time_limit and msg.text:
                    short_text = msg.text[:150] 
                    all_news.append(short_text)
        except Exception as e:
            print(f"❌ {channel} படிக்க முடியவில்லை: {e}")
            
    await tele_client.disconnect()
    final_news = "\n---\n".join(all_news)
    return final_news[:2000] 

def generate_report(news_text, time_of_day):
    if not news_text:
        return "⚠️ கடந்த 12 மணி நேரத்தில் புதிய செய்திகள் எவ்வும் இல்லை."

    live_data = get_live_market_data()
    
    if time_of_day == "morning":
        prompt = f"""
        Act as a Top Financial Analyst writing for a Tamil newspaper.
        Analyze the following news and market data:
        {news_text}
        {live_data}
        
        Write a comprehensive Morning Market Report in TAMIL.
        
        CRITICAL RULES:
        - DO NOT use Tables.
        - Use the EXACT numbers from "Live Data".
        - TRANSLATION RULE: Use pure Tamil for common/everyday words (like கடன், பங்கு, சந்தை, வங்கி). 
          BUT, for specific/complex technical & financial terms (like Project Acceleration, Liquidity, EBITDA, FII, Midcap), put the original English term in brackets. 
          Example: "திட்ட வேகப்படுத்தல் (Project Acceleration)". Do NOT put brackets for simple words like "கடன் (loan)".
        
        Structure exactly like this:
        ☀️ **காலை சந்தை அறிக்கை**
        
        🌍 **உலகளாவிய சந்தை நிலவரம்:**
        (2-3 bullet points)
        
        🇮🇳 **இந்திய சந்தை முன்னோட்டம்:**
        (Include exact Nifty and Sensex numbers)
        
        📈 **கவனம் செலுத்த வேண்டிய துறைகள்:**
        (3-4 bullet points)
        
        🎯 **இன்றைய முக்கிய கவனம் (Today's Takeaway):**
        (If it's a bullish day for banking, mention how PSU banks in India are the greatest beneficiaries in loans from government infrastructure & MSME projects.)
        
        💡 **இன்றைய வியூகம் (Strategy):**
        (1 actionable tip)
        
        ⭐ **சிறந்த பங்குகள் (Top Picks):**
        (Based on today's news, list 2-3 specific Indian PSU Bank stocks to watch. Explain why they are a good pick today based on loan growth.)
        """
    else:
        prompt = f"""
        Act as a Top Financial Analyst writing for a Tamil newspaper.
        Analyze the following news and market data:
        {news_text}
        {live_data}
        
        Write a comprehensive Evening Market Wrap-Up Report in TAMIL.
        
        CRITICAL RULES:
        - DO NOT use Tables.
        - Use the EXACT numbers from "Live Data".
        - TRANSLATION RULE: Use pure Tamil for common/everyday words. BUT, for specific/complex technical terms, put the original English term in brackets. Example: "நடுத்தர நிறுவனங்கள் (Midcap)". Do NOT put brackets for simple words.

        Structure exactly like this:
        🌙 **மாலை சந்தை அறிக்கை**
        
        📉 **இன்றைய சந்தை கதை:**
        (Include exact numbers and market mood)
        
        📈 **துறை செயல்திறன்:**
        (3-4 bullet points on sectors. Highlight PSU Bank performance if applicable)
        
        🌍 **நாளைக்கான உலகளாவிய குறிப்புகள்:**
        (2 bullet points)
        
        🎯 **இன்றைய முக்கிய கவனம் (Today's Takeaway):**
        (Give a specific takeaway. E.g., "வங்கித் துறையில், அரசு உரிமை கொண்ட வங்கிகள் (PSU Banks) உட்கட்டமைப்பு (Infrastructure) கடன்களில் அதிக பயனடைந்து வருகின்றன.")
        
        ⭐ **சிறந்த பங்குகள் (Top Picks for Tomorrow):**
        (Based on today's takeaway, list 2-3 specific Indian PSU Bank stocks. Explain why they are a good pick for tomorrow.)
        
        💡 **நாளைக்கான வியூகம்:**
        (1 actionable tip)
        """

    try:
        chat_completion = client.chat.completions.create(
            messages=[
                {"role": "system", "content": "You are a Financial Analyst writing in natural Tamil. You do not put English brackets for simple words, but only for complex technical terms."},
                {"role": "user", "content": prompt}
            ],
            model="openai/gpt-oss-20b", 
            temperature=0.5, 
            max_tokens=2000 
        )
        return chat_completion.choices[0].message.content
    except Exception as e:
        return f"⚠️ AI எரர்: {e}"        
async def main():
    ist = pytz.timezone('Asia/Kolkata')
    now = datetime.now(ist)
    current_hour = now.hour

    news_text = await fetch_recent_news()
    
    # இங்கே நேரத்தை (Time) நாம் சேர்க்கவில்லை. AI-யே எழுதட்டும்.
    if current_hour < 12:
        print("☀️ காலை அறிக்கை உருவாக்கப்படுகிறது...")
        report = generate_report(news_text, "morning")
        final_msg = report # டபுள் டைம் நீக்கப்பட்டது
    else:
        print("🌙 இரவு அறிக்கை உருவாக்கப்படுகிறது...")
        report = generate_report(news_text, "evening")
        final_msg = report # டபுள் டைம் நீக்கப்பட்டது

    send_telegram_message(final_msg)

if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
