import os
import re
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import pandas as pd
import requests
import telebot
from telebot import types
from ta.momentum import RSIIndicator
from ta.trend import EMAIndicator, MACD
from ta.volatility import AverageTrueRange, BollingerBands

class HealthCheckHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Bot is running!")

    def do_HEAD(self):
        self.send_response(200)
        self.send_header('Content-type', 'text/plain')
        self.end_headers()

def run_dummy_server():
    port = int(os.environ.get("PORT", 8080))
    HTTPServer(("0.0.0.0", port), HealthCheckHandler).serve_forever()

threading.Thread(target=run_dummy_server, daemon=True).start()

BOT_TOKEN = os.environ.get("BOT_TOKEN")
bot = telebot.TeleBot(BOT_TOKEN)

FALLBACK_SYMBOLS = [
    "GP", "SQURPHARMA", "ROBI", "BRACBANK", "WALTONHIL", "BATBC", "UPGDCL",
    "MARICO", "BERGERPBL", "BXPHARMA", "LHBL", "BEXIMCO", "RENATA", "CITYBANK",
    "EBL", "OLYMPIC", "ISLAMIBANK", "DUTCHBANGL", "ACMELAB", "BEACONPHAR",
    "BSC", "BSCPLC", "POWERGRID", "PUBALIBANK", "PRIMEBANK", "IBNSINA"
]

def load_all_symbols():
    symbols = set(FALLBACK_SYMBOLS)
    
    # ১. bdshare লাইব্রেরি থেকে লাইভ ট্রেড ডাটার সব সিম্বল লোড
    try:
        import bdshare
        live_df = bdshare.get_current_trade_data()
        if live_df is not None and not live_df.empty:
            for col in live_df.columns:
                if "SYMBOL" in str(col).upper() or "CODE" in str(col).upper():
                    found = live_df[col].dropna().astype(str).str.strip().tolist()
                    symbols.update([s for s in found if len(s) >= 2 and s != "TRADING CODE"])
    except Exception as e:
        print("bdshare symbol load warning:", e)

    # ২. ব্যাকআপ হিসেবে DSE-এর অফিশিয়াল পেজ থেকে সিম্বল স্ক্র্যাপ
    if len(symbols) < 100:
        dse_urls = [
            "https://dsebd.org",
            "https://dsebd.org"
        ]
        for url in dse_urls:
            try:
                res = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
                found = re.findall(r'displayCompany\.php\?name=([A-Z0-9.\-&()]+)', res.text)
                symbols.update(found)
                if len(symbols) > 100:
                    break
            except Exception as e:
                print("DSE scrape warning:", e)

    return sorted(list(symbols))

DSE_SYMBOLS = load_all_symbols()
print(f"মোট {len(DSE_SYMBOLS)}টি DSE সিম্বল লোড হয়েছে।")

def get_main_menu_markup():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("📋 A–Z শেয়ার তালিকা", callback_data="menu_az"),
        types.InlineKeyboardButton("🔥 জনপ্রিয় শেয়ার", callback_data="menu_popular")
    )
    return markup

def get_az_markup():
    markup = types.InlineKeyboardMarkup(row_width=6)
    letters = ["0-9"] + [chr(i) for i in range(65, 91)]
    buttons = [types.InlineKeyboardButton(ltr, callback_data=f"az_{ltr}") for ltr in letters]
    markup.add(*buttons)
    markup.add(types.InlineKeyboardButton("🔥 জনপ্রিয় শেয়ার", callback_data="menu_popular"))
    return markup

def get_timeframe_markup(symbol):
    markup = types.InlineKeyboardMarkup(row_width=4)
    markup.add(
        types.InlineKeyboardButton("15D", callback_data=f"tf_{symbol}_15D"),
        types.InlineKeyboardButton("30D", callback_data=f"tf_{symbol}_30D"),
        types.InlineKeyboardButton("6M", callback_data=f"tf_{symbol}_6M"),
        types.InlineKeyboardButton("1Y", callback_data=f"tf_{symbol}_1Y")
    )
    markup.add(
        types.InlineKeyboardButton("📋 A–Z তালিকা", callback_data="menu_az"),
        types.InlineKeyboardButton("🔥 জনপ্রিয় শেয়ার", callback_data="menu_popular")
    )
    return markup

@bot.inline_handler(lambda query: True)
def inline_share_search(inline_query):
    try:
        raw_text = inline_query.query.strip().upper()
        parts = raw_text.split()
        search_text = parts[0] if parts else ""
        extra_tf = f" {' '.join(parts[1:])}" if len(parts) > 1 else ""

        if not search_text:
            matched = DSE_SYMBOLS[:15]
        else:
            starts = [s for s in DSE_SYMBOLS if s.startswith(search_text)]
            contains = [s for s in DSE_SYMBOLS if search_text in s and s not in starts]
            matched = (starts + contains)[:20]

        results = []
        for idx, sym in enumerate(matched):
            cmd = f"{sym}{extra_tf}"
            results.append(
                types.InlineQueryResultArticle(
                    id=str(idx),
                    title=f"📈 {cmd}",
                    description=f"{cmd} এর অ্যানালাইসিস দেখতে ক্লিক করুন",
                    input_message_content=types.InputTextMessageContent(message_text=cmd)
                )
            )
        bot.answer_inline_query(inline_query.id, results, cache_time=10)
    except Exception as e:
        print("Inline Error:", e)

