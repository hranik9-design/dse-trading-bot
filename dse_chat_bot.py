import os
import re
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np
import pandas as pd
import requests
import telebot
from telebot import types
from ta.momentum import RSIIndicator
from ta.trend import EMAIndicator, MACD
from ta.volatility import AverageTrueRange, BollingerBands

# Render-এর পোর্ট বাইন্ডিং এরর এড়ানোর জন্য ডামি ওয়েব সার্ভার
class HealthCheckHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Bot is running alive!")

    def do_HEAD(self):
        self.send_response(200)
        self.send_header('Content-type', 'text/plain')
        self.end_headers()

def run_dummy_server():
    port = int(os.environ.get("PORT", 8080))
    server = HTTPServer(("0.0.0.0", port), HealthCheckHandler)
    server.serve_forever()

threading.Thread(target=run_dummy_server, daemon=True).start()

# Render Environment Variable থেকে Bot Token নেওয়া হচ্ছে
BOT_TOKEN = os.environ.get("BOT_TOKEN")
bot = telebot.TeleBot(BOT_TOKEN)

# ব্যাকআপ লিস্ট (কোনো কারণে DSE ওয়েবসাইট ডাউন থাকলে এটি কাজ করবে)
BACKUP_SYMBOLS = [
    "GP", "SQURPHARMA", "ROBI", "BRACBANK", "WALTONHIL", "BATBC", 
    "PUBALIBANK", "MARICO", "BERGERPBL", "UPGDCL", "BXPHARMA", "LHBL",
    "BEXIMCO", "RENATA", "CITYBANK", "EBL", "OLYMPIC", "ISLAMIBANK",
    "DUTCHBANGL", "ACMELAB", "BEACONPHAR", "BSC", "BSCPLC", "POWERGRID"
]

def get_all_dse_symbols():
    try:
        url = "https://dse.com.bd"
        headers = {"User-Agent": "Mozilla/5.0"}
        res = requests.get(url, headers=headers, timeout=10)
        
        codes = re.findall(r'\b([A-Z0-9&()-]{2,12})\s+\d{1,4}(?:,\d{3})*\.\d{2}\b', res.text)
        unique_codes = sorted(list(set(codes)))
        
        if len(unique_codes) > 50:
            return unique_codes
        return BACKUP_SYMBOLS
    except Exception as e:
        print("DSE Symbol Fetch Error:", e)
        return BACKUP_SYMBOLS

# বট চালু হওয়ার সময় একবারই সব শেয়ারের তালিকা লোড হবে
DSE_SYMBOLS = get_all_dse_symbols()
print(f"মোট {len(DSE_SYMBOLS)}টি DSE শেয়ার লোড হয়েছে!")

# চ্যাটে টাইপ করলে সাজেশন দেখানোর ইনলাইন হ্যান্ডলার (টাইমফ্রেম সাপোর্টসহ)
@bot.inline_handler(lambda query: True)
def inline_share_search(inline_query):
    try:
        raw_text = inline_query.query.strip().upper()
        parts = raw_text.split()
        search_text = parts[0] if parts else ""
        extra_timeframe = f" {' '.join(parts[1:])}" if len(parts) > 1 else ""
        
        if not search_text:
            matched_symbols = DSE_SYMBOLS[:10]
        else:
            starts_with = [s for s in DSE_SYMBOLS if s.startswith(search_text)]
            contains = [s for s in DSE_SYMBOLS if search_text in s and s not in starts_with]
            matched_symbols = (starts_with + contains)[:15]

        results = []
        for idx, symbol in enumerate(matched_symbols):
            final_cmd = f"{symbol}{extra_timeframe}"
            item = types.InlineQueryResultArticle(
                id=str(idx),
                title=f"📈 {final_cmd}",
                description=f"{final_cmd} এর টেকনিক্যাল অ্যানালাইসিস দেখতে ক্লিক করুন",
                input_message_content=types.InputTextMessageContent(
                    message_text=final_cmd
                )
            )
            results.append(item)

        bot.answer_inline_query(inline_query.id, results, cache_time=10)
    except Exception as e:
        print("Inline Error:", e)

