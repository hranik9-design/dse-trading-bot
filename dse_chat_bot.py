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

class PingHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"OK")

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

threading.Thread(
    target=lambda: HTTPServer(("0.0.0.0", int(os.environ.get("PORT", 8080))), PingHandler).serve_forever(),
    daemon=True
).start()

bot = telebot.TeleBot(os.environ.get("BOT_TOKEN"))

CORE_TICKERS = [
    "GP", "SQURPHARMA", "ROBI", "BRACBANK", "WALTONHIL", "BATBC", "UPGDCL",
    "MARICO", "BERGERPBL", "BXPHARMA", "LHBL", "BEXIMCO", "RENATA", "CITYBANK",
    "EBL", "OLYMPIC", "ISLAMIBANK", "DUTCHBANGL", "ACMELAB", "BEACONPHAR",
    "BSC", "BSCPLC", "POWERGRID", "PUBALIBANK", "PRIMEBANK", "IBNSINA"
]

def fetch_dse_tickers():
    tickers = set(CORE_TICKERS)
    try:
        import bdshare
        df = bdshare.get_current_trade_data()
        if df is not None and not df.empty:
            for col in df.columns:
                if "SYMBOL" in str(col).upper() or "CODE" in str(col).upper():
                    items = df[col].dropna().astype(str).str.strip().tolist()
                    tickers.update(s for s in items if len(s) >= 2 and s != "TRADING CODE")
    except Exception as err:
        print("bdshare warning:", err)

    if len(tickers) < 100:
        for url in [
            "https://dsebd.org",
            "https://dsebd.org"
        ]:
            try:
                resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
                tickers.update(re.findall(r'displayCompany\.php\?name=([A-Z0-9.\-&()]+)', resp.text))
                if len(tickers) > 100:
                    break
            except Exception as err:
                print("scrape warning:", err)

    return sorted(tickers)

SYMBOLS = fetch_dse_tickers()
print(f"Loaded {len(SYMBOLS)} DSE symbols.")

def search_tickers(prefix):
    q = prefix.strip().upper()
    head = [s for s in SYMBOLS if s.startswith(q)]
    body = [s for s in SYMBOLS if q in s and s not in head]
    return (head + body)[:24]

def main_kb():
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton("📋 A–Z শেয়ার তালিকা", callback_data="menu_az"),
        types.InlineKeyboardButton("🔥 জনপ্রিয় শেয়ার", callback_data="menu_popular")
    )
    return kb

def az_kb():
    kb = types.InlineKeyboardMarkup(row_width=6)
    keys = ["0-9"] + [chr(c) for c in range(65, 91)]
    kb.add(*[types.InlineKeyboardButton(k, callback_data=f"az_{k}") for k in keys])
    kb.add(types.InlineKeyboardButton("🔥 জনপ্রিয় শেয়ার", callback_data="menu_popular"))
    return kb

def tf_kb(sym):
    kb = types.InlineKeyboardMarkup(row_width=4)
    kb.add(
        types.InlineKeyboardButton("15D", callback_data=f"tf_{sym}_15D"),
        types.InlineKeyboardButton("30D", callback_data=f"tf_{sym}_30D"),
        types.InlineKeyboardButton("6M", callback_data=f"tf_{sym}_6M"),
        types.InlineKeyboardButton("1Y", callback_data=f"tf_{sym}_1Y")
    )
    kb.add(
        types.InlineKeyboardButton("📋 A–Z তালিকা", callback_data="menu_az"),
        types.InlineKeyboardButton("🔥 জনপ্রিয় শেয়ার", callback_data="menu_popular")
    )
    return kb

@bot.inline_handler(lambda q: True)
def on_inline(iq):
    try:
        tokens = iq.query.strip().upper().split()
        term = tokens[0] if tokens else ""
        suffix = f" {' '.join(tokens[1:])}" if len(tokens) > 1 else ""
        picks = SYMBOLS[:15] if not term else search_tickers(term)[:20]

        items = [
            types.InlineQueryResultArticle(
                id=str(i),
                title=f"📈 {s}{suffix}",
                description=f"{s}{suffix} রিপোর্ট দেখুন",
                input_message_content=types.InputTextMessageContent(message_text=f"{s}{suffix}")
            )
            for i, s in enumerate(picks)
        ]
        bot.answer_inline_query(iq.id, items, cache_time=10)
    except Exception as err:
        print("Inline err:", err)

