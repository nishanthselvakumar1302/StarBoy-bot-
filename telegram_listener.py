import ast
import json
import os
import time
import requests

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = str(os.getenv("TELEGRAM_CHAT_ID", "")).strip()
IG_USER_ID = os.getenv("IG_USER_ID", "").strip().strip('"').strip("'")
IG_ACCESS_TOKEN = "".join(os.getenv("IG_ACCESS_TOKEN", "").split()).strip('"').strip("'")
GITHUB_REPOSITORY = os.getenv("GITHUB_REPOSITORY", "nishanthselvakumar1302/StarBoy-bot-").strip()
GITHUB_BRANCH = os.getenv("GITHUB_BRANCH", "main").strip()

GRAPH_VERSION = "v27.0"
QUEUE_FILE = "pending_batch.json"
APPROVED_FILE = "approved_ready.json"
OFFSET_FILE = "tg_offset.txt"

BASE_URL = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"


def load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default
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


def safe_json(resp):
    try:
        return resp.json()
    except Exception:
        return {}


def format_hashtags(raw):
    """Converts a list or stringified list like \"['#Tag1', '#Tag2']\" into clean hashtags."""
    if isinstance(raw, list):
        return " ".join(str(x).strip() for x in raw if str(x).strip())
    text = str(raw or "").strip()
    if text.startswith("[") and text.endswith("]"):
        try:
            parsed = ast.literal_eval(text)
            if isinstance(parsed, list):
                return " ".join(str(x).strip() for x in parsed if str(x).strip())
        except Exception:
            pass
    return text


def answer_callback(callback_id, text):
    try:
        requests.post(
            f"{BASE_URL}/answerCallbackQuery",
            json={"callback_query_id": callback_id, "text": text[:190], "show_alert": True},
            timeout=10,
        )
    except Exception as exc:
        print(f"⚠️ answerCallbackQuery failed: {exc}")


def clear_inline_buttons(chat_id, message_id):
    if not message_id:
        return
    try:
        requests.post(
            f"{BASE_URL}/editMessageReplyMarkup",
            json={"chat_id": chat_id, "message_id": message_id, "reply_markup": {"inline_keyboard": []}},
            timeout=10,
        )
    except Exception as exc:
        print(f"⚠️ editMessageReplyMarkup failed: {exc}")


def send_message(chat_id, text):
    try:
        requests.post(
            f"{BASE_URL}/sendMessage",
            json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
            timeout=15,
        )
    except Exception as exc:
        print(f"⚠️ sendMessage failed: {exc}")


def resolve_image_url(draft):
    if draft.get("image_url"):
        return draft["image_url"]
    img_path = draft.get("image_path", "").replace("\\", "/").lstrip("./")
    if img_path and GITHUB_REPOSITORY:
        return f"https://raw.githubusercontent.com/{GITHUB_REPOSITORY}/{GITHUB_BRANCH}/{img_path}"
    return ""


def get_graph_host(token):
    # Unified Login / Facebook Login tokens (EAA...) use graph.facebook.com;
    # Instagram Login tokens (IG...) use graph.instagram.com.
    if token.startswith("EAA"):
        return f"https://graph.facebook.com/{GRAPH_VERSION}"
    return f"https://graph.instagram.com/{GRAPH_VERSION}"


