import os
import re
import json
import time
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import pandas as pd
import requests
import telebot
from telebot import types
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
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

# Render Environment Variables থেকে গোপন তথ্যগুলো নেওয়া হচ্ছে
BOT_TOKEN = os.environ.get("BOT_TOKEN")
ADSGRAM_TOKEN = os.environ.get("ADSGRAM_TOKEN")
ADSGRAM_BLOCK_ID = os.environ.get("ADSGRAM_BLOCK_ID", "12345")

bot = telebot.TeleBot(BOT_TOKEN)

ADMIN_ID = 7857815924
AD_FILE = "sponsor_ad.json"

DISCLAIMER_TEXT = (
    "\n⚠️ _ডিসক্লেইমার: এটি শুধুমাত্র টেকনিক্যাল ইন্ডিকেটর ভিত্তিক শিক্ষামূলক অ্যানালাইসিস, "
    "কোনো বিনিয়োগ পরামর্শ (Buy/Sell Signal) নয়। নিজ ঝুঁকিতে বিনিয়োগ সিদ্ধান্ত নিন।_"
)

CORE_TICKERS = [
    "GP", "SQURPHARMA", "ROBI", "BRACBANK", "WALTONHIL", "BATBC", "UPGDCL",
    "MARICO", "BERGERPBL", "BXPHARMA", "LHBL", "BEXIMCO", "RENATA", "CITYBANK",
    "EBL", "OLYMPIC", "ISLAMIBANK", "DUTCHBANGL", "ACMELAB", "BEACONPHAR",
    "BSC", "BSCPLC", "POWERGRID", "PUBALIBANK", "PRIMEBANK", "IBNSINA",
    "ORIONINFU", "GENEXIL", "ADNTEL", "AAMRANET", "SEAPEARL", "UNIQUEHRL",
    "HEIDELBCEM", "LAFARGE", "CONFIDCEM", "CROWNCEMNT", "BSRMLTD", "BSRMSTEEL",
    "GPHISPAT", "JAMUNAOIL", "MPETROLEUM", "PADMAOIL", "TITASGAS", "SUMITPOWER",
    "DOREENPWR", "INTRACO", "MJLB", "MJLBD", "IDLC", "LANKABAFIN", "DBH"
]

SCAN_CACHE = {"timestamp": 0, "results": []}

# ==================== ম্যানুয়াল স্পন্সর বিজ্ঞাপন ফাংশন ====================
def load_ad():
    if os.path.exists(AD_FILE):
        try:
            with open(AD_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print("Ad load error:", e)
    env_txt = os.environ.get("AD_TEXT", "").strip()
    if env_txt:
        return {
            "active": True,
            "text": env_txt,
            "btn_text": os.environ.get("AD_BTN_TEXT", "").strip(),
            "btn_url": os.environ.get("AD_BTN_URL", "").strip(),
            "views": 0
        }
    return {"active": False, "text": "", "btn_text": "", "btn_url": "", "views": 0}

def save_ad(ad_data):
    try:
        with open(AD_FILE, "w", encoding="utf-8") as f:
            json.dump(ad_data, f, ensure_ascii=False, indent=4)
    except Exception as e:
        print("Ad save error:", e)

def attach_sponsor_ad(report_text, existing_markup=None):
    ad = load_ad()
    if not ad.get("active"):
        return report_text, existing_markup

    ad["views"] = ad.get("views", 0) + 1
    save_ad(ad)

    ad_block = f"\n\n━━━━━━━━━━━━━━━━━━\n📢 **Sponsored:**\n{ad['text']}"
    final_text = report_text + ad_block

    markup = existing_markup
    if ad.get("btn_text") and ad.get("btn_url"):
        if markup is None:
            markup = types.InlineKeyboardMarkup()
        btn = types.InlineKeyboardButton(text=ad["btn_text"], url=ad["btn_url"])
        markup.add(btn)

    return final_text, markup

# ==================== AdsGram অটোমেটিক বিজ্ঞাপন ফাংশন ====================
def show_adsgram_ad(chat_id, user_id, lang="en"):
    # যদি ADSGRAM_TOKEN সেট করা না থাকে, তবে ফাংশনটি স্কিপ করবে (ক্র্যাশ করবে না)
    if not ADSGRAM_TOKEN:
        return

    url = "https://adsgram.ai"
    params = {
        "tgid": user_id,
        "blockid": ADSGRAM_BLOCK_ID,
        "language": lang,
        "token": ADSGRAM_TOKEN
    }
    
    try:
        response = requests.get(url, params=params, timeout=5)
        if response.status_code == 200:
            ad_data = response.json()
            ad_text = ad_data.get("text_html", "")
            button_name = ad_data.get("button_name", "বিস্তারিত দেখুন")
            click_url = ad_data.get("click_url", "")
            image_url = ad_data.get("image_url")

            markup = InlineKeyboardMarkup()
            if click_url:
                markup.add(InlineKeyboardButton(text=button_name, url=click_url))

            if image_url:
                bot.send_photo(chat_id, photo=image_url, caption=ad_text, parse_mode="HTML", reply_markup=markup)
            elif ad_text:
                bot.send_message(chat_id, text=ad_text, parse_mode="HTML", reply_markup=markup)
    except Exception as e:
        print(f"AdsGram Error: {e}")

# ==================== DSE সিম্বল ও ডাটা লোডার ====================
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
            "https://dse.com.bd"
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
        types.InlineKeyboardButton("🔍 মার্কেট স্ক্যানার", callback_data="menu_scanner"),
        types.InlineKeyboardButton("🔥 জনপ্রিয় শেয়ার", callback_data="menu_popular")
    )
    kb.add(
        types.InlineKeyboardButton("📋 A–Z শেয়ার তালিকা", callback_data="menu_az")
    )
    return kb