def parse_query(raw: str):
    txt = raw.strip().upper()
    now = datetime.now()

    m_range = re.match(r'^([A-Z0-9.\-&()]+)\s+(\d{4}-\d{2}-\d{2})\s*(?:TO|-)?\s*(\d{4}-\d{2}-\d{2})$', txt)
    if m_range:
        return m_range.group(1), m_range.group(2), m_range.group(3), f"{m_range.group(2)} ➔ {m_range.group(3)}"

    m_span = re.match(r'^([A-Z0-9.\-&()]+)\s+(\d+)\s*([DMY]?)$', txt)
    if m_span:
        sym, val, unit = m_span.group(1), int(m_span.group(2)), (m_span.group(3) or 'D')
        days = val if unit == 'D' else (val * 30 if unit == 'M' else val * 365)
        u_bn = "দিন" if unit == 'D' else ("মাস" if unit == 'M' else "বছর")
        return sym, (now - timedelta(days=days)).strftime("%Y-%m-%d"), now.strftime("%Y-%m-%d"), f"গত {val} {u_bn}"

    return txt.split()[0], (now - timedelta(days=365)).strftime("%Y-%m-%d"), now.strftime("%Y-%m-%d"), "গত ১ বছর (ডিফল্ট)"

def load_history(sym: str, start_dt: str, end_dt: str):
    buf_start = (datetime.strptime(start_dt, "%Y-%m-%d") - timedelta(days=75)).strftime("%Y-%m-%d")
    try:
        import bdshare
        fn = getattr(bdshare, 'get_historical_data', getattr(bdshare, 'get_hist_data', None))
        df = fn(buf_start, end_dt, sym)
        if df is not None and not df.empty:
            df = df.reset_index()
            df.columns = [str(c).strip().upper() for c in df.columns]
            col_map = {}
            for c in df.columns:
                if c == 'DATE' and 'Date' not in col_map.values():
                    col_map[c] = 'Date'
                elif c in ['OPENP', 'OPEN'] and 'Open' not in col_map.values():
                    col_map[c] = 'Open'
                elif c == 'HIGH' and 'High' not in col_map.values():
                    col_map[c] = 'High'
                elif c == 'LOW' and 'Low' not in col_map.values():
                    col_map[c] = 'Low'
                elif c in ['CLOSEP', 'CLOSE', 'LTP'] and 'Close' not in col_map.values():
                    col_map[c] = 'Close'
                elif c == 'VOLUME' and 'Volume' not in col_map.values():
                    col_map[c] = 'Volume'
            df = df.rename(columns=col_map)
            df = df.loc[:, ~df.columns.duplicated()].copy()
            if 'Date' in df.columns and 'Close' in df.columns:
                df['Date'] = pd.to_datetime(df['Date'])
                return df.sort_values('Date').reset_index(drop=True)
    except Exception as err:
        print(f"History err ({sym}):", err)
    return None

