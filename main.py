
import os
import json
import time
import urllib.request
import urllib.parse
from datetime import datetime, timezone

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
SYMBOL = "XAUUSD=X"
INTERVAL = "15m"
last_signal_candle = None
last_update_id = 0


def request_json(url, data=None):
    headers = {"User-Agent": "Mozilla/5.0"}
    if data is not None:
        data = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=25) as response:
        return json.loads(response.read())


def telegram(method, data=None):
    url = f"https://api.telegram.org/bot{TOKEN}/{method}"
    return request_json(url, data or {})


def send(chat_id, message):
    telegram("sendMessage", {
        "chat_id": chat_id,
        "text": message
    })


def get_market():
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        + urllib.parse.quote(SYMBOL, safe="")
        + "?range=5d&interval=15m"
    )

    result = request_json(url)["chart"]["result"][0]
    timestamps = result["timestamp"]
    quote = result["indicators"]["quote"][0]

    candles = []
    for i, timestamp in enumerate(timestamps):
        values = [
            quote["open"][i],
            quote["high"][i],
            quote["low"][i],
            quote["close"][i]
        ]
        if all(v is not None for v in values):
            candles.append({
                "time": timestamp,
                "open": float(values[0]),
                "high": float(values[1]),
                "low": float(values[2]),
                "close": float(values[3])
            })

    if len(candles) < 60:
        raise ValueError("Not enough market data")

    # Exclude the currently forming candle
    return candles[:-1]


def ema(values, period):
    result = []
    alpha = 2 / (period + 1)
    current = sum(values[:period]) / period
    result.extend([None] * (period - 1))
    result.append(current)

    for value in values[period:]:
        current = alpha * value + (1 - alpha) * current
        result.append(current)

    return result


def calculate_atr(candles, period=14):
    tr = []

    for i in range(1, len(candles)):
        current = candles[i]
        previous = candles[i - 1]

        value = max(
            current["high"] - current["low"],
            abs(current["high"] - previous["close"]),
            abs(current["low"] - previous["close"])
        )
        tr.append(value)

    return sum(tr[-period:]) / period


def analyze():
    candles = get_market()
    closes = [c["close"] for c in candles]

    fast = ema(closes, 20)
    slow = ema(closes, 50)
    atr = calculate_atr(candles)

    price = closes[-1]
    candle_time = candles[-1]["time"]

    previous_fast = fast[-2]
    previous_slow = slow[-2]
    current_fast = fast[-1]
    current_slow = slow[-1]

    signal = None

    if previous_fast <= previous_slow and current_fast > current_slow:
        signal = "BUY"

    elif previous_fast >= previous_slow and current_fast < current_slow:
        signal = "SELL"

    return {
        "price": price,
        "atr": atr,
        "signal": signal,
        "time": candle_time,
        "ema20": current_fast,
        "ema50": current_slow
    }


def signal_message(data):
    price = data["price"]
    atr = data["atr"]
    signal = data["signal"]

    if signal == "BUY":
        stop = price - (1.5 * atr)
        target = price + (2 * atr)
        direction = "BUY - خرید"

    else:
        stop = price + (1.5 * atr)
        target = price - (2 * atr)
        direction = "SELL - فروش"

    return (
        f"XAUUSD - GOLD\n"
        f"Signal: {direction}\n\n"
        f"Entry: {price:.2f}\n"
        f"Stop Loss: {stop:.2f}\n"
        f"Take Profit: {target:.2f}\n\n"
        f"EMA 20: {data['ema20']:.2f}\n"
        f"EMA 50: {data['ema50']:.2f}\n"
        f"ATR: {atr:.2f}\n"
        f"Timeframe: 15m\n"
        f"Source: Yahoo Finance\n\n"
        f"Signal only - No automatic trading."
    )


def main():
    global last_update_id, last_signal_candle

    if not TOKEN:
        print("Telegram token is missing")
        return

    print("XAU Gold Signal Bot started")

    last_check = 0

    while True:
        try:
            updates = telegram("getUpdates", {
                "offset": last_update_id,
                "timeout": 10
            })

            for update in updates.get("result", []):
                last_update_id = update["update_id"] + 1

                message = update.get("message", {})
                chat_id = message.get("chat", {}).get("id")
                command = message.get("text", "")

                if not chat_id:
                    continue

                if command == "/start":
                    send(chat_id,
                         "XAU Gold Signal Bot is active.\n"
                         "Commands:\n/status - Bot status\n"
                         "/price - Current gold analysis")

                elif command == "/status":
                    send(chat_id,
                         "Bot is running.\n"
                         "Market source: Yahoo Finance\n"
                         "Symbol: XAUUSD\n"
                         "Timeframe: 15m")

                elif command == "/price":
                    data = analyze()
                    send(chat_id,
                         f"XAUUSD: {data['price']:.2f}\n"
                         f"EMA20: {data['ema20']:.2f}\n"
                         f"EMA50: {data['ema50']:.2f}\n"
                         f"ATR: {data['atr']:.2f}\n"
                         f"Signal: {data['signal'] or 'No new crossover'}")

            if time.time() - last_check >= 60:
                last_check = time.time()

                data = analyze()
                candle_id = data["time"]

                if (data["signal"] and
                        candle_id != last_signal_candle):

                    message = signal_message(data)

                    # Send only to users who started the bot
                    # The bot owner must use /price or /start first.
                    print(message)

                    last_signal_candle = candle_id

        except Exception as error:
            print("Error:", error)
            time.sleep(10)


if __name__ == "__main__":
    main()
