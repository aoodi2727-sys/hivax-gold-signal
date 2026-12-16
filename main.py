
import os
import json
import time
import urllib.request
import urllib.parse

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

def telegram(method, data=None):
    url = f"https://api.telegram.org/bot{TOKEN}/{method}"
    payload = urllib.parse.urlencode(data or {}).encode()
    request = urllib.request.Request(url, data=payload)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read())

def main():
    if not TOKEN:
        print("Telegram token is missing")
        return

    print("Hivax Gold Signal Bot started")

    offset = 0

    while True:
        try:
            updates = telegram("getUpdates", {
                "offset": offset,
                "timeout": 20
            })

            for update in updates.get("result", []):
                offset = update["update_id"] + 1
                message = update.get("message", {})
                chat_id = message.get("chat", {}).get("id")
                command = message.get("text", "")

                if not chat_id:
                    continue

                if command == "/start":
                    reply = (
                        "Hivax Gold Signal Bot is active.\n"
                        "Commands:\n"
                        "/status - Check bot status"
                    )
                    telegram("sendMessage", {
                        "chat_id": chat_id,
                        "text": reply
                    })

                elif command == "/status":
                    telegram("sendMessage", {
                        "chat_id": chat_id,
                        "text": "Bot is running. Market connection is not configured yet."
                    })

        except Exception as error:
            print("Error:", error)
            time.sleep(5)

if __name__ == "__main__":
    main()