def publish_to_instagram(image_url, caption):
    """3-step Meta Instagram Graph API publishing flow (JPEG on public HTTPS URL required)."""
    if not (IG_USER_ID and IG_ACCESS_TOKEN):
        return False, "Missing IG_USER_ID or IG_ACCESS_TOKEN secret."
    if not image_url:
        return False, "Missing public image_url."
    url_path = image_url.lower().split("?")[0]
    if url_path.endswith((".png", ".webp", ".heic")):
        return False, "Instagram API requires JPEG (.jpg), not PNG/WebP/HEIC."

    host = get_graph_host(IG_ACCESS_TOKEN)
    print(f"🔑 Token check: prefix='{IG_ACCESS_TOKEN[:4]}', length={len(IG_ACCESS_TOKEN)}, host={host}")
    print(f"📤 Publishing image URL: {image_url}")

    try:
        # Step 1: Create media container (send token in form body, not URL)
        r1 = requests.post(
            f"{host}/{IG_USER_ID}/media",
            data={
                "image_url": image_url,
                "caption": caption[:2200],
                "access_token": IG_ACCESS_TOKEN,
            },
            timeout=30,
        )
        j1 = safe_json(r1)
        if r1.status_code != 200 or "id" not in j1:
            return False, f"Container error ({r1.status_code}): {r1.text[:280]}"
        container_id = j1["id"]
        print(f"📦 Container created: {container_id}")

        # Step 2: Poll container until status_code is FINISHED
        last_status = None
        for _ in range(15):
            time.sleep(2)
            r2 = requests.get(
                f"{host}/{container_id}",
                params={"fields": "status_code", "access_token": IG_ACCESS_TOKEN},
                timeout=15,
            )
            j2 = safe_json(r2)
            if r2.status_code != 200:
                return False, f"Status check error ({r2.status_code}): {r2.text[:220]}"
            last_status = j2.get("status_code")
            print(f"⏳ Container status: {last_status}")
            if last_status == "FINISHED":
                break
            if last_status in ("ERROR", "EXPIRED"):
                return False, f"Container failed with status: {last_status}"

        if last_status != "FINISHED":
            return False, f"Container timed out before FINISHED (last status: {last_status})."

        # Step 3: Publish media container
        r3 = requests.post(
            f"{host}/{IG_USER_ID}/media_publish",
            data={
                "creation_id": container_id,
                "access_token": IG_ACCESS_TOKEN,
            },
            timeout=30,
        )
        j3 = safe_json(r3)
        if r3.status_code == 200 and "id" in j3:
            return True, j3["id"]
        return False, f"Publish error ({r3.status_code}): {r3.text[:280]}"

    except requests.RequestException as exc:
        return False, f"Network error calling Meta API: {exc}"


def find_draft(batch, idx):
    for item in batch:
        if item.get("index") == idx:
            return item
    if 1 <= idx <= len(batch):
        return batch[idx - 1]
    return None


def log_bot_diagnostics():
    """Logs bot identity and webhook status (no secrets) when 0 updates are returned."""
    try:
        me = safe_json(requests.get(f"{BASE_URL}/getMe", timeout=10))
        if me.get("ok"):
            bot_info = me.get("result", {})
            print(f"🤖 Bot check: @{bot_info.get('username')} (id={bot_info.get('id')})")
        else:
            print(f"⚠️ getMe failed: {me}")

        wh = safe_json(requests.get(f"{BASE_URL}/getWebhookInfo", timeout=10))
        if wh.get("ok"):
            info = wh.get("result", {})
            print(
                "🔎 Webhook info: "
                f"url='{info.get('url', '')}', "
                f"pending={info.get('pending_update_count', 0)}, "
                f"allowed_updates={info.get('allowed_updates', 'all')}, "
                f"last_error='{info.get('last_error_message', '')}'"
            )
    except Exception as exc:
        print(f"⚠️ Diagnostic check failed: {exc}")