def scanner_kb():
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(
        types.InlineKeyboardButton("📉 Oversold RSI Scanner (RSI < 35)", callback_data="scan_rsi"),
        types.InlineKeyboardButton("🚀 Volume Breakout Scanner (Vol > 1.8x)", callback_data="scan_vol"),
        types.InlineKeyboardButton("🟢 Bullish Momentum Scanner (Score ≥ 35)", callback_data="scan_bull")
    )
    kb.add(
        types.InlineKeyboardButton("⬅️ মূল মেনু", callback_data="menu_home")
    )
    return kb

def az_kb():
    kb = types.InlineKeyboardMarkup(row_width=6)
    keys = ["0-9"] + [chr(c) for c in range(65, 91)]
    kb.add(*[types.InlineKeyboardButton(k, callback_data=f"az_{k}") for k in keys])
    kb.add(
        types.InlineKeyboardButton("🔍 স্ক্যানার", callback_data="menu_scanner"),
        types.InlineKeyboardButton("🔥 জনপ্রিয় শেয়ার", callback_data="menu_popular")
    )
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
        types.InlineKeyboardButton("🔍 স্ক্যানার", callback_data="menu_scanner"),
        types.InlineKeyboardButton("📋 A–Z তালিকা", callback_data="menu_az")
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
                title=f"📊 {s}{suffix}",
                description=f"{s}{suffix} টেকনিক্যাল স্ক্যান দেখুন",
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
    day_chg = ((cur['Close'] - prv['Close']) / prv['Close']) * 100 if prv['Close'] else 0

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

    trend_status = (
        "🟢 Strong Bullish Momentum" if pts >= 60 else
        ("🟡 Bullish Trend" if pts >= 35 else
        ("🔴 Strong Bearish Momentum" if pts <= -60 else
        ("🟠 Bearish Trend" if pts <= -35 else "⚪ Neutral / Sideways")))
    )
    atr_v = cur['ATR'] if not pd.isna(cur['ATR']) else (cur['Close'] * 0.02)

    return {
        "sym": sym, "title": title, "days": len(sub),
        "d1": sub.iloc[0]['Date'].strftime("%Y-%m-%d"), "d2": cur['Date'].strftime("%Y-%m-%d"),
        "close": cur['Close'], "day_chg": day_chg,
        "hi": sub['High'].max(), "lo": sub['Low'].min(),
        "ret": ret_pct, "vol": sub['Volume'].mean() if 'Volume' in sub.columns else 0,
        "pts": pts, "trend": trend_status, "rsi": rsi_v,
        "mc": cur['MC'] if not pd.isna(cur['MC']) else 0.0,
        "mc_s": cur['MC_S'] if not pd.isna(cur['MC_S']) else 0.0,
        "e20": cur['E20'] if not pd.isna(cur['E20']) else cur['Close'],
        "e50": cur['E50'] if not pd.isna(cur['E50']) else cur['Close'],
        "vr": vr_v,
        "support_atr": cur['Close'] - 1.5 * atr_v,
        "resistance_atr": cur['Close'] + 2.5 * atr_v
    }

