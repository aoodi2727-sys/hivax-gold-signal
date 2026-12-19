import os
import time
import requests
import pandas as pd
import yfinance as yf

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
POLL_SECONDS = int(os.getenv("POLL_SECONDS", "60"))
SYMBOL = "XAUUSD=X"
STATE_FILE = "bot_state.json"

def tg(method, payload):
    if not TOKEN:
        print("TELEGRAM_BOT_TOKEN is not set")
        return None
    url = f"https://api.telegram.org/bot{TOKEN}/{method}"
    try:
        r = requests.post(url, json=payload, timeout=20)
        r.raise_for_status()
        return r.json()
    except Exception as exc:
        print("Telegram error:", exc)
        return None

def load_state():
    import json
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"offset": 0, "chat_ids": [], "last_signal": None}

def save_state(state):
    import json
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False)

def fetch_candles():
    df = yf.download(SYMBOL, period="5d", interval="15m", auto_adjust=False, progress=False)
    if df is None or df.empty:
        raise RuntimeError("No market data returned")
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.dropna(subset=["High", "Low", "Close"])
    return df

def analyze(df):
    # Confirmed pivots: two candles on each side. The latest two candles are excluded
    # to avoid treating an unfinished candle as a confirmed swing.
    d = df.iloc[:-1].copy()
    highs, lows = [], []
    for i in range(2, len(d) - 2):
        h = float(d["High"].iloc[i])
        l = float(d["Low"].iloc[i])
        if h >= float(d["High"].iloc[i-2:i+3].max()):
            highs.append((d.index[i], h))
        if l <= float(d["Low"].iloc[i-2:i+3].min()):
            lows.append((d.index[i], l))
    if not highs or not lows:
        raise RuntimeError("Not enough confirmed swing data")
    last_high = highs[-1][1]
    last_low = lows[-1][1]
    close = float(d["Close"].iloc[-1])
    previous = float(d["Close"].iloc[-2])
    atr = (d["High"] - d["Low"]).rolling(14).mean().iloc[-1]
    atr = float(atr) if pd.notna(atr) else (last_high - last_low) / 2
    buffer = max(atr * 0.15, 0.01)

    signal = None
    entry = sl = tp1 = tp2 = None
    # Signal only after a fully closed 15m candle closes beyond a confirmed swing.
    if previous <= last_high and close > last_high:
        signal = "BUY"
        entry = close
        sl = min(last_low, entry - max(atr, buffer))
    elif previous >= last_low and close < last_low:
        signal = "SELL"
        entry = close
        sl = max(last_high, entry + max(atr, buffer))

    if signal:
        risk = abs(entry - sl)
        tp1 = entry + risk * 1.5 if signal == "BUY" else entry - risk * 1.5
        tp2 = entry + risk * 2.0 if signal == "BUY" else entry - risk * 2.0

    return {
        "price": close, "high": last_high, "low": last_low,
        "signal": signal, "entry": entry, "sl": sl, "tp1": tp1, "tp2": tp2,
        "atr": atr, "candle_time": str(d.index[-1])
    }

def fmt(x):
    return "—" if x is None else f"{x:.2f}"

def report(a):
    msg = (
        "XAUUSD | تایم‌فریم ۱۵ دقیقه\n"
        f"قیمت آخرین کندل بسته‌شده: {fmt(a['price'])}\n"
        f"آخرین سقف معتبر: {fmt(a['high'])}\n"
        f"آخرین کف معتبر: {fmt(a['low'])}\n"
        f"ATR تقریبی: {fmt(a['atr'])}\n"
        f"وضعیت: {a['signal'] or 'فعلاً بدون سیگنال'}"
    )
    if a["signal"]:
        msg += (
            f"\nورود: {fmt(a['entry'])}"
            f"\nحد ضرر: {fmt(a['sl'])}"
            f"\nهدف ۱: {fmt(a['tp1'])}"
            f"\nهدف ۲: {fmt(a['tp2'])}"
        )
    msg += "\n\nداده Yahoo Finance ممکن است با قیمت Hivax اختلاف داشته باشد. سیگنال تضمین سود نیست."
    return msg

def handle_updates(state):
    if not TOKEN:
        return
    result = tg("getUpdates", {"offset": state["offset"] + 1, "timeout": 1})
    if not result or not result.get("ok"):
        return
    for update in result.get("result", []):
        state["offset"] = update["update_id"]
        message = update.get("message", {})
        chat = message.get("chat", {})
        chat_id = chat.get("id")
        text = message.get("text", "").strip()
        if not chat_id:
            continue
        if chat_id not in state["chat_ids"]:
            state["chat_ids"].append(chat_id)
        if text in ("/start", "/status", "/price"):
            try:
                a = analyze(fetch_candles())
                tg("sendMessage", {"chat_id": chat_id, "text": report(a)})
            except Exception as exc:
                tg("sendMessage", {"chat_id": chat_id, "text": f"خطا در دریافت داده: {exc}"})
    save_state(state)

def main():
    if not TOKEN:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN environment variable first.")
    state = load_state()
    print("Hivax Gold Signal Bot started.")
    while True:
        handle_updates(state)
        try:
            a = analyze(fetch_candles())
            print(report(a))
            if a["signal"]:
                key = f"{a['signal']}|{a['candle_time']}"
                if key != state.get("last_signal"):
                    for chat_id in state["chat_ids"]:
                        tg("sendMessage", {"chat_id": chat_id, "text": report(a)})
                    state["last_signal"] = key
                    save_state(state)
        except Exception as exc:
            print("Market/analyzer error:", exc)
        time.sleep(POLL_SECONDS)

if __name__ == "__main__":
    main()
