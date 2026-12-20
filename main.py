import os
import json
import requests
import pandas as pd
from datetime import datetime, timezone

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
API_URL = "https://biquote.io/api/XAUUSD/ohlc?interval=15m&limit=100"
STATE_FILE = "bot_state.json"

def tg(method, payload):
    if not TOKEN:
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
    response = requests.get(API_URL, timeout=20)
    response.raise_for_status()
    data = response.json()

    bars = data.get("bars", [])
    if not bars:
        raise RuntimeError("No market data returned")

    df = pd.DataFrame(bars)
    df["openTime"] = pd.to_datetime(df["openTime"], utc=True)

    for col in ["open", "high", "low", "close"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.dropna(subset=["open", "high", "low", "close"])
    df = df[df["isOpen"] == False]
    df = df.sort_values("openTime").reset_index(drop=True)

    if len(df) < 60:
        raise RuntimeError("Not enough closed candles")

    age = (datetime.now(timezone.utc) - df.iloc[-1]["openTime"]).total_seconds() / 60
    if age > 40:
        raise RuntimeError(f"STALE DATA: last closed candle is {age:.0f} minutes old")

    return df

def analyze(df):
    close = df["close"].astype(float)
    high = df["high"].astype(float)
    low = df["low"].astype(float)

    ema20 = close.ewm(span=20, adjust=False).mean()
    ema50 = close.ewm(span=50, adjust=False).mean()

    tr = pd.concat([
        high - low,
        (high - close.shift()).abs(),
        (low - close.shift()).abs()
    ], axis=1).max(axis=1)

    atr = float(tr.rolling(14).mean().iloc[-1])
    price = float(close.iloc[-1])
    candle_open = float(df["open"].iloc[-1])

    previous_high = float(high.iloc[-6:-1].max())
    previous_low = float(low.iloc[-6:-1].min())

    signal = None
    if price > candle_open and price > previous_high and ema20.iloc[-1] > ema50.iloc[-1]:
        signal = "BUY"
    elif price < candle_open and price < previous_low and ema20.iloc[-1] < ema50.iloc[-1]:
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
        "entry": entry,
        "sl": sl,
        "tp1": tp1,
        "tp2": tp2,
        "atr": atr,
        "candle_time": str(df.iloc[-1]["openTime"])
    }

def fmt(x):
    return "—" if x is None else f"{x:.2f}"

def report(a):
    msg = (
        "طلای جهانی XAUUSD | کندل ۱۵ دقیقه\n"
        f"زمان کندل: {a['candle_time']}\n"
        f"قیمت: {fmt(a['price'])}\n"
        f"وضعیت: {a['signal'] or 'بدون تأیید خرید یا فروش'}"
    )
    if a["signal"]:
        msg += (
            f"\nورود: {fmt(a['entry'])}"
            f"\nحد ضرر: {fmt(a['sl'])}"
            f"\nهدف ۱: {fmt(a['tp1'])}"
            f"\nهدف ۲: {fmt(a['tp2'])}"
        )
    msg += "\n\nسیگنال تضمین سود نیست."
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

    try:
        df = fetch_candles()
        a = analyze(df)
        print(report(a))

        key = a["candle_time"]
        if key != state.get("last_candle"):
            for chat_id in state["chat_ids"]:
                tg("sendMessage", {
                    "chat_id": chat_id,
                    "text": report(a)
                })
            state["last_candle"] = key
            save_state(state)

    except Exception as exc:
        print("Market data check:", exc)
        if "STALE DATA" in str(exc):
            print("No signal sent because market data is old.")

if __name__ == "__main__":
    main()