def run_analysis(sym: str, start_dt: str, end_dt: str, title: str):
    df = load_history(sym, start_dt, end_dt)
    if df is None or len(df) < 5:
        return None

    for c in ['Open', 'High', 'Low', 'Close', 'Volume']:
        if c in df.columns:
            ser = df[c].iloc[:, 0] if isinstance(df[c], pd.DataFrame) else df[c]
            df[c] = pd.to_numeric(ser.astype(str).str.replace(',', '', regex=False), errors='coerce')

    df = df.dropna(subset=['Close']).reset_index(drop=True)
    if len(df) < 5:
        return None

    cl = df['Close']
    hi = df['High'] if 'High' in df.columns else cl
    lo = df['Low'] if 'Low' in df.columns else cl
    vol = df['Volume'] if 'Volume' in df.columns else pd.Series([1] * len(df))

    df['E20'] = EMAIndicator(cl, min(20, len(df) - 1)).ema_indicator()
    df['E50'] = EMAIndicator(cl, min(50, len(df) - 1)).ema_indicator()
    mc = MACD(cl)
    df['MC'], df['MC_S'], df['MC_H'] = mc.macd(), mc.macd_signal(), mc.macd_diff()
    df['RSI'] = RSIIndicator(cl, min(14, len(df) - 1)).rsi()
    bb = BollingerBands(cl, min(20, len(df) - 1), 2)
    df['BB_M'], df['BB_L'] = bb.bollinger_mavg(), bb.bollinger_lband()
    df['ATR'] = AverageTrueRange(hi, lo, cl, min(14, len(df) - 1)).average_true_range()
    df['VR'] = vol / vol.rolling(min(20, len(df))).mean()

    sub = df[(df['Date'] >= pd.to_datetime(start_dt)) & (df['Date'] <= pd.to_datetime(end_dt))]
    if sub.empty:
        sub = df.tail(10)

    cur = sub.iloc[-1]
    prv = sub.iloc[-2] if len(sub) >= 2 else cur
    s_cl, e_cl = sub.iloc[0]['Close'], cur['Close']
    ret_pct = ((e_cl - s_cl) / s_cl) * 100 if s_cl else 0

    pts = 0
    if not pd.isna(cur['E20']) and not pd.isna(cur['E50']):
        pts += 25 if cur['Close'] > cur['E20'] > cur['E50'] else (-25 if cur['Close'] < cur['E20'] < cur['E50'] else 0)
    if not pd.isna(cur['MC']) and not pd.isna(cur['MC_S']):
        if cur['MC'] > cur['MC_S'] and cur['MC_H'] >= prv['MC_H']:
            pts += 20
        elif cur['MC'] < cur['MC_S'] and cur['MC_H'] <= prv['MC_H']:
            pts -= 20

    rsi_v = cur['RSI'] if not pd.isna(cur['RSI']) else 50.0
    if (45 <= rsi_v <= 65) or rsi_v < 30:
        pts += 15
    elif rsi_v > 70 or (30 <= rsi_v <= 40):
        pts -= 15

    if not pd.isna(cur['BB_M']):
        pts += 15 if cur['Close'] > cur['BB_M'] else (-15 if cur['Close'] < cur['BB_L'] else 0)

    vr_v = cur['VR'] if not pd.isna(cur['VR']) else 1.0
    if vr_v > 1.5:
        pts += 20 if cur['Close'] > prv['Close'] else (-20 if cur['Close'] < prv['Close'] else 0)

    sig = "🟢 STRONG BUY" if pts >= 60 else ("🟡 BUY" if pts >= 35 else ("🔴 STRONG SELL" if pts <= -60 else ("🟠 SELL" if pts <= -35 else "⚪ NEUTRAL")))
    atr_v = cur['ATR'] if not pd.isna(cur['ATR']) else (cur['Close'] * 0.02)

    return {
        "sym": sym, "title": title, "days": len(sub),
        "d1": sub.iloc[0]['Date'].strftime("%Y-%m-%d"), "d2": cur['Date'].strftime("%Y-%m-%d"),
        "close": cur['Close'], "hi": sub['High'].max(), "lo": sub['Low'].min(),
        "ret": ret_pct, "vol": sub['Volume'].mean() if 'Volume' in sub.columns else 0,
        "pts": pts, "sig": sig, "rsi": rsi_v,
        "mc": cur['MC'] if not pd.isna(cur['MC']) else 0.0,
        "mc_s": cur['MC_S'] if not pd.isna(cur['MC_S']) else 0.0,
        "e20": cur['E20'] if not pd.isna(cur['E20']) else cur['Close'],
        "e50": cur['E50'] if not pd.isna(cur['E50']) else cur['Close'],
        "vr": vr_v, "sl": cur['Close'] - 1.5 * atr_v, "tp": cur['Close'] + 2.5 * atr_v
    }