def get_market_scan_batch():
    now_ts = time.time()
    if SCAN_CACHE["results"] and (now_ts - SCAN_CACHE["timestamp"] < 900):
        return SCAN_CACHE["results"]

    end_dt = datetime.now().strftime("%Y-%m-%d")
    start_dt = (datetime.now() - timedelta(days=90)).strftime("%Y-%m-%d")
    batch = []
    scan_pool = list(dict.fromkeys(CORE_TICKERS))[:45]

    for sym in scan_pool:
        res = run_analysis(sym, start_dt, end_dt, "90D Scan")
        if res:
            batch.append(res)

    if batch:
        SCAN_CACHE["timestamp"] = now_ts
        SCAN_CACHE["results"] = batch
    return batch

def format_msg(r):
    m_txt = "Bullish 🔼" if r['mc'] > r['mc_s'] else "Bearish 🔽"
    ic = "📈" if r['ret'] >= 0 else "📉"
    return (
        f"📌 **{r['sym']} — {r['title']}**\n"
        f"🗓 রেঞ্জ: `{r['d1']}` ➔ `{r['d2']}` ({r['days']} কার্যদিবস)\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🧭 **টেকনিক্যাল স্ট্যাটাস:** {r['trend']} (Score: **{r['pts']}**)\n"
        f"💰 **সর্বশেষ ক্লোজিং:** {r['close']:.2f} ৳ ({r['day_chg']:+.2f}%)\n"
        f"{ic} **পিরিয়ড রিটার্ন:** {r['ret']:+.2f}%\n\n"
        f"📏 **পিরিয়ড রেঞ্জ ও ভলিউম:**\n"
        f"• **পিরিয়ড সর্বোচ্চ:** {r['hi']:.2f} ৳\n"
        f"• **পিরিয়ড সর্বনিম্ন:** {r['lo']:.2f} ৳\n"
        f"• **গড় ভলিউম:** {r['vol']:,.0f}\n\n"
        f"📊 **টেকনিক্যাল ইন্ডিকেটর:**\n"
        f"• **RSI (14):** {r['rsi']:.1f} | **Vol Ratio:** {r['vr']:.2f}x\n"
        f"• **MACD:** {m_txt} ({r['mc']:.2f})\n"
        f"• **EMA 20 / 50:** {r['e20']:.1f} / {r['e50']:.1f}\n\n"
        f"📐 **ATR ভোলাটিলিটি লেভেল:**\n"
        f"• **Upper Band (+2.5x ATR):** {r['resistance_atr']:.2f} ৳\n"
        f"• **Lower Band (-1.5x ATR):** {r['support_atr']:.2f} ৳\n"
        f"━━━━━━━━━━━━━━━━━━"
        f"{DISCLAIMER_TEXT}"
    )

# ==================== অ্যাডমিন স্পন্সর অ্যাড কমান্ডসমূহ ====================
@bot.message_handler(commands=['set_ad'])
def set_sponsor_ad(message):
    if message.from_user.id != ADMIN_ID:
        return

    try:
        raw_data = message.text.replace("/set_ad", "", 1).strip()
        if not raw_data:
            raise ValueError("Empty ad text")
        parts = [p.strip() for p in raw_data.split("|")]
        
        ad_text = parts[0]
        btn_text = parts[1] if len(parts) > 1 else ""
        btn_url = parts[2] if len(parts) > 2 else ""

        ad_data = {
            "active": True,
            "text": ad_text,
            "btn_text": btn_text,
            "btn_url": btn_url,
            "views": 0
        }
        save_ad(ad_data)
        bot.reply_to(message, "✅ নতুন স্পন্সরড বিজ্ঞাপন সফলভাবে চালু হয়েছে!")
    except Exception:
        bot.reply_to(
            message,
            "❌ ফরম্যাট সঠিক নয়।\nসঠিক নিয়ম:\n`/set_ad বিজ্ঞাপনের লেখা | বাটনের নাম | https://link.com`",
            parse_mode="Markdown"
        )

