import os
import json
import time
import subprocess
import requests

# 1. CONFIGURATION (Use environment variables or paste your Telegram keys)
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "PASTE_YOUR_TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = str(os.getenv("TELEGRAM_CHAT_ID", "PASTE_YOUR_TELEGRAM_CHAT_ID"))

QUEUE_FILE = "pending_batch.json"
APPROVED_FILE = "approved_ready.json"
OFFSET_FILE = "tg_offset.txt"

BASE_URL = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"

def load_json(path, default):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return default

def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

def load_offset():
    if os.path.exists(OFFSET_FILE):
        with open(OFFSET_FILE, "r", encoding="utf-8") as f:
            val = f.read().strip()
            return int(val) if val.isdigit() else None
    return None

def save_offset(offset):
    with open(OFFSET_FILE, "w", encoding="utf-8") as f:
        f.write(str(offset))

def answer_callback(callback_id, text):
    requests.post(
        f"{BASE_URL}/answerCallbackQuery",
        json={"callback_query_id": callback_id, "text": text},
        timeout=10,
    )

def clear_inline_buttons(chat_id, message_id):
    requests.post(
        f"{BASE_URL}/editMessageReplyMarkup",
        json={"chat_id": chat_id, "message_id": message_id, "reply_markup": {"inline_keyboard": []}},
        timeout=10,
    )

def send_message(chat_id, text):
    requests.post(
        f"{BASE_URL}/sendMessage",
        json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
        timeout=15,
    )

def handle_callback(callback_query):
    cb_id = callback_query["id"]
    data = callback_query.get("data", "")
    msg = callback_query.get("message", {})
    chat_id = str(msg.get("chat", {}).get("id", ""))
    message_id = msg.get("message_id")

    if chat_id != TELEGRAM_CHAT_ID:
        return

    if data.startswith("approve_"):
        idx = int(data.split("_")[1])
        batch = load_json(QUEUE_FILE, [])
        if 1 <= idx <= len(batch):
            draft = batch[idx - 1]
            draft["status"] = "APPROVED"
            approved = load_json(APPROVED_FILE, [])
            approved.append(draft)
            save_json(APPROVED_FILE, approved[-100:])

            answer_callback(cb_id, f"✅ Draft #{idx} Approved!")
            clear_inline_buttons(chat_id, message_id)

            ready_text = (
                f"✅ APPROVED FOR @_.star._.boy.___ [{draft.get('tag', '')}]\n"
                f"🖼️ File: {draft.get('image_path', '')}\n\n"
                f"--- COPY CAPTION BELOW ---\n\n"
                f"{draft.get('caption', '')}\n\n"
                f"{draft.get('hashtags', '')}"
            )
            send_message(chat_id, ready_text)
            print(f"✅ Approved Draft #{idx}: {draft.get('headline', '')}")
        else:
            answer_callback(cb_id, "⚠️ Draft batch expired. Send /run for fresh drafts.")

    elif data.startswith("reject_"):
        idx = int(data.split("_")[1])
        answer_callback(cb_id, f"❌ Draft #{idx} Rejected.")
        clear_inline_buttons(chat_id, message_id)
        send_message(chat_id, f"🗑️ Skipped Draft #{idx}.")
        print(f"❌ Rejected Draft #{idx}")

def handle_text_command(message):
    chat_id = str(message.get("chat", {}).get("id", ""))
    text = message.get("text", "").strip().lower()

    if chat_id != TELEGRAM_CHAT_ID:
        return

    if text == "/run":
        send_message(chat_id, "⏳ Scanning all 5 categories and generating fresh cards...")
        print("🚀 Triggered starboy_engine.py from Telegram /run command...")
        subprocess.Popen(["py", "starboy_engine.py"])
    elif text == "/status":
        approved = load_json(APPROVED_FILE, [])
        send_message(chat_id, f"🟢 STAR BOY Listener is active.\n📊 Total approved posts logged: {len(approved)}\n💡 Send /run anytime to fetch fresh news.")

def run_listener():
    print("🎧 STAR BOY Telegram Listener started! Waiting for your Approve/Reject taps...")
    offset = load_offset()

    while True:
        try:
            params = {"timeout": 25, "allowed_updates": ["callback_query", "message"]}
            if offset is not None:
                params["offset"] = offset

            resp = requests.get(f"{BASE_URL}/getUpdates", params=params, timeout=35).json()
            if not resp.get("ok"):
                time.sleep(3)
                continue

            for update in resp.get("result", []):
                offset = update["update_id"] + 1
                save_offset(offset)

                if "callback_query" in update:
                    handle_callback(update["callback_query"])
                elif "message" in update and "text" in update["message"]:
                    handle_text_command(update["message"])

        except KeyboardInterrupt:
            print("\n🛑 Listener stopped.")
            break
        except Exception as e:
            print(f"⚠️ Connection hiccup ({e}), retrying in 3s...")
            time.sleep(3)

if __name__ == "__main__":
    run_listener()
