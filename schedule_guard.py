"""Catch up a missed editorial slot. Called after checking out latest main under the workflow lock."""

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path

from newsroom import CONFIG

IST = timezone(timedelta(hours=5, minutes=30))


def slot(now, history):
    local = now.astimezone(IST)
    for hour in reversed(CONFIG["slots"]):
        when = local.replace(hour=hour, minute=0, second=0, microsecond=0)
        if timedelta(0) <= local - when < timedelta(minutes=CONFIG["grace_minutes"]):
            key = when.isoformat(timespec="minutes")
            if history.get("slot_started") != key:
                return key
            return ""
    return ""


def gate():
    key = ""
    scheduled = os.getenv("GITHUB_EVENT_NAME") == "schedule"
    if scheduled:
        path = Path("history.json")
        history = json.loads(path.read_text()) if path.exists() else {}
        key = slot(datetime.now(IST), history if isinstance(history, dict) else {})
    active = bool(key) or not scheduled
    print(f"Scheduled={scheduled} slot={key or '-'} run={active}")
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print(f"active={str(active).lower()}", file=out)
        print(f"slot={key}", file=out)


if __name__ == "__main__":
    gate()