# ====================== ১. ইউজার ইনপুট পার্সার (দিন, মাস, বছর, কাস্টম রেঞ্জ) ======================
def parse_user_query(text: str):
    text = text.strip().upper()
    today = datetime.now()
    
    # কাস্টম রেঞ্জ চেক: যেমন GP 2026-01-01 TO 2026-06-30 বা GP 2026-01-01 2026-06-30
    range_match = re.match(r'^([A-Z0-9.\-&()]+)\s+(\d{4}-\d{2}-\d{2})\s*(?:TO|-)?\s*(\d{4}-\d{2}-\d{2})$', text)
    if range_match:
        symbol = range_match.group(1)
        start_str = range_match.group(2)
        end_str = range_match.group(3)
        label = f"{start_str} থেকে {end_str}"
        return symbol, start_str, end_str, label

    # দিন, মাস বা বছর চেক: যেমন GP 30D, GP 15, GP 6M, GP 2Y
    period_match = re.match(r'^([A-Z0-9.\-&()]+)\s+(\d+)\s*([DMY]?)$', text)
    if period_match:
        symbol = period_match.group(1)
        num = int(period_match.group(2))
        unit = period_match.group(3) or 'D'
        
        if unit == 'D':
            days = num
            label = f"গত {num} দিন"
        elif unit == 'M':
            days = num * 30
            label = f"গত {num} মাস"
        elif unit == 'Y':
            days = num * 365
            label = f"গত {num} বছর"
        else:
            days = 365
            label = "গত ১ বছর"
            
        start_str = (today - timedelta(days=days)).strftime("%Y-%m-%d")
        end_str = today.strftime("%Y-%m-%d")
        return symbol, start_str, end_str, label

    # শুধু শেয়ারের নাম লিখলে ডিফল্ট ৩৬৫ দিন
    symbol = text.split()[0]
    start_str = (today - timedelta(days=365)).strftime("%Y-%m-%d")
    end_str = today.strftime("%Y-%m-%d")
    return symbol, start_str, end_str, "গত ১ বছর (ডিফল্ট)"

# ====================== ২. হিস্টোরিক্যাল ডাটা সংগ্রহ ======================
def get_historical_dse(symbol: str, start_date: str, end_date: str):
    fetch_start = (datetime.strptime(start_date, "%Y-%m-%d") - timedelta(days=75)).strftime("%Y-%m-%d")

    try:
        import bdshare
        if hasattr(bdshare, 'get_historical_data'):
            df = bdshare.get_historical_data(fetch_start, end_date, symbol)
        else:
            df = bdshare.get_hist_data(fetch_start, end_date, symbol)

        if df is not None and not df.empty:
            df = df.reset_index()
            df.columns = [str(c).strip().upper() for c in df.columns]
            
            rename_map = {}
            for col in df.columns:
                if col == 'DATE' and 'Date' not in rename_map.values():
                    rename_map[col] = 'Date'
                elif col in ['OPENP', 'OPEN'] and 'Open' not in rename_map.values():
                    rename_map[col] = 'Open'
                elif col == 'HIGH' and 'High' not in rename_map.values():
                    rename_map[col] = 'High'
                elif col == 'LOW' and 'Low' not in rename_map.values():
                    rename_map[col] = 'Low'
                elif col in ['CLOSEP', 'CLOSE', 'LTP'] and 'Close' not in rename_map.values():
                    rename_map[col] = 'Close'
                elif col == 'VOLUME' and 'Volume' not in rename_map.values():
                    rename_map[col] = 'Volume'

            df = df.rename(columns=rename_map)
            df = df.loc[:, ~df.columns.duplicated()].copy()

            if 'Date' in df.columns and 'Close' in df.columns:
                df['Date'] = pd.to_datetime(df['Date'])
                df = df.sort_values('Date').reset_index(drop=True)
                return df
    except Exception as e:
        print(f"⚠️ ডাটা আনতে এরর ({symbol}): {e}")
    return None

