"""Build a small anonymous ranking profile from the editor's local CSV."""

import csv
import json
from pathlib import Path
import sys
from newsroom import weights


def profile(stream):
    # Include completed Instagram posts only, never Telegram deliveries.
    fields = ("reach", "shares", "saves", "follows")
    result = []
    for row in csv.DictReader(stream):
        if row["published"].strip().lower() != "true":
            continue
        result.append(
            dict(
                post_id=row["post_id"].strip(),
                published=True,
                tag=row["tag"].strip().upper(),
                **{name: int(row[name]) for name in fields},
            )
        )
    return weights(result)


if __name__ == "__main__":
    with Path(sys.argv[1]).open(encoding="utf-8-sig", newline="") as src:
        print(json.dumps({"adjustments": profile(src)}))