def format_msg(r):
    m_txt = "Bullish 🔼" if r['mc'] > r['mc_s'] else "Bearish 🔽"
    ic = "📈" if r['ret'] >= 0 else "📉"
    return (
        f"📌 **{r['sym']} — {r['title']}**\n"
        f"🗓 রেঞ্জ: `{r['d1']}` ➔ `{r['d2']}` ({r['days']} কার্যদিবস)\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🚦 **সিগন্যাল:** {r['sig']} (Score: **{r['pts']}**)\n"
        f"💰 **সর্বশেষ ক্লোজিং:** {r['close']:.2f} ৳\n"
        f"{ic} **পিরিয়ড রিটার্ন:** {r['ret']:+.2f}%\n\n"
        f"📏 **পিরিয়ড রেঞ্জ ও ভলিউম:**\n"
        f"• **সর্বোচ্চ (Resistance):** {r['hi']:.2f} ৳\n"
        f"• **সর্বনিম্ন (Support):** {r['lo']:.2f} ৳\n"
        f"• **গড় ভলিউম:** {r['vol']:,.0f}\n\n"
        f"📊 **ইন্ডিকেটর:**\n"
        f"• **RSI (14):** {r['rsi']:.1f} | **Vol Ratio:** {r['vr']:.2f}x\n"
        f"• **MACD:** {m_txt} ({r['mc']:.2f})\n"
        f"• **EMA 20 / 50:** {r['e20']:.1f} / {r['e50']:.1f}\n\n"
        f"🎯 **ATR ট্রেড প্ল্যান:**\n"
        f"• **Target:** {r['tp']:.2f} ৳ | **SL:** {r['sl']:.2f} ৳\n"
        f"━━━━━━━━━━━━━━━━━━"
    )

@bot.message_handler(commands=['start', 'help'])
def cmd_start(msg):
    bot.reply_to(
        msg,
        f"📊 **DSE Custom Timeframe Bot** ({len(SYMBOLS)}টি শেয়ার লোড করা)\n\n"
        "শেয়ারের নাম আংশিক লিখুন (যেমন: `sq`, `ba 30d`) অথবা পূর্ণ নাম লিখুন:\n"
        "🔹 `GP` | `GP 30d` | `GP 6m` | `GP 2y`\n"
        "🔹 `GP 2026-01-01 to 2026-06-30`",
        parse_mode="Markdown",
        reply_markup=main_kb()
    )

@bot.message_handler(commands=['list'])
def cmd_list(msg):
    bot.reply_to(msg, f"📋 **DSE শেয়ার তালিকা ({len(SYMBOLS)}টি)**\nঅক্ষর বেছে নিন:", parse_mode="Markdown", reply_markup=az_kb())