@bot.message_handler(commands=['stop_ad'])
def stop_sponsor_ad(message):
    if message.from_user.id != ADMIN_ID:
        return
    ad = load_ad()
    ad["active"] = False
    save_ad(ad)
    bot.reply_to(message, "🛑 স্পন্সরড বিজ্ঞাপন বন্ধ করা হয়েছে।")

@bot.message_handler(commands=['ad_stats'])
def sponsor_ad_stats(message):
    if message.from_user.id != ADMIN_ID:
        return
    ad = load_ad()
    status = "চলমান (Active)" if ad.get("active") else "বন্ধ (Inactive)"
    bot.reply_to(
        message,
        f"📊 **বিজ্ঞাপনের বর্তমান অবস্থা:**\n• স্ট্যাটাস: {status}\n• মোট ভিউ (Impressions): {ad.get('views', 0)} বার",
        parse_mode="Markdown"
    )

# AdsGram টেস্ট করার কমান্ড
@bot.message_handler(commands=['testad'])
def send_report_with_ad(message):
    bot.send_message(message.chat.id, "📊 **GP (Grameenphone)**\nবর্তমান দর: ৩২০.৫০ টাকা\nসিগন্যাল: Bullish", parse_mode="Markdown")
    user_lang = message.from_user.language_code or "en"
    show_adsgram_ad(message.chat.id, message.from_user.id, user_lang)

# ==================== ইউজার কমান্ডসমূহ ====================
@bot.message_handler(commands=['start', 'help'])
def cmd_start(msg):
    bot.reply_to(
        msg,
        f"📊 **DSE Technical Analysis & Market Scanner Tool** ({len(SYMBOLS)}টি শেয়ার লোড করা)\n\n"
        "নিচের **🔍 মার্কেট স্ক্যানার** বাটন চেপে অটোমেটিক স্ক্যান করুন অথবা শেয়ারের নাম লিখুন:\n"
        "🔹 `GP` | `GP 30d` | `GP 6m` | `sq` | `/scan`\n"
        f"{DISCLAIMER_TEXT}",
        parse_mode="Markdown",
        reply_markup=main_kb()
    )

@bot.message_handler(commands=['scan'])
def cmd_scan(msg):
    bot.reply_to(
        msg,
        f"🔍 **DSE Market Scanner** — একটি স্ক্যানার মোড বেছে নিন:\n{DISCLAIMER_TEXT}",
        parse_mode="Markdown",
        reply_markup=scanner_kb()
    )

@bot.message_handler(commands=['list'])
def cmd_list(msg):
    bot.reply_to(
        msg,
        f"📋 **DSE শেয়ার তালিকা ({len(SYMBOLS)}টি)**\nঅক্ষর বেছে নিন:\n{DISCLAIMER_TEXT}",
        parse_mode="Markdown",
        reply_markup=az_kb()
    )

