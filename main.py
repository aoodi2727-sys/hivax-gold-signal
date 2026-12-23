import os
import json
import requests
import pandas as pd
from datetime import datetime, timezone

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
API_URL = "https://biquote.io/api/XAUUSD/ohlc?interval=15m&limit=150"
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
            state = json.load(f)
            state.setdefault("chat_ids", [])
            state.setdefault("last_candle", None)
            return state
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
    df = df.sort_values("openTime")
    df = df.drop_duplicates(subset=["openTime"])
    df = df.reset_index(drop=True)

    if len(df) < 60:
        raise RuntimeError("Not enough closed candles")

    age = (
        datetime.now(timezone.utc) -
        df.iloc[-1]["openTime"]
    ).total_seconds() / 60

    if age > 40 or age < -5:
        raise RuntimeError(
            f"STALE OR INVALID DATA: candle age {age:.0f} minutes"
        )

    return df

def find_swings(df):
    highs = df["high"].tolist()
    lows = df["low"].tolist()

    swing_highs = []
    swing_lows = []

    for i in range(2, len(df) - 2):
        if (
            highs[i] > highs[i-1]
            and highs[i] > highs[i-2]
            and highs[i] > highs[i+1]
            and highs[i] > highs[i+2]
        ):
            swing_highs.append((i, float(highs[i])))

        if (
            lows[i] < lows[i-1]
            and lows[i] < lows[i-2]
            and lows[i] < lows[i+1]
            and lows[i] < lows[i+2]
        ):
            swing_lows.append((i, float(lows[i])))

    if not swing_highs or not swing_lows:
        raise RuntimeError("Confirmed swing levels not found")

    return swing_highs[-1], swing_lows[-1]

def analyze(df):
    close = df["close"].astype(float)
    high = df["high"].astype(float)
    low = df["low"].astype(float)

    ema50 = close.ewm(span=50, adjust=False).mean()

    tr = pd.concat([
        high - low,
        (high - close.shift()).abs(),
        (low - close.shift()).abs()
    ], axis=1).max(axis=1)

    atr = float(tr.rolling(14).mean().iloc[-1])

    if pd.isna(atr) or atr <= 0:
        raise RuntimeError("ATR unavailable")

    last_high, last_low = find_swings(df)

    price = float(close.iloc[-1])
    previous_price = float(close.iloc[-2])
    candle_open = float(df["open"].iloc[-1])
    ema = float(ema50.iloc[-1])

    resistance = last_high[1]
    support = last_low[1]

    signal = None

    if (
        previous_price <= resistance
        and price > resistance
        and price > ema
        and price > candle_open
    ):
        signal = "BUY"

    elif (
        previous_price >= support
        and price < support
        and price < ema
        and price < candle_open
    ):
        signal = "SELL"

    entry = sl = tp1 = tp2 = None

    if signal:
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
        "ema50": ema,
        "support": support,
        "resistance": resistance,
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
        f"EMA50: {fmt(a['ema50'])}\n"
        f"آخرین سقف معتبر: {fmt(a['resistance'])}\n"
        f"آخرین کف معتبر: {fmt(a['support'])}\n"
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

if __name__ == "__main__":
    main()