# ====================== ৩. টেকনিক্যাল ও পিরিয়ড অ্যানালাইসিস ======================
def analyze_stock(symbol: str, start_date: str, end_date: str, label: str):
    df = get_historical_dse(symbol, start_date, end_date)
    if df is None or len(df) < 5:
        return None

    df = df.loc[:, ~df.columns.duplicated()].copy()
    for col in ['Open', 'High', 'Low', 'Close', 'Volume']:
        if col in df.columns:
            series_data = df[col].iloc[:, 0] if isinstance(df[col], pd.DataFrame) else df[col]
            df[col] = pd.to_numeric(series_data.astype(str).str.replace(',', '', regex=False), errors='coerce')

    df = df.dropna(subset=['Close']).reset_index(drop=True)
    if len(df) < 5:
        return None

    close = df['Close']
    high = df['High'] if 'High' in df.columns else close
    low = df['Low'] if 'Low' in df.columns else close
    volume = df['Volume'] if 'Volume' in df.columns else pd.Series([1]*len(df))

    # ইন্ডিকেটর ক্যালকুলেশন
    df['EMA20'] = EMAIndicator(close, min(20, len(df)-1)).ema_indicator()
    df['EMA50'] = EMAIndicator(close, min(50, len(df)-1)).ema_indicator()
    macd = MACD(close)
    df['MACD'] = macd.macd()
    df['MACD_Signal'] = macd.macd_signal()
    df['MACD_Hist'] = macd.macd_diff()
    df['RSI'] = RSIIndicator(close, min(14, len(df)-1)).rsi()
    bb = BollingerBands(close, min(20, len(df)-1), 2)
    df['BB_Middle'] = bb.bollinger_mavg()
    df['BB_Lower'] = bb.bollinger_lband()
    df['ATR'] = AverageTrueRange(high, low, close, min(14, len(df)-1)).average_true_range()
    df['Vol_SMA'] = volume.rolling(min(20, len(df))).mean()
    df['Vol_Ratio'] = volume / df['Vol_SMA']

    # ইউজারের চাওয়া নির্দিষ্ট তারিখ রেঞ্জ অনুযায়ী ফিল্টার
    target_df = df[(df['Date'] >= pd.to_datetime(start_date)) & (df['Date'] <= pd.to_datetime(end_date))]
    if target_df.empty:
        target_df = df.tail(10)

    period_high = target_df['High'].max()
    period_low = target_df['Low'].min()
    period_start_close = target_df.iloc[0]['Close']
    period_end_close = target_df.iloc[-1]['Close']
    period_return = ((period_end_close - period_start_close) / period_start_close) * 100 if period_start_close != 0 else 0
    avg_vol = target_df['Volume'].mean() if 'Volume' in target_df.columns else 0
    trading_days = len(target_df)

    latest = target_df.iloc[-1]
    prev = target_df.iloc[-2] if len(target_df) >= 2 else latest

    # স্কোরিং সিস্টেম
    score = 0
    if not pd.isna(latest['EMA20']) and not pd.isna(latest['EMA50']):
        if latest['Close'] > latest['EMA20'] > latest['EMA50']:
            score += 25
        elif latest['Close'] < latest['EMA20'] < latest['EMA50']:
            score -= 25

    if not pd.isna(latest['MACD']) and not pd.isna(latest['MACD_Signal']):
        if latest['MACD'] > latest['MACD_Signal'] and latest['MACD_Hist'] >= prev['MACD_Hist']:
            score += 20
        elif latest['MACD'] < latest['MACD_Signal'] and latest['MACD_Hist'] <= prev['MACD_Hist']:
            score -= 20

    rsi = latest['RSI'] if not pd.isna(latest['RSI']) else 50.0
    if (45 <= rsi <= 65) or rsi < 30:
        score += 15
    elif rsi > 70 or (30 <= rsi <= 40):
        score -= 15

    if not pd.isna(latest['BB_Middle']):
        if latest['Close'] > latest['BB_Middle']:
            score += 15
        elif latest['Close'] < latest['BB_Lower']:
            score -= 15

    vol_ratio = latest['Vol_Ratio'] if not pd.isna(latest['Vol_Ratio']) else 1.0
    if latest['Close'] > prev['Close'] and vol_ratio > 1.5:
        score += 20
    elif latest['Close'] < prev['Close'] and vol_ratio > 1.5:
        score -= 20

    if score >= 60:
        signal = "🟢 STRONG BUY"
    elif score >= 35:
        signal = "🟡 BUY"
    elif score <= -60:
        signal = "🔴 STRONG SELL"
    elif score <= -35:
        signal = "🟠 SELL"
    else:
        signal = "⚪ NEUTRAL"

    atr = latest['ATR'] if not pd.isna(latest['ATR']) else (latest['Close'] * 0.02)
    return {
        "symbol": symbol,
        "label": label,
        "trading_days": trading_days,
        "actual_start": target_df.iloc[0]['Date'].strftime("%Y-%m-%d"),
        "actual_end": target_df.iloc[-1]['Date'].strftime("%Y-%m-%d"),
        "close": latest['Close'],
        "period_high": period_high,
        "period_low": period_low,
        "period_return": period_return,
        "avg_vol": avg_vol,
        "score": score,
        "signal": signal,
        "rsi": rsi,
        "macd": latest['MACD'] if not pd.isna(latest['MACD']) else 0.0,
        "macd_sig": latest['MACD_Signal'] if not pd.isna(latest['MACD_Signal']) else 0.0,
        "ema20": latest['EMA20'] if not pd.isna(latest['EMA20']) else latest['Close'],
        "ema50": latest['EMA50'] if not pd.isna(latest['EMA50']) else latest['Close'],
        "vol_ratio": vol_ratio,
        "stop_loss": latest['Close'] - (1.5 * atr),
        "target": latest['Close'] + (2.5 * atr)
    }