@bot.callback_query_handler(func=lambda c: True)
def on_callback(call):
    try:
        d = call.data
        user_lang = call.from_user.language_code or "en"

        if d == "menu_home":
            bot.edit_message_text(
                f"📊 **DSE Technical Analysis & Market Scanner Tool**\nযেকোনো অপশন বেছে নিন:\n{DISCLAIMER_TEXT}",
                call.message.chat.id, call.message.message_id, parse_mode="Markdown", reply_markup=main_kb()
            )
            bot.answer_callback_query(call.id)

        elif d == "menu_scanner":
            bot.edit_message_text(
                f"🔍 **DSE Market Scanner** — নিচের যেকোনো স্ক্যানার চালান:\n{DISCLAIMER_TEXT}",
                call.message.chat.id, call.message.message_id, parse_mode="Markdown", reply_markup=scanner_kb()
            )
            bot.answer_callback_query(call.id)

        elif d == "menu_popular":
            kb = types.InlineKeyboardMarkup(row_width=3)
            kb.add(*[types.InlineKeyboardButton(s, callback_data=f"stock_{s}") for s in CORE_TICKERS[:18]])
            kb.add(types.InlineKeyboardButton("⬅️ মূল মেনু", callback_data="menu_home"))
            bot.edit_message_text(
                f"🔥 **জনপ্রিয় DSE শেয়ারসমূহ** — যেকোনো একটিতে ক্লিক করুন:\n{DISCLAIMER_TEXT}",
                call.message.chat.id, call.message.message_id, parse_mode="Markdown", reply_markup=kb
            )
            bot.answer_callback_query(call.id)

        elif d == "menu_az":
            bot.edit_message_text(
                f"📋 **DSE শেয়ার তালিকা ({len(SYMBOLS)}টি)**\nঅক্ষর বেছে নিন:\n{DISCLAIMER_TEXT}",
                call.message.chat.id, call.message.message_id, parse_mode="Markdown", reply_markup=az_kb()
            )
            bot.answer_callback_query(call.id)

        elif d.startswith("az_"):
            ch = d.split("_")[1]
            picks = [s for s in SYMBOLS if s[0].isdigit()] if ch == "0-9" else [s for s in SYMBOLS if s.startswith(ch)]
            kb = types.InlineKeyboardMarkup(row_width=3)
            if picks:
                kb.add(*[types.InlineKeyboardButton(s, callback_data=f"stock_{s}") for s in picks[:30]])
            kb.add(types.InlineKeyboardButton("⬅️ A–Z তালিকা", callback_data="menu_az"))
            bot.edit_message_text(
                f"🔤 **{ch}** দিয়ে শুরু হওয়া শেয়ার ({len(picks)}টি):\n{DISCLAIMER_TEXT}",
                call.message.chat.id, call.message.message_id, parse_mode="Markdown", reply_markup=kb
            )
            bot.answer_callback_query(call.id)

        elif d.startswith("scan_"):
            mode = d.split("_")[1]
            bot.answer_callback_query(call.id, "মার্কেট স্ক্যান চলছে, একটু অপেক্ষা করুন...")
            bot.edit_message_text(
                "⏳ **মার্কেট ডাটা স্ক্যান করা হচ্ছে...**\n_(প্রথমবার ১৫–২০ সেকেন্ড সময় লাগতে পারে)_",
                call.message.chat.id, call.message.message_id, parse_mode="Markdown"
            )
            batch = get_market_scan_batch()
            if not batch:
                bot.edit_message_text(
                    f"❌ এই মুহূর্তে মার্কেট স্ক্যান ডাটা লোড করা যায়নি।\n{DISCLAIMER_TEXT}",
                    call.message.chat.id, call.message.message_id, parse_mode="Markdown", reply_markup=scanner_kb()
                )
                return

            if mode == "rsi":
                filtered = sorted([x for x in batch if x['rsi'] < 35], key=lambda x: x['rsi'])
                header = "📉 **Oversold RSI Scanner (RSI < 35)**"
                lines = [f"• `{x['sym']}` — **{x['close']:.1f}৳** | RSI: **{x['rsi']:.1f}**" for x in filtered[:15]]
            elif mode == "vol":
                filtered = sorted([x for x in batch if x['vr'] >= 1.8], key=lambda x: x['vr'], reverse=True)
                header = "🚀 **Volume Breakout Scanner (Vol ≥ 1.8x)**"
                lines = [f"• `{x['sym']}` — **{x['close']:.1f}৳** ({x['day_chg']:+.1f}%) | Vol: **{x['vr']:.2f}x**" for x in filtered[:15]]
            else:
                filtered = sorted([x for x in batch if x['pts'] >= 35], key=lambda x: x['pts'], reverse=True)
                header = "🟢 **Bullish Momentum Scanner (Score ≥ 35)**"
                lines = [f"• `{x['sym']}` — **{x['close']:.1f}৳** | Score: **{x['pts']}** | RSI: {x['rsi']:.0f}" for x in filtered[:15]]

            body = "\n".join(lines) if lines else "_বর্তমানে এই শর্তে কোনো শেয়ার পাওয়া যায়নি।_"
            kb = types.InlineKeyboardMarkup(row_width=3)
            if filtered:
                kb.add(*[types.InlineKeyboardButton(x['sym'], callback_data=f"stock_{x['sym']}") for x in filtered[:12]])
            kb.add(types.InlineKeyboardButton("⬅️ স্ক্যানার মেনু", callback_data="menu_scanner"))

            raw_scan = f"{header}\n━━━━━━━━━━━━━━━━━━\n{body}\n━━━━━━━━━━━━━━━━━━\n_যেকোনো শেয়ারের বিস্তারিত দেখতে নিচের বাটনে চাপুন:_{DISCLAIMER_TEXT}"
            final_scan, final_kb = attach_sponsor_ad(raw_scan, kb)

            bot.edit_message_text(
                final_scan,
                call.message.chat.id, call.message.message_id, parse_mode="Markdown", reply_markup=final_kb
            )
            show_adsgram_ad(call.message.chat.id, call.from_user.id, user_lang)

        elif d.startswith("stock_") or d.startswith("tf_"):
            parts = d.split("_")
            sym = parts[1]
            span = parts[2] if len(parts) > 2 else "1Y"
            bot.answer_callback_query(call.id, f"{sym} ডাটা লোড হচ্ছে...")

            _, start_dt, end_dt, title = parse_query(f"{sym} {span}")
            res = run_analysis(sym, start_dt, end_dt, title)
            if not res:
                bot.send_message(call.message.chat.id, f"❌ **{sym}** এর ডাটা পাওয়া যায়নি।", parse_mode="Markdown")
                return

            final_report, final_kb = attach_sponsor_ad(format_msg(res), tf_kb(sym))
            bot.edit_message_text(
                final_report,
                call.message.chat.id,
                call.message.message_id,
                parse_mode="Markdown",
                reply_markup=final_kb
            )
            show_adsgram_ad(call.message.chat.id, call.from_user.id, user_lang)

    except Exception as err:
        print("Callback err:", err)

