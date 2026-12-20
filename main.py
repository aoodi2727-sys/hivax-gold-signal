import os
import json
import requests
import pandas as pd
import yfinance as yf

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
SYMBOL = "XAUUSD=X"
STATE_FILE = "bot_state.json"

def tg(method, payload):
    if not TOKEN:
        print("TELEGRAM_BOT_TOKEN is not set")
        return None
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TOKEN}/{method}",
            json=payload,
            timeout=20
        )
        r.raise_for_status()
        return r.json()
    except Exception as exc:
        print("Telegram error:", exc)
        return None

def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"chat_ids": [], "last_candle": None}

def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False)

def fetch_candles():
    df = yf.download(
        SYMBOL, period="5d", interval="15m",
        auto_adjust=False, progress=False
    )
    if df is None or df.empty:
        raise RuntimeError("No market data returned")

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    df = df.dropna(subset=["High", "Low", "Close"])
    if len(df) < 60:
        raise RuntimeError("Not enough candle data")

    return df

def analyze(df):
    # آخرین کندل در حال تشکیل حذف می‌شود
    d = df.iloc[:-1].copy()

    close = d["Close"].astype(float)
    high = d["High"].astype(float)
    low = d["Low"].astype(float)

    ema20 = close.ewm(span=20, adjust=False).mean()
    ema50 = close.ewm(span=50, adjust=False).mean()

    tr = pd.concat([
        high - low,
        (high - close.shift()).abs(),
        (low - close.shift()).abs()
    ], axis=1).max(axis=1)

    atr = float(tr.rolling(14).mean().iloc[-1])

    price = float(close.iloc[-1])
    candle_open = float(d["Open"].iloc[-1])
    candle_time = str(d.index[-1])

    bullish = price > candle_open
    bearish = price < candle_open

    signal = None
    if bullish and ema20.iloc[-1] > ema50.iloc[-1]:
        signal = "BUY"
    elif bearish and ema20.iloc[-1] < ema50.iloc[-1]:
        signal = "SELL"

    entry = sl = tp1 = tp2 = None

    if signal and pd.notna(atr) and atr > 0:
        entry = price
        risk = atr * 1.5
        if signal == "BUY":
            sl = entry - risk
            tp1 = entry + risk * 1.5
            tp2 = entry + risk * 2
        else:
            sl = entry + risk
            tp1 = entry - risk * 1.5
            tp2 = entry - risk * 2

    return {
        "price": price,
        "signal": signal,
        "candle": "صعودی" if bullish else "نزولی" if bearish else "خنثی",
        "entry": entry,
        "sl": sl,
        "tp1": tp1,
        "tp2": tp2,
        "atr": atr,
        "candle_time": candle_time
    }

def fmt(x):
    return "—" if x is None else f"{x:.2f}"

def report(a):
    msg = (
        "طلای جهانی XAUUSD | کندل ۱۵ دقیقه\n"
        f"زمان کندل: {a['candle_time']}\n"
        f"قیمت: {fmt(a['price'])}\n"
        f"جهت کندل: {a['candle']}\n"
        f"وضعیت: {a['signal'] or 'بدون تأیید خرید یا فروش'}"
    )

    if a["signal"]:
        msg += (
            f"\nورود: {fmt(a['entry'])}"
            f"\nحد ضرر: {fmt(a['sl'])}"
            f"\nهدف ۱: {fmt(a['tp1'])}"
            f"\nهدف ۲: {fmt(a['tp2'])}"
        )

    msg += "\n\nمنبع قیمت Yahoo Finance است و ممکن است با هیواکس اختلاف داشته باشد. سیگنال تضمین سود نیست."
    return msg

def main():
    if not TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is missing")

    state = load_state()

    updates = tg("getUpdates", {"timeout": 1})
    if updates and updates.get("ok"):
        for update in updates.get("result", []):
            message = update.get("message", {})
            chat_id = message.get("chat", {}).get("id")
            if chat_id and chat_id not in state["chat_ids"]:
                state["chat_ids"].append(chat_id)

    a = analyze(fetch_candles())
    print(report(a))

    # گزارش وضعیت آخرین کندل برای کاربران ثبت‌شده
    key = a["candle_time"]
    if key != state.get("last_candle"):
        for chat_id in state["chat_ids"]:
            tg("sendMessage", {
                "chat_id": chat_id,
                "text": report(a)
            })
        state["last_candle"] = key
        save_state(state)

if __name__ == "__main__":
    main()
