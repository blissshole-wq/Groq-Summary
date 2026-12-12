import os
import pytz
from datetime import datetime, timedelta
import requests
from groq import Groq
from telethon import TelegramClient
from telethon.sessions import StringSession
import yfinance as yf
import config  # 👈 புதிதாகச் சேர்க்கப்பட்டது

# ரகசியங்கள்
TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
API_ID = int(os.environ.get("API_ID", 0))
API_HASH = os.environ.get("API_HASH", "")
STRING_SESSION = os.environ.get("STRING_SESSION", "")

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
        requests.post(url, json=payload)

def get_live_volume_data(symbol):
    try:
        ticker = yf.Ticker(f"{symbol}.NS")
        hist = ticker.history(period="5d")
        if hist.empty:
            return None
        latest_close = hist['Close'].iloc[-1]
        latest_volume = hist['Volume'].iloc[-1]
        avg_volume_5d = hist['Volume'].mean()
        volume_spike = "HIGH" if latest_volume > (avg_volume_5d * 1.5) else "NORMAL"
        return {
            "price": round(latest_close, 2),
            "volume": int(latest_volume),
            "avg_volume": int(avg_volume_5d),
            "spike": volume_spike
        }
    except Exception as e:
        print(f"⚠️ Volume data error for {symbol}: {e}")
        return None

async def fetch_recent_messages(hours=12):
    await tele_client.connect()
    if not await tele_client.is_user_authorized():
        print("❌ ERROR: STRING_SESSION செல்லாதது!")
        return []

    ist = pytz.timezone('Asia/Kolkata')
    now = datetime.now(ist)
    time_limit = now - timedelta(hours=hours) 
    
    all_messages = []
    for channel in config.SOURCE_CHANNELS:
        try:
            # 👇 limit=3 ஆகக் குறைத்துள்ளோம் (முன்பு 5)
            messages = await tele_client.get_messages(channel, limit=3) 
            for msg in messages:
                if msg.date.astimezone(ist) > time_limit and msg.text:
                    # 👇 ஒரு மெசேஜின் அளவை 100 எழுத்துக்களாகக் குறைத்துள்ளோம்
                    short_text = msg.text[:100] 
                    all_messages.append(short_text)
        except Exception as e:
            print(f"❌ {channel} படிக்க முடியவில்லை: {e}")
            
    await tele_client.disconnect()
    
    # 👇 மொத்த டெக்ஸ்ட்டும் 2500 எழுத்துக்களுக்கு மேல் போகாமல் வெட்டுகிறோம்
    final_text = "\n---\n".join(all_messages)
    return final_text[:2500]

def generate_entry_alerts(messages):
    combined_text = "\n---\n".join(messages)
    prompt = f"""
    Act as a Smart Money Tracker (Institutional Investor). Analyze these messages:
    {combined_text}
    
    Task:
    1. Identify which sector is OVERHEATED (profit-taking risk).
    2. Identify which sector is UNDERVALUED (where money might rotate).
    3. Pick 1 BEST stock to buy today based on this rotation.
    4. MANDATORY: You MUST provide the Stock Name, Entry Price, Target, Stop Loss, and Reason. If you cannot find a clear setup, reply exactly: "NO_ENTRY_ALERT".
    
    Format:
    🎯 **Stock Name** (Sector)
    - Entry: [Price]
    - Target: [Price]
    - Stop Loss: [Price]
    - Money Flow Reason: [Explain rotation in Tamil]
    
    If no clear rotation, reply exactly: "NO_ENTRY_ALERT".
    """
    try:
        chat_completion = client.chat.completions.create(
            messages=[{"role": "user", "content": prompt}],
            model="openai/gpt-oss-20b",
            temperature=0.4, max_tokens=800
        )
        result = chat_completion.choices[0].message.content
        # 👇 இதை இங்கே சேர்க்கவும்
        print(f"DEBUG ENTRY AI Response: {result}")
        
        if "NO_ENTRY_ALERT" in result or "Stock Name" not in result:
            return "NO_ENTRY_ALERT"
        
        # AI சரியான தகவல் கொடுக்கவில்லை என்றால், அலர்ட் அனுப்ப வேண்டாம்
        if "NO_ENTRY_ALERT" in result or "Stock Name" not in result:
            return "NO_ENTRY_ALERT"
        return result
    except Exception as e:
        return f"⚠️ AI எரர்: {e}"

