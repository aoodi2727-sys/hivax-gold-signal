import os
import json
import time
import urllib.request
import urllib.parse
from datetime import datetime

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
SYMBOL = "XAUUSD=X"
INTERVAL = "15m"
CHAT_IDS = set()
LAST_SIGNAL = None
LAST_CANDLE = None
LAST_UPDATE = 0


def api(url, data=None):
    headers = {"User-Agent": "Mozilla/5.0"}
    if data is not None:
        data = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read())


def telegram(method, data=None):
    return api(
        f"https://api.telegram.org/bot{TOKEN}/{method}",
        data or {}
    )


def send(chat_id, message):
    telegram("sendMessage", {
        "chat_id": chat_id,
        "text": message
    })


def market():
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        + urllib.parse.quote(SYMBOL, safe="")
        + "?range=5d&interval=15m"
    )
    result = api(url)["chart"]["result"][0]
    q = result["indicators"]["quote"][0]

    candles = []
    for i, t in enumerate(result["timestamp"]):
        values = [q[k][i] for k in ("open", "high", "low", "close")]
        if all(v is not None for v in values):
            candles.append({
                "time": t,
                "open": float(values[0]),
                "high": float(values[1]),
                "low": float(values[2]),
                "close": float(values[3])
            })

    if len(candles) < 60:
        raise ValueError("Insufficient market data")

    return candles[:-1]


def ema(values, period):
    alpha = 2 / (period + 1)
    current = sum(values[:period]) / period
    result = [None] * (period - 1) + [current]

    for value in values[period:]:
        current = alpha * value + (1 - alpha) * current
        result.append(current)

    return result


def atr(candles, period=14):
    tr = []
    for i in range(1, len(candles)):
        c = candles[i]
        p = candles[i - 1]
        tr.append(max(
            c["high"] - c["low"],
            abs(c["high"] - p["close"]),
            abs(c["low"] - p["close"])
        ))
    return sum(tr[-period:]) / period


def analyze():
    candles = market()
    closes = [c["close"] for c in candles]

    e20 = ema(closes, 20)
    e50 = ema(closes, 50)
    volatility = atr(candles)

    previous_fast = e20[-2]
    previous_slow = e50[-2]
    current_fast = e20[-1]
    current_slow = e50[-1]

    signal = None

    if previous_fast <= previous_slow and current_fast > current_slow:
        signal = "BUY"
    elif previous_fast >= previous_slow and current_fast < current_slow:
        signal = "SELL"

    price = closes[-1]

    return {
        "price": price,
        "ema20": current_fast,
        "ema50": current_slow,
        "atr": volatility,
        "signal": signal,
        "time": candles[-1]["time"]
    }


def signal_text(d):
    buy = d["signal"] == "BUY"

    stop = d["price"] - 1.5 * d["atr"] if buy else d["price"] + 1.5 * d["atr"]
    target = d["price"] + 2 * d["atr"] if buy else d["price"] - 2 * d["atr"]

    return (
        "GOLD SIGNAL\n\n"
        + ("BUY - خرید" if buy else "SELL - فروش")
        + f"\nEntry: {d['price']:.2f}"
        + f"\nStop Loss: {stop:.2f}"
        + f"\nTake Profit: {target:.2f}"
        + f"\nEMA20: {d['ema20']:.2f}"
        + f"\nEMA50: {d['ema50']:.2f}"
        + f"\nATR: {d['atr']:.2f}"
        + "\nTimeframe: 15m"
        + "\nSource: Yahoo Finance"
    )


def main():
    global LAST_UPDATE, LAST_SIGNAL, LAST_CANDLE

    if not TOKEN:
        raise ValueError("Telegram token missing")

    print("Hivax Gold Signal Bot started")

    while True:
        try:
            updates = telegram("getUpdates", {
                "offset": LAST_UPDATE,
                "timeout": 10
            })

            for update in updates.get("result", []):
                LAST_UPDATE = update["update_id"] + 1
                msg = update.get("message", {})
                chat_id = msg.get("chat", {}).get("id")
                command = msg.get("text", "")

                if not chat_id:
                    continue

                if command == "/start":
                    CHAT_IDS.add(chat_id)
                    send(chat_id,
                         "Gold Signal Bot Active\n"
                         "/status - Bot status\n"
                         "/price - Market analysis")

                elif command == "/status":
                    send(chat_id, "Bot is running. Market: Yahoo Finance.")

                elif command == "/price":
                    d = analyze()
                    send(chat_id,
                         f"Price: {d['price']:.2f}\n"
                         f"EMA20: {d['ema20']:.2f}\n"
                         f"EMA50: {d['ema50']:.2f}\n"
                         f"ATR: {d['atr']:.2f}\n"
                         f"Signal: {d['signal'] or 'No new crossover'}")

            d = analyze()
            candle = d["time"]

            if d["signal"] and candle != LAST_CANDLE:
                message = signal_text(d)

                for chat_id in CHAT_IDS:
                    send(chat_id, message)

                LAST_CANDLE = candle
                LAST_SIGNAL = d["signal"]

            time.sleep(60)

        except Exception as error:
            print("ERROR:", error)
            time.sleep(15)


if __name__ == "__main__":
    main()
