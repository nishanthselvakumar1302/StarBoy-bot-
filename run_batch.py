"""Generate cards and send Telegram review messages.

Telegram Approve/Reject taps are intentionally NOT consumed here.
Kurama (Muse) reads callback_query updates via Bot API getUpdates
when the user says "Arise", so this bot must never poll getUpdates.
"""
import os

import starboy_engine as engine


def run():
    cards = engine.main() or []
    if cards and os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            print("review=true", file=output)


if __name__ == "__main__":
    run()
