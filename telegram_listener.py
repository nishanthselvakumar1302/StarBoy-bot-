"""Telegram-only review. The edited private card is the durable decision."""
import argparse
import os
import re
import time

import requests


def clean_copy(text):
    if text.startswith("☀️ MORNING #"):
        return text.partition("\n\n")[2].split("\n\nOriginal STAR BOY")[0].strip()
    return text.partition("📝 CAPTION\n")[2].split("\n\n🔎")[0].strip()


class Reviewer:
    def __init__(self, token, chat):
        if not token or not chat:
            raise ValueError("Missing Telegram configuration")
        self.chat = str(chat)
        self.bot = token.split(":")[0]
        self.endpoint = f"https://api.telegram.org/bot{token}/"
        self.session = requests.Session()
        self.offset = None
        self.decided = set()

    def call(self, method, **payload):
        # Never log bot URLs, raw payloads or private Telegram responses.
        try:
            result = self.session.post(self.endpoint+method, json=payload,
                                       timeout=(4, payload.get("timeout",0)+7)).json()
            if result.get("ok"):
                return result.get("result", True)
            if method.startswith("edit") and "message is not modified" in result.get("description",""):
                return True
            if result.get("error_code")==409:
                raise RuntimeError("Another listener or webhook is active. Leaving it intact.")
            print(f"Telegram {method} returned {result.get('error_code')}")
        except (requests.RequestException, ValueError):
            print(f"Telegram {method} unavailable")
        return None

    def callback(self, query):
        msg = query.get("message") or {}
        chat = msg.get("chat") or {}
        mid = msg.get("message_id")
        data = query.get("data","")
        if (str(chat.get("id"))!=self.chat or not mid or
                str(msg.get("from",{}).get("id"))!=self.bot or
                (chat.get("type")=="private" and str(query.get("from",{}).get("id"))!=self.chat)):
            return
        def answer(text):
            self.call("answerCallbackQuery", callback_query_id=query["id"], text=text)

        if data in ("muse_approved","muse_rejected"):
            answer("Saved for manual publishing in MUSE." if data=="muse_approved" else "Already rejected.")
            return
        action = re.fullmatch(r"(approve|reject)_(\d+)",data)
        caption = msg.get("caption","")
        header = re.match(r"(?:📰 NEWS|☀️ MORNING) #(\d+)\b",caption)
        keyboard = msg.get("reply_markup",{}).get("inline_keyboard",[])
        if (not action or not header or action[2]!=header[1] or not msg.get("photo")
                or not any(button.get("callback_data")==data for row in keyboard for button in row)):
            answer("This button is no longer active.")
            return
        if mid in self.decided:
            answer("Already reviewed.")
            return

        approve = action[1]=="approve"
        # Address the actual Telegram message. Card numbers restart with each batch.
        copy = clean_copy(caption)
        if "[BUZZ]" in caption and "unconfirmed" not in copy.lower():
            copy = "BUZZ • Unconfirmed\n"+copy
        if approve and not copy:
            answer("Caption unavailable. Please check the original card.")
            return
        status = "✅ Approved for MUSE" if approve else "❌ Rejected"
        code = "muse_approved" if approve else "muse_rejected"
        buttons = [[{"text":status,"callback_data":code}]]
        for row in keyboard:
            links = [b for b in row if b.get("url")]
            if links:
                buttons.append(links)
        fields = dict(chat_id=self.chat,message_id=mid,reply_markup={"inline_keyboard":buttons})
        if approve:
            saved = self.call("editMessageCaption",caption=copy,**fields)
        else:
            saved = self.call("editMessageReplyMarkup",**fields)
        if saved:
            self.decided.add(mid)
            answer("Approved. Copy the caption and post in MUSE." if approve else "Rejected.")
        else:
            answer("Could not save your decision. Please try again.")

    def poll(self, seconds):
        payload = {"timeout":seconds, "allowed_updates":["callback_query","message"]}
        if self.offset is not None:
            payload["offset"]=self.offset
        updates = self.call("getUpdates",**payload)
        if updates is None:
            time.sleep(2)
            return False
        for update in updates:
            if "callback_query" in update:
                self.callback(update["callback_query"])
            msg = update.get("message",{})
            if str(msg.get("chat",{}).get("id"))==self.chat and msg.get("text")=="/status":
                self.call("sendMessage",chat_id=self.chat,text="STAR BOY • Manual MUSE mode. Review status is saved on each Telegram card. Nothing is posted automatically.")
            self.offset = update["update_id"]+1
        return bool(updates)

    def listen(self, seconds, stop=None):
        deadline = time.monotonic()+seconds
        while time.monotonic()<deadline and not (stop and stop.is_set()):
            left = max(1,int(deadline-time.monotonic()))
            self.poll(min(5 if stop else 25,left))
        # Confirm handled updates with Telegram. Never discard pending callbacks.
        if self.offset is not None:
            self.poll(0)


def configured():
    return Reviewer(os.getenv("TELEGRAM_BOT_TOKEN","").strip(),os.getenv("TELEGRAM_CHAT_ID","").strip())


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--seconds",type=int,default=0)
    args=parser.parse_args()
    listener=configured()
    if args.seconds>0:
        listener.listen(args.seconds)
    else:
        # Backstop between live reviews. Confirm consumed updates on the next call.
        for _ in range(5):
            if not listener.poll(0):
                break