# ====================== ৪. টেলিগ্রাম মেসেজ হ্যান্ডলার ======================
@bot.message_handler(commands=['start', 'help'])
def send_welcome(message):
    text = (
        "📊 **DSE Custom Timeframe Bot**\n\n"
        "যেকোনো শেয়ারের নির্দিষ্ট সময়সীমার ডাটা ও সিগন্যাল পেতে নিচের ফরম্যাটে লিখুন:\n\n"
        "🔹 `GP` — ডিফল্ট ১ বছরের রিপোর্ট\n"
        "🔹 `GP 30d` বা `GP 15` — গত ৩০ বা ১৫ দিনের ডাটা\n"
        "🔹 `GP 6m` — গত ৬ মাসের ডাটা\n"
        "🔹 `GP 2y` — গত ২ বছরের ডাটা\n"
        "🔹 `GP 2026-01-01 to 2026-06-30` — নির্দিষ্ট তারিখ রেঞ্জ"
    )
    bot.reply_to(message, text, parse_mode="Markdown")

@bot.message_handler(func=lambda message: True)
def handle_stock_query(message):
    bot.send_chat_action(message.chat.id, 'typing')
    try:
        symbol, start_str, end_str, label = parse_user_query(message.text)
        print(f"📩 কোয়েরি: {symbol} | রেঞ্জ: {start_str} -> {end_str} ({label})")

        res = analyze_stock(symbol, start_str, end_str, label)
        if res is None:
            bot.reply_to(message, f"❌ `{symbol}`-এর জন্য `{label}` সময়সীমায় কোনো ডাটা পাওয়া যায়নি।", parse_mode="Markdown")
            return

        macd_status = "Bullish 🔼" if res['macd'] > res['macd_sig'] else "Bearish 🔽"
        ret_icon = "📈" if res['period_return'] >= 0 else "📉"

        reply = (
            f"📌 **{res['symbol']} — {res['label']}**\n"
            f"🗓 রেঞ্জ: `{res['actual_start']}` ➔ `{res['actual_end']}` ({res['trading_days']} কার্যদিবস)\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"🚦 **সিগন্যাল:** {res['signal']} (Score: **{res['score']}**)\n"
            f"💰 **সর্বশেষ ক্লোজিং:** {res['close']:.2f} ৳\n"
            f"{ret_icon} **পিরিয়ড রিটার্ন:** {res['period_return']:+.2f}%\n\n"
            f"📏 **পিরিয়ড রেঞ্জ ও ভলিউম:**\n"
            f"• **সর্বোচ্চ (Resistance):** {res['period_high']:.2f} ৳\n"
            f"• **সর্বনিম্ন (Support):** {res['period_low']:.2f} ৳\n"
            f"• **গড় ভলিউম:** {res['avg_vol']:,.0f}\n\n"
            f"📊 **ইন্ডিকেটর (সর্বশেষ দিন অনুযায়ী):**\n"
            f"• **RSI (14):** {res['rsi']:.1f}\n"
            f"• **MACD:** {macd_status} ({res['macd']:.2f})\n"
            f"• **EMA 20 / 50:** {res['ema20']:.1f} / {res['ema50']:.1f}\n"
            f"• **Volume Ratio:** {res['vol_ratio']:.2f}x\n\n"
            f"🎯 **ATR ট্রেড প্ল্যান:**\n"
            f"• **Target:** {res['target']:.2f} ৳ | **SL:** {res['stop_loss']:.2f} ৳\n"
            f"━━━━━━━━━━━━━━━━━━"
        )
        bot.reply_to(message, reply, parse_mode="Markdown")

    except Exception as e:
        print(f"❌ এরর: {e}")
        bot.reply_to(message, f"⚠️ ভুল ফরম্যাট বা সিস্টেম এরর। উদাহরণ: `GP 30d` অথবা `GP 2026-01-01 to 2026-06-30`", parse_mode="Markdown")

print("🤖 DSE Custom Timeframe Bot চালু হয়েছে...")
bot.remove_webhook()
bot.infinity_polling(skip_pending=True)
