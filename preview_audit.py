"""Check the offline review bundle. Never contact Telegram or publish."""

from collections import Counter
from pathlib import Path
import json
import sys
from PIL import Image
import newsroom


def check(cards):
    if not cards:
        raise ValueError("Empty preview. Check feed health, exclusions and selected desk.")
    seen = set()
    images = set()
    counts = Counter()
    for i, d in enumerate(cards, 1):
        if d["index"] != i or d["status"] != "PENDING" or d["verification_status"] != "REVIEW_REQUIRED":
            raise ValueError(f"Unexpected review state for {i}")
        if newsroom.CONFIG["handle"] not in d["caption"]:
            raise ValueError(f"Missing account on {i}")
        image = Path(d["image_path"])
        if image in images or image.resolve().parent != Path("preview_cards").resolve():
            raise ValueError(f"Unexpected image for {i}")
        images.add(image)
        with Image.open(image) as im:
            if im.size != (1080, 1080) or im.format != "JPEG":
                raise ValueError(f"Invalid JPEG for {i}")
            im.verify()
        counts[d["engine"]] += 1
        if d["engine"] == "MORNING":
            continue
        if not d["source_url"] or not d["original_photo_url"] or d["source_url"] in seen:
            raise ValueError(f"Missing or duplicate source for {i}")
        seen.add(d["source_url"])
        if not d.get("highlight") or d["highlight"] not in d["headline"]:
            raise ValueError(f"Highlight mismatch for {i}")
        if d["tag"] == "BUZZ" and ("unconfirmed" not in d["caption"].lower() or "editor_rank" in d):
            raise ValueError(f"Unlabelled speculation on {i}")
    return counts


if __name__ == "__main__":
    path = Path("preview_cards/review.json")
    if not path.exists():
        sys.exit("No preview bundle. Check exclusions, dates and selected desk.")
    print("Validated drafts", dict(check(json.loads(path.read_text(encoding="utf-8")))))
