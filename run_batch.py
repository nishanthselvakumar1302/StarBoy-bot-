"""Generate review cards. MUSE alone consumes Telegram callbacks."""

import os
from datetime import datetime
import schedule_guard as guard
import starboy_engine as engine


def run():
    if os.getenv("GITHUB_EVENT_NAME") == "schedule":
        state = engine.load_json(engine.HISTORY_FILE, {})
        current = guard.slot(datetime.now(guard.IST), state if isinstance(state, dict) else {})
        if not current or current != os.getenv("STARBOY_SLOT", current):
            print("No open slot. This batch is stale or was already delivered.")
            return
        os.environ["STARBOY_SLOT"] = current
        # Recovery runs must recognize the same morning window as primary runs.
        os.environ["STARBOY_CRON"] = engine.morning.MORNING_CRON if "T07:" in current else "later"
    else:
        os.environ.pop("STARBOY_SLOT", None)
    engine.main()


if __name__ == "__main__":
    run()