def parse_user_query(text: str):
    text = text.strip().upper()
    today = datetime.now()

    range_match = re.match(r'^([A-Z0-9.\-&()]+)\s+(\d{4}-\d{2}-\d{2})\s*(?:TO|-)?\s*(\d{4}-\d{2}-\d{2})$', text)
    if range_match:
        sym, s_dt, e_dt = range_match.group(1), range_match.group(2), range_match.group(3)
        return sym, s_dt, e_dt, f"{s_dt} থেকে {e_dt}"

    period_match = re.match(r'^([A-Z0-9.\-&()]+)\s+(\d+)\s*([DMY]?)$', text)
    if period_match:
        sym = period_match.group(1)
        num = int(period_match.group(2))
        unit = period_match.group(3) or 'D'
        days = num if unit == 'D' else (num * 30 if unit == 'M' else num * 365)
        unit_bn = "দিন" if unit == 'D' else ("মাস" if unit == 'M' else "বছর")
        s_dt = (today - timedelta(days=days)).strftime("%Y-%m-%d")
        e_dt = today.strftime("%Y-%m-%d")
        return sym, s_dt, e_dt, f"গত {num} {unit_bn}"

    sym = text.split()[0]
    s_dt = (today - timedelta(days=365)).strftime("%Y-%m-%d")
    e_dt = today.strftime("%Y-%m-%d")
    return sym, s_dt, e_dt, "গত ১ বছর (ডিফল্ট)"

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
                return df.sort_values('Date').reset_index(drop=True)
    except Exception as e:
        print(f"Data fetch error ({symbol}): {e}")
    return None

def analyze_stock(symbol: str, start_date: str, end_date: str, label: str):
    df = get_historical_dse(symbol, start_date, end_date)
    if df is None or len(df) < 5:
        return None

    df = df.loc[:, ~df.columns.duplicated()].copy()
    for col in ['Open', 'High', 'Low', 'Close', 'Volume']:
        if col in df.columns:
            s_data = df[col].iloc[:, 0] if isinstance(df[col], pd.DataFrame) else df[col]
            df[col] = pd.to_numeric(s_data.astype(str).str.replace(',', '', regex=False), errors='coerce')

    df = df.dropna(subset=['Close']).reset_index(drop=True)
    if len(df) < 5:
        return None

    close = df['Close']
    high = df['High'] if 'High' in df.columns else close
    low = df['Low'] if 'Low' in df.columns else close
    volume = df['Volume'] if 'Volume' in df.columns else pd.Series([1]*len(df))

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

    target_df = df[(df['Date'] >= pd.to_datetime(start_date)) & (df['Date'] <= pd.to_datetime(end_date))]
    if target_df.empty:
        target_df = df.tail(10)

    p_high = target_df['High'].max()
    p_low = target_df['Low'].min()
    s_close = target_df.iloc[0]['Close']
    e_close = target_df.iloc[-1]['Close']
    p_ret = ((e_close - s_close) / s_close) * 100 if s_close != 0 else 0
    avg_vol = target_df['Volume'].mean() if 'Volume' in target_df.columns else 0

    latest = target_df.iloc[-1]
    prev = target_df.iloc[-2] if len(target_df) >= 2 else latest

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
        "trading_days": len(target_df),
        "actual_start": target_df.iloc[0]['Date'].strftime("%Y-%m-%d"),
        "actual_end": target_df.iloc[-1]['Date'].strftime("%Y-%m-%d"),
        "close": latest['Close'],
        "period_high": p_high,
        "period_low": p_low,
        "period_return": p_ret,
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

