"""Keep Telegram responsive while generating cards, then persist the batch promptly."""
import os
import threading
from concurrent.futures import ThreadPoolExecutor

import starboy_engine as engine
from telegram_listener import configured


def run():
    if engine.DRY_RUN:
        engine.main()
        return
    stop = threading.Event()
    with ThreadPoolExecutor(max_workers=1) as pool:
        watcher = pool.submit(configured().listen, 3600, stop)
        try:
            cards = engine.main() or []
            if cards and os.getenv("GITHUB_OUTPUT"):
                with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as output:
                    print("review=true",file=output)
        finally:
            stop.set()
            try:
                watcher.result()
            except RuntimeError as error:
                print(f"::warning::{error}")


if __name__=="__main__":
    run()