@bot.callback_query_handler(func=lambda c: True)
def on_callback(call):
    try:
        d = call.data
        if d == "menu_az":
            bot.edit_message_text(f"📋 **DSE শেয়ার তালিকা ({len(SYMBOLS)}টি)**\nঅক্ষর বেছে নিন:", call.message.chat.id, call.message.message_id, parse_mode="Markdown", reply_markup=az_kb())
            bot.answer_callback_query(call.id)

        elif d == "menu_popular":
            kb = types.InlineKeyboardMarkup(row_width=3)
            kb.add(*[types.InlineKeyboardButton(s, callback_data=f"stock_{s}") for s in CORE_TICKERS[:24]])
            kb.add(types.InlineKeyboardButton("📋 A–Z সব শেয়ার", callback_data="menu_az"))
            bot.edit_message_text("🔥 **জনপ্রিয় DSE শেয়ারসমূহ:**\nক্লিক করে রিপোর্ট দেখুন:", call.message.chat.id, call.message.message_id, parse_mode="Markdown", reply_markup=kb)
            bot.answer_callback_query(call.id)

        elif d.startswith("az_"):
            ltr = d.split("_")[1]
            sub_list = [s for s in SYMBOLS if s[0].isdigit()] if ltr == "0-9" else [s for s in SYMBOLS if s.startswith(ltr)]
            if not sub_list:
                bot.answer_callback_query(call.id, f"'{ltr}' দিয়ে কোনো শেয়ার নেই!", show_alert=True)
                return
            kb = types.InlineKeyboardMarkup(row_width=3)
            kb.add(*[types.InlineKeyboardButton(s, callback_data=f"stock_{s}") for s in sub_list[:90]])
            kb.add(types.InlineKeyboardButton("⬅️ A–Z মেনু", callback_data="menu_az"))
            bot.edit_message_text(f"🔤 **'{ltr}' দিয়ে শুরু শেয়ার ({len(sub_list)}টি):**", call.message.chat.id, call.message.message_id, parse_mode="Markdown", reply_markup=kb)
            bot.answer_callback_query(call.id)

        elif d.startswith("stock_"):
            parts = d.split("_", 1)[1].split("|")
            sym = parts[0]
            tf_part = f" {parts[1]}" if len(parts) > 1 and parts[1] else ""
            bot.answer_callback_query(call.id, f"{sym} লোড হচ্ছে...")
            bot.send_chat_action(call.message.chat.id, 'typing')
            s, d1, d2, lbl = parse_query(f"{sym}{tf_part}")
            res = run_analysis(s, d1, d2, lbl)
            if res is None:
                bot.send_message(call.message.chat.id, f"❌ `{sym}`-এর ডাটা পাওয়া যায়নি।", parse_mode="Markdown")
                return
            bot.send_message(call.message.chat.id, format_msg(res), parse_mode="Markdown", reply_markup=tf_kb(sym))

        elif d.startswith("tf_"):
            _, sym, tf = d.split("_", 2)
            bot.answer_callback_query(call.id, f"{sym} ({tf}) আপডেট হচ্ছে...")
            s, d1, d2, lbl = parse_query(f"{sym} {tf}")
            res = run_analysis(s, d1, d2, lbl)
            if res:
                bot.edit_message_text(format_msg(res), call.message.chat.id, call.message.message_id, parse_mode="Markdown", reply_markup=tf_kb(sym))
    except Exception as err:
        print("Callback err:", err)

@bot.message_handler(func=lambda m: True)
def on_text(msg):
    bot.send_chat_action(msg.chat.id, 'typing')
    try:
        tokens = msg.text.strip().upper().split()
        typed = tokens[0] if tokens else ""
        extra = " ".join(tokens[1:]) if len(tokens) > 1 else ""

        sym, d1, d2, lbl = parse_query(msg.text)
        res = run_analysis(sym, d1, d2, lbl)

        if res is None:
            matches = search_tickers(typed)
            if matches:
                kb = types.InlineKeyboardMarkup(row_width=3)
                kb.add(*[
                    types.InlineKeyboardButton(f"{m} {extra}".strip(), callback_data=f"stock_{m}|{extra}")
                    for m in matches
                ])
                kb.add(types.InlineKeyboardButton("📋 A–Z সব শেয়ার", callback_data="menu_az"))
                bot.reply_to(
                    msg,
                    f"🔍 **`{typed}`** দিয়ে মিল থাকা শেয়ারসমূহ ({len(matches)}টি):\nরিপোর্ট দেখতে বাটনে ক্লিক করুন:",
                    parse_mode="Markdown",
                    reply_markup=kb
                )
            else:
                bot.reply_to(msg, f"❌ `{sym}`-এর জন্য কোনো শেয়ার পাওয়া যায়নি।", parse_mode="Markdown", reply_markup=main_kb())
            return

        bot.reply_to(msg, format_msg(res), parse_mode="Markdown", reply_markup=tf_kb(sym))
    except Exception as err:
        print("Text err:", err)
        bot.reply_to(msg, "⚠️ ভুল ফরম্যাট। উদাহরণ: `GP 30d` অথবা `sq` লিখুন।", parse_mode="Markdown")

print("🤖 Bot started...")
bot.remove_webhook()
bot.infinity_polling(skip_pending=True, allowed_updates=['message', 'callback_query', 'inline_query'])
