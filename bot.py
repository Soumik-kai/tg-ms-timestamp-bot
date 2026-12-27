import os
import threading
from datetime import datetime, timezone, timedelta
from flask import Flask
import telebot
from pymongo import MongoClient, ASCENDING

# --- Configuration ---
BOT_TOKEN = os.environ["BOT_TOKEN"]
MONGO_URI = os.environ["MONGO_URI"]
PORT = int(os.environ.get("PORT", 8080))
IST = timezone(timedelta(hours=5, minutes=30))

# Keep timestamps for 30 days automatically (MongoDB TTL index)
RETENTION_SECONDS = 30 * 24 * 60 * 60

# --- Database Setup ---
client = MongoClient(MONGO_URI)
db = client["tg_timestamp_bot"]
logs = db["message_logs"]
logs.create_index([("chat_id", ASCENDING), ("msg_id", ASCENDING)], unique=True)
logs.create_index("created_at", expireAfterSeconds=RETENTION_SECONDS)

# --- Bot Setup ---
bot = telebot.TeleBot(BOT_TOKEN, threaded=True)

@bot.message_handler(commands=["start"])
def send_welcome(message):
    print(f"/start received from {message.from_user.id}", flush=True)
    bot.send_message(
        message.chat.id,
        "Welcome to Time Stamp Bot!\n\n"
        "I record the live server arrival time of group messages down to the millisecond (IST).\n\n"
        "How to use:\n"
        "• Add me to your group.\n"
        "• Reply to any logged message with /time or /ms to see its exact arrival time and Message ID.\n\n"
        "(Note: Timestamps are stored for 30 days and only recorded for messages sent while I'm active.)",
    )
    
@bot.message_handler(commands=["ms", "time"])
def check_timestamp(message):
    if not message.reply_to_message:
        bot.reply_to(
            message,
            "Reply to any logged group message with `/ms` to view its recorded arrival timestamp.",
            parse_mode="Markdown",
        )
        return

    target = message.reply_to_message
    record = logs.find_one({"chat_id": message.chat.id, "msg_id": target.message_id})
    tg_date = datetime.fromtimestamp(target.date, IST).strftime("%d %b %Y, %H:%M:%S")

    if record:
        bot.reply_to(
            message,
            f"⏱ **Arrival Time:** `{record['arrival_ms']}` IST\n"
            f"📅 **Telegram Time:** `{tg_date}` IST\n"
            f"🆔 **Message ID:** `{target.message_id}`\n"
            f"*(Recorded live by bot server)*",
            parse_mode="Markdown",
        )
    else:
        bot.reply_to(
            message,
            f"⚠️ **Not in live log** (sent before tracking started or expired).\n"
            f"📅 **Telegram Time:** `{tg_date}.000` IST\n"
            f"🆔 **Message ID:** `{target.message_id}`",
            parse_mode="Markdown",
        )

@bot.message_handler(
    func=lambda m: m.chat.type in ["group", "supergroup"],
    content_types=[
        "text", "photo", "video", "sticker", "animation",
        "document", "voice", "audio", "dice", "poll"
    ],
)
def log_group_message(message):
    now_utc = datetime.now(timezone.utc)
    now_ist_str = now_utc.astimezone(IST).strftime("%d %b %Y, %H:%M:%S.%f")[:-3]

    logs.update_one(
        {"chat_id": message.chat.id, "msg_id": message.message_id},
        {
            "$setOnInsert": {
                "arrival_ms": now_ist_str,
                "tg_date": message.date,
                "created_at": now_utc,
            }
        },
        upsert=True,
    )

# --- Keep-Alive Web Server for Render ---
app = Flask(__name__)

@app.route("/")
def health():
    return "OK - Timestamp bot is running", 200

def run_bot():
    bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30)

if __name__ == "__main__":
    threading.Thread(target=run_bot, daemon=True).start()
    app.run(host="0.0.0.0", port=PORT)