def handle_callback(callback_query):
    cb_id = callback_query["id"]
    data = callback_query.get("data", "")
    msg = callback_query.get("message", {})
    chat_id = str(msg.get("chat", {}).get("id", ""))
    message_id = msg.get("message_id")

    if chat_id != TELEGRAM_CHAT_ID:
        print(f"⚠️ Ignored callback from chat_id={chat_id} (does not match TELEGRAM_CHAT_ID secret).")
        return

    if data.startswith("approve_"):
        try:
            idx = int(data.split("_")[1])
        except (IndexError, ValueError):
            answer_callback(cb_id, "Invalid approval payload.")
            return

        batch = load_json(QUEUE_FILE, [])
        draft = find_draft(batch, idx)
        if not draft:
            answer_callback(cb_id, "⚠️ Draft batch expired. Run workflow for fresh drafts.")
            return

        if draft.get("status") == "PUBLISHED":
            clear_inline_buttons(chat_id, message_id)
            answer_callback(cb_id, f"ℹ️ Draft #{idx} was already published.")
            return

        clean_tags = format_hashtags(draft.get("hashtags", ""))
        caption_full = f"{draft.get('caption', '').strip()}\n\n{clean_tags}".strip()
        image_url = resolve_image_url(draft)

        ok, info = publish_to_instagram(image_url, caption_full)

        if ok:
            clear_inline_buttons(chat_id, message_id)
            draft["status"] = "PUBLISHED"
            draft["ig_media_id"] = info
            save_json(QUEUE_FILE, batch)

            approved = load_json(APPROVED_FILE, [])
            approved.append(draft)
            save_json(APPROVED_FILE, approved[-100:])

            answer_callback(cb_id, f"✅ Draft #{idx} Published to Instagram!")
            send_message(
                chat_id,
                f"✅ PUBLISHED LIVE TO INSTAGRAM [{draft.get('tag', '')}]\n"
                f"🆔 Media ID: {info}\n"
                f"📰 {draft.get('headline', '')}",
            )
            print(f"✅ Published Draft #{idx} (Media ID: {info})")
        else:
            # Keep buttons on failure so you can fix the issue and tap Approve again
            answer_callback(cb_id, f"⚠️ Publish failed: {info[:80]}")
            send_message(
                chat_id,
                f"⚠️ Draft #{idx} Approved, but Instagram publish failed:\n{info}\n\n"
                f"(Approve button kept active so you can retry after fixing.)\n\n"
                f"--- COPY CAPTION BELOW ---\n\n{caption_full}",
            )
            print(f"⚠️ Draft #{idx} failed: {info}")

    elif data.startswith("reject_"):
        try:
            idx = int(data.split("_")[1])
        except (IndexError, ValueError):
            return
        batch = load_json(QUEUE_FILE, [])
        draft = find_draft(batch, idx)
        if draft:
            draft["status"] = "REJECTED"
            save_json(QUEUE_FILE, batch)
        answer_callback(cb_id, f"❌ Draft #{idx} Rejected.")
        clear_inline_buttons(chat_id, message_id)
        send_message(chat_id, f"🗑️ Skipped Draft #{idx}.")
        print(f"❌ Rejected Draft #{idx}")


def handle_text_command(message):
    chat_id = str(message.get("chat", {}).get("id", ""))
    text = message.get("text", "").strip().lower()

    if chat_id != TELEGRAM_CHAT_ID:
        print(f"⚠️ Ignored message from chat_id={chat_id} (does not match TELEGRAM_CHAT_ID secret).")
        return

    if text == "/status":
        approved = load_json(APPROVED_FILE, [])
        pending = load_json(QUEUE_FILE, [])
        pending_count = sum(1 for item in pending if item.get("status") == "PENDING")
        send_message(
            chat_id,
            f"🟢 STAR BOY Approve Listener is active.\n"
            f"⏳ Pending cards in current batch: {pending_count}\n"
            f"📊 Total published posts logged: {len(approved)}",
        )
        print("🟢 Replied to /status command.")


def run_once():
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        print("❌ Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID.")
        return

    offset = load_offset()
    params = {
        "timeout": 5,
        "allowed_updates": json.dumps(["callback_query", "message"]),
    }
    if offset is not None:
        params["offset"] = offset
    print(f"📡 Polling Telegram (offset={offset})...")

    try:
        resp = requests.get(f"{BASE_URL}/getUpdates", params=params, timeout=20)
        data = safe_json(resp)

        if not data.get("ok") and data.get("error_code") == 409:
            print("🧹 Active webhook detected—deleting webhook and retrying...")
            del_resp = requests.post(
                f"{BASE_URL}/deleteWebhook",
                json={"drop_pending_updates": False},
                timeout=15,
            )
            print(f"🧹 deleteWebhook response: {del_resp.text[:160]}")
            resp = requests.get(f"{BASE_URL}/getUpdates", params=params, timeout=20)
            data = safe_json(resp)
    except requests.RequestException as exc:
        print(f"❌ Network error polling Telegram: {exc}")
        return

    if not data.get("ok"):
        print(f"❌ Telegram getUpdates error: {resp.text[:250]}")
        return

    updates = data.get("result", [])
    print(f"📬 Fetched {len(updates)} Telegram update(s).")

    if not updates:
        log_bot_diagnostics()
        return

    for update in updates:
        offset = update["update_id"] + 1
        save_offset(offset)

        if "callback_query" in update:
            handle_callback(update["callback_query"])
        elif "message" in update and "text" in update["message"]:
            handle_text_command(update["message"])


if __name__ == "__main__":
    run_once()
