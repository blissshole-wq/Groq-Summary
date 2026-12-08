import os
import pytz
from datetime import datetime, timedelta
import requests
from groq import Groq
from telethon import TelegramClient
from telethon.sessions import StringSession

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

async def fetch_recent_news():
    # start()க்கு பதிலாக connect() பயன்படுத்துகிறோம்
    await tele_client.connect()
    
    if not await tele_client.is_user_authorized():
        print("❌ ERROR: STRING_SESSION செல்லாதது (Invalid) அல்லது API_ID/HASH தவறு!")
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
        return "⚠️ கடந்த 12 மணி நேரத்தில் புதிய செய்திகள் எதுவும் இல்லை."

    # மிகவும் அழகான, படிக்க எளிதான வடிவம் (No Tables)
    if time_of_day == "morning":
        prompt = f"""
        Act as a Top Wall Street and Dalal Street Financial Analyst.
        Analyze the following news collected in the last 12 hours:
        {news_text}
        
        Write a comprehensive Morning Market Report in TAMIL.
        
        CRITICAL RULES:
        - DO NOT use Tables (| |). Use Bullet points and Headings only.
        - DO NOT INVENT NUMBERS. Use "XX" if unsure.
        - Use professional Tamil with English financial terms in brackets.
        - Use heavy emojis for readability.

        Structure exactly like this:
        ☀️ **காலை சந்தை அறிக்கை**
        
        🌍 **உலகளாவிய சந்தை நிலவரம்:**
        (Explain global trends based on the news. 2-3 bullet points)
        
        🇮🇳 **இந்திய சந்தை முன்னோட்டம்:**
        (Explain Indian market sentiment based on the news. 2-3 bullet points)
        
        📈 **கவனம் செலுத்த வேண்டிய துறைகள் (Sectors):**
        (Which sectors will be in focus today and why? 3-4 bullet points)
        
        🎯 **நிபுணர் பார்வை (Expert View):**
        (A short 2-line expert analysis on what to expect today)
        
        💡 **இன்றைய வியூகம் (Strategy):**
        (1 actionable tip for traders)
        
        ---
        _நேரம்: {datetime.now(pytz.timezone('Asia/Kolkata')).strftime('%d-%m-%Y %I:%M %p')}_
        """
    else:
        prompt = f"""
        Act as a Top Wall Street and Dalal Street Financial Analyst.
        Analyze the following news collected in the last 12 hours:
        {news_text}
        
        Write a comprehensive Evening Market Wrap-Up Report in TAMIL.
        
        CRITICAL RULES:
        - DO NOT use Tables (| |). Use Bullet points and Headings only.
        - DO NOT INVENT NUMBERS. Use "XX" if unsure.
        - Use professional Tamil with English financial terms in brackets.
        - Use heavy emojis for readability.

        Structure exactly like this:
        🌙 **மாலை சந்தை அறிக்கை**
        
        📉 **இன்றைய சந்தை கதை (Market Story):**
        (Was it a bullish or bearish day? Explain the overall mood. 2-3 bullet points)
        
        📈 **துறை செயல்திறன் (Sector Performance):**
        (Which sectors gained/lost and WHY? 3-4 bullet points)
        
        🌍 **நாளைக்கான உலகளாவிய குறிப்புகள் (Global Cues):**
        (What happened globally that will affect India tomorrow? 2 bullet points)
        
        🎯 **நிபுணர் பார்வை (Expert Analysis):**
        (A short 2-line expert takeaway from today's market)
        
        💡 **நாளைக்கான வியூகம் (Strategy for Tomorrow):**
        (1 actionable tip for tomorrow's trading)
        
        ---
        _நேரம்: {datetime.now(pytz.timezone('Asia/Kolkata')).strftime('%d-%m-%Y %I:%M %p')}_
        """

    try:
        chat_completion = client.chat.completions.create(
            messages=[
                {"role": "system", "content": "You are a highly experienced Financial Analyst who writes detailed, story-driven reports in Tamil. You never hallucinate numbers and strictly avoid markdown tables."},
                {"role": "user", "content": prompt}
            ],
            model="openai/gpt-oss-20b", 
            temperature=0.6,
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
    
    if current_hour < 12:
        print("☀️ காலை அறிக்கை உருவாக்கப்படுகிறது...")
        report = generate_report(news_text, "morning")
        final_msg = f"☀️ **காலை சந்தை அறிக்கை**\n\n{report}\n\n_நேரம்: {now.strftime('%d-%m-%Y %I:%M %p')}_"
    else:
        print("🌙 இரவு அறிக்கை உருவாக்கப்படுகிறது...")
        report = generate_report(news_text, "evening")
        final_msg = f"🌙 **மாலை சந்தை அறிக்கை**\n\n{report}\n\n_நேரம்: {now.strftime('%d-%m-%Y %I:%M %p')}_"

    send_telegram_message(final_msg)

if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
