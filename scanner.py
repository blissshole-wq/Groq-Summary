import yfinance as yf
import pandas as pd
import pandas_ta_classic as ta 
import requests
import os
import json
from groq import Groq

# ரகசியங்கள்
BOT_TOKEN = os.environ.get("BOT_TOKEN") 
CHAT_ID = os.environ.get("CHAT_ID")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
NEWS_API_KEY = os.environ.get("NEWS_API_KEY")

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

def check_technical_setup(symbol):
    ticker = yf.Ticker(f"{symbol}.NS")
    df = ticker.history(period="3mo", interval="1d")
    
    if df.empty:
        return False, "Data not found"

    df['SMA_20'] = ta.sma(df['Close'], length=20)
    df['RSI'] = ta.rsi(df['Close'], length=14)
    
    latest_close = df['Close'].iloc[-1]
    sma_20 = df['SMA_20'].iloc[-1]
    rsi = df['RSI'].iloc[-1]

    if latest_close > sma_20 and rsi < 60:
        return True, f"Price: ₹{latest_close:.2f} | RSI: {rsi:.2f}"
    else:
        return False, f"Failed Tech Check (RSI: {rsi:.2f})"

def get_news_sentiment(symbol):
    """செய்திகளை எடுத்து, பொருத்தமானதா என்று பரிசோதிக்கிறது"""
    try:
        # தேடலை மேம்படுத்த: "SYMBOL stock" என்று தேடுகிறோம்
        query = f"{symbol} stock"
        url = f"https://newsapi.org/v2/everything?q={query}&apiKey={NEWS_API_KEY}&language=en&pageSize=3&sortBy=publishedAt"
        response = requests.get(url).json()
        
        articles = response.get("articles", [])
        if not articles:
            return None # செய்தி இல்லை என்றால் விட்டுவிடு
        
        news_text = "\n".join([f"- {a['title']}: {a['description']}" for a in articles])
        
        prompt = f"""
        Analyze the following news headlines for the stock '{symbol}':
        {news_text}
        
        Is the news directly related to the company '{symbol}'? 
        If NOT related (e.g., just a stadium name or unrelated), reply with exactly: "IRRELEVANT"
        
        If related, what is the sentiment? Reply in exactly this format:
        [Positive/Negative/Neutral] - [1 line reason]
        """
        
        chat_completion = ai_client.chat.completions.create(
            messages=[{"role": "user", "content": prompt}],
            model="openai/gpt-oss-20b",
            temperature=0.3
        )
        result = chat_completion.choices[0].message.content.strip()
        
        # AI சொன்னது IRRELEVANT என்றால், அதைத் தவிர்க்கவும்
        if "IRRELEVANT" in result.upper():
            return None
        return result
        
    except Exception as e:
        return None

def run_confluence_scanner():
    print("Starting Confluence Scanner...")
    
    # 👇 50-100 பங்குகள் வரை சேர்க்கலாம்
fundamental_stocks = [
        "HAL", "TATAPOWER", "NMDC", "RELIANCE", "TCS", 
        "SBIN", "BANKBARODA", "CANARABANK", "PFC", "RECLTD", "GILLETTE", "CARTRADE", "NEULANDLAB", "GALLANTT", "360 ONE", "NATIONALUM", "Amber Enterp.", "PTCIL", "ACUTAAS", "Aegis Logistics", "HINDZINC", "GODFRYPHLP", "BRIGADE", "MCX", "HSCL", 
        "HEROMOTOR", "BAJAJHLDNG", "GRANULES", "OBEROIRLTY", "CHOICEIN", "NETWEB", "BPCL", "CUB", "APLAPOLLO", "MARUTI", "IFCI", "Bajaj-auto", "ATHER", "JWL", "POLYCAB", "MINDACORP", "NAVA",
        "VOLTAS", "PIIND", "BIKAJI", "ZYDUSWELL", "LUPIN", "THERMAX", "HBLENGINE", "MMTC", "RADICO", "VEDL", "NACL", "GLAXO", "SUNPHARMA", "POLYMED", "MARICO", "ITI", "ATGL", 
        "PAYTM", "ETERNAL", "NAVINFLUOR", "DIXON", "AUROPHARMA", "KALYANKJIL", "MSUMI", "THERMAX", "PRESTIGE"
    ] 
    
    best_buy_picks = []
    
    for stock in fundamental_stocks:
        print(f"Checking {stock}...")
        is_tech_good, details = check_technical_setup(stock)
        
        if is_tech_good:
            print(f"  - {stock} Tech is GOOD. Checking News...")
            sentiment = get_news_sentiment(stock)
            
            # செய்தி தொடர்பில்லாதது என்றால் (None), அதைத் தவிர்க்கவும்
            if sentiment:
                best_buy_picks.append(f"✅ *{stock}*\nChart: {details}\nNews: {sentiment}")
            else:
                print(f"  - {stock} News is irrelevant or missing. Skipping.")
                
    if best_buy_picks:
        alert_message = "🔥 *CONFLUENCE BUY ALERTS!* (Tech + News)\n\n" + "\n\n".join(best_buy_picks)
        send_telegram_alert(alert_message)
        print("Alerts sent to Telegram!")
    else:
        print("No Confluence setups found today.")

if __name__ == "__main__":
    run_confluence_scanner()