def build_report_text(res):
    macd_status = "Bullish 🔼" if res['macd'] > res['macd_sig'] else "Bearish 🔽"
    ret_icon = "📈" if res['period_return'] >= 0 else "📉"
    return (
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

@bot.message_handler(commands=['start', 'help'])
def send_welcome(message):
    text = (
        f"📊 **DSE Custom Timeframe Bot** ({len(DSE_SYMBOLS)}টি শেয়ার লোড করা)\n\n"
        "নিচের বাটন চেপে সহজেই শেয়ার বাছাই করুন অথবা সরাসরি চ্যাটে লিখুন:\n"
        "🔹 `GP` | `GP 30d` | `GP 6m` | `GP 2y`\n"
        "🔹 `GP 2026-01-01 to 2026-06-30`"
    )
    bot.reply_to(message, text, parse_mode="Markdown", reply_markup=get_main_menu_markup())

@bot.message_handler(commands=['list'])
def send_az_menu(message):
    bot.reply_to(
        message,
        f"📋 **DSE শেয়ার তালিকা ({len(DSE_SYMBOLS)}টি)**\nযেকোনো একটি অক্ষর বেছে নিন:",
        parse_mode="Markdown",
        reply_markup=get_az_markup()
    )

@bot.callback_query_handler(func=lambda call: True)
def handle_callbacks(call):
    try:
        data = call.data
        if data == "menu_az":
            bot.edit_message_text(
                f"📋 **DSE শেয়ার তালিকা ({len(DSE_SYMBOLS)}টি)**\nযেকোনো একটি অক্ষর বেছে নিন:",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                parse_mode="Markdown",
                reply_markup=get_az_markup()
            )
            bot.answer_callback_query(call.id)

        elif data == "menu_popular":
            markup = types.InlineKeyboardMarkup(row_width=3)
            btns = [types.InlineKeyboardButton(s, callback_data=f"stock_{s}") for s in FALLBACK_SYMBOLS[:24]]
            markup.add(*btns)
            markup.add(types.InlineKeyboardButton("📋 A–Z সব শেয়ার দেখুন", callback_data="menu_az"))
            bot.edit_message_text(
                "🔥 **জনপ্রিয় DSE শেয়ারসমূহ:**\nরিপোর্ট দেখতে যেকোনো শেয়ারে ক্লিক করুন:",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                parse_mode="Markdown",
                reply_markup=markup
            )
            bot.answer_callback_query(call.id)

        elif data.startswith("az_"):
            ltr = data.split("_")[1]
            if ltr == "0-9":
                filtered = [s for s in DSE_SYMBOLS if s[0].isdigit()]
            else:
                filtered = [s for s in DSE_SYMBOLS if s.startswith(ltr)]

            if not filtered:
                bot.answer_callback_query(call.id, f"'{ltr}' দিয়ে কোনো শেয়ার পাওয়া যায়নি!", show_alert=True)
                return

            markup = types.InlineKeyboardMarkup(row_width=3)
            btns = [types.InlineKeyboardButton(s, callback_data=f"stock_{s}") for s in filtered[:90]]
            markup.add(*btns)
            markup.add(types.InlineKeyboardButton("⬅️ A–Z মেনুতে ফিরুন", callback_data="menu_az"))

            bot.edit_message_text(
                f"🔤 **'{ltr}' দিয়ে শুরু শেয়ারসমূহ ({len(filtered)}টি):**\nরিপোর্ট দেখতে শেয়ারের নামে ক্লিক করুন:",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                parse_mode="Markdown",
                reply_markup=markup
            )
            bot.answer_callback_query(call.id)

        elif data.startswith("stock_"):
            symbol = data.split("_", 1)[1]
            bot.answer_callback_query(call.id, f"{symbol} লোড হচ্ছে...")
            bot.send_chat_action(call.message.chat.id, 'typing')
            sym, s_dt, e_dt, label = parse_user_query(symbol)
            res = analyze_stock(sym, s_dt, e_dt, label)
            if res is None:
                bot.send_message(call.message.chat.id, f"❌ `{symbol}`-এর ডাটা পাওয়া যায়নি।", parse_mode="Markdown")
                return
            bot.send_message(
                call.message.chat.id,
                build_report_text(res),
                parse_mode="Markdown",
                reply_markup=get_timeframe_markup(symbol)
            )

        elif data.startswith("tf_"):
            _, symbol, tf = data.split("_", 2)
            bot.answer_callback_query(call.id, f"{symbol} ({tf}) আপডেট হচ্ছে...")
            sym, s_dt, e_dt, label = parse_user_query(f"{symbol} {tf}")
            res = analyze_stock(sym, s_dt, e_dt, label)
            if res is None:
                return
            bot.edit_message_text(
                build_report_text(res),
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                parse_mode="Markdown",
                reply_markup=get_timeframe_markup(symbol)
            )
    except Exception as e:
        print("Callback Error:", e)

@bot.message_handler(func=lambda message: True)
def handle_stock_query(message):
    bot.send_chat_action(message.chat.id, 'typing')
    try:
        symbol, start_str, end_str, label = parse_user_query(message.text)
        res = analyze_stock(symbol, start_str, end_str, label)
        if res is None:
            bot.reply_to(
                message,
                f"❌ `{symbol}`-এর জন্য কোনো ডাটা পাওয়া যায়নি। নিচের বাটন থেকে সঠিক শেয়ার বাছাই করুন:",
                parse_mode="Markdown",
                reply_markup=get_main_menu_markup()
            )
            return

        bot.reply_to(
            message,
            build_report_text(res),
            parse_mode="Markdown",
            reply_markup=get_timeframe_markup(symbol)
        )
    except Exception as e:
        print(f"Error: {e}")
        bot.reply_to(message, "⚠️ ভুল ফরম্যাট। উদাহরণ: `GP 30d` অথবা `/list` চাপুন।", parse_mode="Markdown")

print("🤖 DSE Custom Timeframe Bot চালু হয়েছে...")
bot.remove_webhook()
bot.infinity_polling(skip_pending=True)
