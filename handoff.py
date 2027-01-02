"""Private Telegram handoff. No approval log, uploads or publishing outside this chat."""
from pathlib import Path
from threading import Lock
import json
import re
import subprocess

_lock = Lock()
_sent = {}


def remember(draft):
    """Retain newly delivered drafts until the batch is written to disk."""
    mid = draft.get("telegram_message_id")
    if mid:
        with _lock:
            _sent[mid] = dict(draft)


def find_card(mid):
    """Numbers reset every batch. Match only by Telegram message ID."""
    with _lock:
        draft = _sent.get(mid)
    if draft:
        return draft
    try:
        current = json.loads(Path("pending_batch.json").read_text(encoding="utf-8"))
        for draft in current:
            if draft.get("telegram_message_id") == mid:
                return draft
    except (OSError, ValueError, AttributeError):
        pass
    # Previous batches live in Git. Read only this file and never write chat state.
    try:
        revisions = subprocess.check_output(
            ["git","log","-20","--format=%H","--","pending_batch.json"],
            timeout=3,stderr=subprocess.DEVNULL,text=True).splitlines()
        for sha in revisions:
            if not re.fullmatch("[0-9a-f]{40}",sha):
                continue
            raw = subprocess.check_output(["git","show",sha+":pending_batch.json"],
                                           stderr=subprocess.DEVNULL,timeout=2)
            for draft in json.loads(raw):
                if draft.get("telegram_message_id")==mid:
                    return draft
    except (OSError,ValueError,AttributeError,subprocess.SubprocessError):
        pass
    return None


def image_file(draft):
    if draft:
        path = draft.get("image_path","")
        if re.fullmatch(r"output_cards/starboy_[0-9]{8}_[0-9]{6}_card_[0-9]+\.jpg",path):
            picture = Path(path)
            if picture.is_file() and not picture.is_symlink() and not picture.parent.is_symlink():
                return picture
    return None
