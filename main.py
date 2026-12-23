import os
import json
import requests
import pandas as pd
from datetime import datetime, timezone

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
API_URL = "https://biquote.io/api/XAUUSD/ohlc?interval=15m&limit=150"
STATE_FILE = "bot_state.json"

CURRENT_REPORT = "در حال دریافت اطلاعات بازار..."


def tg(method, payload):
    if not TOKEN:
        return None
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TOKEN}/{method}",
            json=payload,
            timeout=15
        )
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print("Telegram error:", e)
        return None


def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            s = json.load(f)
        s.setdefault("chat_ids", [])
        s.setdefault("last_candle", None)
        s.setdefault("update_offset", 0)
        return s
    except Exception:
        return {
            "chat_ids": [],
            "last_candle": None,
            "update_offset": 0
        }


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False)


def fetch_candles():
    r = requests.get(API_URL, timeout=20)
    r.raise_for_status()
    data = r.json()

    bars = data.get("bars", [])
    if not bars:
        raise RuntimeError("No market data returned")

    df = pd.DataFrame(bars)
    df["openTime"] = pd.to_datetime(
        df["openTime"], utc=True
    )

    for col in ["open", "high", "low", "close"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.dropna(
        subset=["open", "high", "low", "close"]
    )

    df = df[df["isOpen"] == False]
    df = df.sort_values("openTime")
    df = df.drop_duplicates("openTime")
    df = df.reset_index(drop=True)

    if len(df) < 60:
        raise RuntimeError("Not enough closed candles")

    age = (
        datetime.now(timezone.utc)
        - df.iloc[-1]["openTime"]
    ).total_seconds() / 60

    if age > 40 or age < -5:
        raise RuntimeError(
            f"Stale data: candle age {age:.1f} minutes"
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
            swing_highs.append(float(highs[i]))

        if (
            lows[i] < lows[i-1]
            and lows[i] < lows[i-2]
            and lows[i] < lows[i+1]
            and lows[i] < lows[i+2]
        ):
            swing_lows.append(float(lows[i]))

    if not swing_highs or not swing_lows:
        raise RuntimeError("Swing levels unavailable")

    return swing_highs[-1], swing_lows[-1]


def analyze(df):
    close = df["close"].astype(float)
    high = df["high"].astype(float)
    low = df["low"].astype(float)

    ema = close.ewm(span=50, adjust=False).mean()

    tr = pd.concat([
        high - low,
        (high - close.shift()).abs(),
        (low - close.shift()).abs()
    ], axis=1).max(axis=1)

    atr = float(tr.rolling(14).mean().iloc[-1])

    if pd.isna(atr) or atr <= 0:
        raise RuntimeError("ATR unavailable")

    resistance, support = find_swings(df)

    price = float(close.iloc[-1])
    previous = float(close.iloc[-2])
    candle_open = float(df["open"].iloc[-1])
    ema_value = float(ema.iloc[-1])

    signal = None

    if (
        previous <= resistance
        and price > resistance
        and price > ema_value
        and price > candle_open
    ):
        signal = "BUY"

    elif (
        previous >= support
        and price < support
        and price < ema_value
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
        "ema": ema_value,
        "support": support,
        "resistance": resistance,
        "signal": signal,
        "entry": entry,
        "sl": sl,
        "tp1": tp1,
        "tp2": tp2,
        "candle": str(df.iloc[-1]["openTime"])
    }


def fmt(x):
    return "—" if x is None else f"{x:.2f}"


def report(a):
    msg = (
        "طلای جهانی XAUUSD | تایم ۱۵ دقیقه\n"
        f"زمان کندل: {a['candle']}\n"
        f"قیمت: {fmt(a['price'])}\n"
        f"EMA50: {fmt(a['ema'])}\n"
        f"آخرین سقف معتبر: {fmt(a['resistance'])}\n"
        f"آخرین کف معتبر: {fmt(a['support'])}\n"
    )

    if a["signal"]:
        msg += (
            f"\nسیگنال: {a['signal']}\n"
            f"ورود: {fmt(a['entry'])}\n"
            f"حد ضرر: {fmt(a['sl'])}\n"
            f"هدف ۱: {fmt(a['tp1'])}\n"
            f"هدف ۲: {fmt(a['tp2'])}\n"
        )
    else:
        msg += "\nوضعیت: بدون تأیید خرید یا فروش\n"

    msg += "\nسیگنال تضمین سود نیست."
    return msg


def process_commands(state):
    global CURRENT_REPORT

    updates = tg("getUpdates", {
        "offset": state["update_offset"],
        "timeout": 1,
        "allowed_updates": ["message"]
    })

    if not updates or not updates.get("ok"):
        return

    for update in updates.get("result", []):
        message = update.get("message", {})
        chat_id = message.get("chat", {}).get("id")
        text = message.get("text", "").strip()

        if chat_id and chat_id not in state["chat_ids"]:
            state["chat_ids"].append(chat_id)

        if chat_id and text:
            command = text.split()[0].split("@")[0].lower()

            if command == "/start":
                tg("sendMessage", {
                    "chat_id": chat_id,
                    "text": (
                        "ربات سیگنال طلا فعال است.\n"
                        "برای مشاهده وضعیت بازار /status را بفرستید."
                    )
                })

            elif command == "/status":
                tg("sendMessage", {
                    "chat_id": chat_id,
                    "text": CURRENT_REPORT
                })

        state["update_offset"] = update["update_id"] + 1


def main():
    global CURRENT_REPORT

    if not TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN missing")

    state = load_state()

    try:
        df = fetch_candles()
        a = analyze(df)
        CURRENT_REPORT = report(a)
        print(CURRENT_REPORT)

        key = a["candle"]

        if key != state["last_candle"]:
            for chat_id in state["chat_ids"]:
                tg("sendMessage", {
                    "chat_id": chat_id,
                    "text": CURRENT_REPORT
                })

            state["last_candle"] = key

    except Exception as e:
        CURRENT_REPORT = (
            "اطلاعات بازار در دسترس نیست.\n"
            f"خطا: {str(e)}\n"
            "فعلاً معامله نکنید."
        )
        print(CURRENT_REPORT)

    process_commands(state)
    save_state(state)


if __name__ == "__main__":
    main()