def generate_exit_alerts(messages):
    combined_text = "\n---\n".join(messages)
    portfolio_text = ", ".join(config.MY_PORTFOLIO)
    
    prompt = f"""
    Act as an Expert Risk Manager. Analyze these messages:
    {combined_text}
    
    My portfolio stocks: {portfolio_text}
    
    Task:
    1. Check for NEGATIVE news/downgrades for my stocks.
    2. If found, issue an EXIT ALERT with reason.
    3. MANDATORY: You MUST include the Stock Name and the Reason. If you cannot find a specific stock and reason, reply exactly: "NO_EXIT_ALERT".
    
    Format:
    🚨 **Stock Name**
    - Reason: [Explanation]
    - Action: [Exit Immediately]
    
    If no negative news, reply exactly: "NO_EXIT_ALERT".
    """
    try:
        chat_completion = client.chat.completions.create(
            messages=[{"role": "user", "content": prompt}],
            model="openai/gpt-oss-20b",
            temperature=0.3, max_tokens=800
        )
        result = chat_completion.choices[0].message.content

        # 👇 இதை இங்கே சேர்க்கவும்
        print(f"DEBUG ENTRY AI Response: {result}")
        
        if "NO_ENTRY_ALERT" in result or "Stock Name" not in result:
            return "NO_ENTRY_ALERT"
        # AI சரியான தகவல் கொடுக்கவில்லை என்றால், அலர்ட் அனுப்ப வேண்டாம்
        if "NO_EXIT_ALERT" in result or "Stock Name" not in result:
            return "NO_EXIT_ALERT"
        return result
    except Exception as e:
        return f"⚠️ AI எரர்: {e}"
        
async def main():
    ist = pytz.timezone('Asia/Kolkata')
    now = datetime.now(ist)
    
    print("Running Master Analysis (Manual Mode)...")
    
    # 1. Entry Alerts
    print("Generating Entry Alerts...")
    messages_entry = await fetch_recent_messages(hours=12)
    if messages_entry:
        result_entry = generate_entry_alerts(messages_entry)
        print(f"DEBUG ENTRY AI Response: {result_entry}") 
        
        # 👇 AI பதில் காலியாக இல்லை என்றால், மற்றும் NO_ENTRY_ALERT இல்லை என்றால் மட்டும் அனுப்பு
        if result_entry and result_entry.strip() != "" and "NO_ENTRY_ALERT" not in result_entry:
            send_telegram_message(f"🌅 **இன்ட்ராடே ஸ்மார்ட் என்ட்ரி அலர்ட்**\n\n{result_entry}")
            print("Entry Alert Sent!")
        else:
            print("No valid entry alert generated.")
    
    # 2. Exit Alerts
    print("Checking Exit Alerts...")
    messages_exit = await fetch_recent_messages(hours=1)
    if messages_exit:
        result_exit = generate_exit_alerts(messages_exit) # 👈 இங்கே generate_exit_alerts தான் இருக்க வேண்டும்
        print(f"DEBUG EXIT AI Response: {result_exit}") 
        
        # 👇 AI பதில் காலியாக இல்லை என்றால், மற்றும் NO_EXIT_ALERT இல்லை என்றால் மட்டும் அனுப்பு
        if result_exit and result_exit.strip() != "" and "NO_EXIT_ALERT" not in result_exit:
            send_telegram_message(f"🚨 **இன்ட்ராடே எக்ஸிட் அலர்ட்**\n\n{result_exit}")
            print("Exit Alert Sent!")
        else:
            print("No valid exit alert generated.")

if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