@bot.message_handler(func=lambda m: True)
def on_text(msg):
    txt = msg.text.strip()
    if not txt or txt.startswith("/"):
        return

    sym, start_dt, end_dt, title = parse_query(txt)
    if sym not in SYMBOLS:
        matches = search_tickers(sym)
        if len(matches) == 1:
            sym = matches[0]
        elif matches:
            kb = types.InlineKeyboardMarkup(row_width=3)
            kb.add(*[types.InlineKeyboardButton(s, callback_data=f"stock_{s}") for s in matches[:15]])
            bot.reply_to(msg, f"🔎 **{sym}** দিয়ে একাধিক শেয়ার পাওয়া গেছে, একটি বেছে নিন:", parse_mode="Markdown", reply_markup=kb)
            return
        else:
            bot.reply_to(msg, f"❌ **{sym}** নামে কোনো শেয়ার পাওয়া যায়নি। তালিকা দেখতে /list লিখুন।", parse_mode="Markdown")
            return

    wait_msg = bot.reply_to(msg, f"⏳ **{sym}** অ্যানালাইসিস করা হচ্ছে...", parse_mode="Markdown")
    res = run_analysis(sym, start_dt, end_dt, title)
    if not res:
        bot.edit_message_text(f"❌ **{sym}** এর পর্যাপ্ত ঐতিহাসিক ডাটা পাওয়া যায়নি।", msg.chat.id, wait_msg.message_id, parse_mode="Markdown")
        return

    final_report, final_kb = attach_sponsor_ad(format_msg(res), tf_kb(sym))
    bot.edit_message_text(
        final_report,
        msg.chat.id,
        wait_msg.message_id,
        parse_mode="Markdown",
        reply_markup=final_kb
    )
    user_lang = msg.from_user.language_code or "en"
    show_adsgram_ad(msg.chat.id, msg.from_user.id, user_lang)

print("Bot is running...")
bot.infinity_polling(timeout=60, long_polling_timeout=60)
