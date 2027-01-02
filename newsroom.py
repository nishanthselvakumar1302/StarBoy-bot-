"""Policy and evidence helpers, independent of Telegram and model providers."""

import json
import logging
import os
from pathlib import Path
import re
import tomllib
from collections import defaultdict
from urllib.parse import urljoin

CONFIG = tomllib.loads(Path(__file__).with_name("editorial.toml").read_text())
DOMESTIC = {"IN", "IN-TN"}
SENSITIVE = (
    "election",
    "voting",
    "polls",
    "minister",
    "assembly",
    "advisory",
    "warning",
    "evacuation",
    "medical",
    "deadline",
    "court",
    "budget",
)


def srcset(attrs):
    sizes = []
    for value in (attrs.get("data-srcset"), attrs.get("srcset")):
        for candidate in (value or "").split(","):
            parts = candidate.split()
            if len(parts) == 2 and re.fullmatch(r"\d{2,4}w", parts[1]):
                sizes.append((int(parts[1][:-1]), parts[0]))
    return [url for width, url in sorted(sizes, reverse=True) if 400 <= width <= 3000][:2]


def rss_images(entry, base):
    media = [
        m
        for k in ("media_content", "media_thumbnail")
        for m in entry.get(k, [])
        if m.get("medium", "image") == "image" and m.get("type", "image/").startswith("image/")
    ]
    media.sort(
        key=lambda m: int(str(m.get("width") or 0)) if str(m.get("width")).isdigit() else 0, reverse=True
    )
    urls = [m.get("url") for m in media]
    urls.extend(m.get("href") for m in entry.get("links", []) if m.get("type", "").startswith("image/"))
    return list(dict.fromkeys(urljoin(base, u) for u in urls if u))[:6]


def supported(text, item):
    evidence = item["title"] + " " + (item.get("body") or "")[:1800]

    def facts(value):
        value = re.sub(r"(?<=\d),(?=\d)", "", value.lower())
        value = re.sub(r"\brs\.?\s*(?=\d)", "₹", value)
        return {
            re.sub(r"\s+", "", x)
            for x in re.findall(
                r"[₹$€]?\s*\d+(?:\.\d+)?(?:\s*(?:%|crores?\b|lakhs?\b|million\b|billion\b|km\b|am\b|pm\b))?",
                value,
            )
        }

    if not facts(text) <= facts(evidence):
        return False
    if re.search(r"https?://|www\.|@[\w.]|t\.me/", text, re.I):
        return False
    for word in (
        "confirmed",
        "official",
        "breaking",
        "exclusive",
        "guaranteed",
        "viral",
        "record-breaking",
    ):
        if re.search(r"\b" + word + r"\b", text, re.I) and not re.search(
            r"\b" + word + r"\b", evidence, re.I
        ):
            return False
    return True


def weights(rows):
    """Only aggregated, published post insights. Shrink small samples towards zero."""
    samples = defaultdict(list)
    seen = set()
    if not isinstance(rows, list):
        raise ValueError("Expected metrics list")
    for r in rows:
        if not isinstance(r, dict) or r.get("published") is not True:
            continue
        key = r.get("post_id")
        values = [r.get(k) for k in ("reach", "shares", "saves", "follows")]
        if (
            not isinstance(key, str)
            or not key
            or key in seen
            or not isinstance(r.get("tag"), str)
            or not all(type(n) is int and n >= 0 for n in values)
        ):
            continue
        reach, shares, saves, follows = values
        if reach < 100 or max(shares, saves, follows) > reach:
            continue
        seen.add(key)
        samples[r["tag"]].append(min(0.3, (shares + saves + 2 * follows) / reach))
    total = sum(map(len, samples.values()))
    if total < 6:
        return {}
    avg = sum(map(sum, samples.values())) / total
    return {
        tag: max(-4, min(4, round(120 * (sum(v) - len(v) * avg) / (len(v) + 5))))
        for tag, v in samples.items()
        if len(v) >= 3
    }


def load_feedback():
    try:
        data = json.loads(os.getenv("STARBOY_INSIGHTS") or "[]")
        if isinstance(data, dict) and isinstance(data.get("adjustments"), dict):
            return {
                tag: delta
                for tag, delta in data["adjustments"].items()
                if type(delta) is int and -4 <= delta <= 4 and tag != "BUZZ"
            }
        return weights(data)
    except (ValueError, TypeError):
        logging.warning("Ignoring invalid insights. No ranking adjustment.")
        return {}


def meme_seed(title):
    """Private creative prompts for the human editor, never a post."""
    if re.search(
        r"\b(warning|death|disaster|politics|injury|emergency|accident|flood|victim|hospital|court|cancelled|strike)\b",
        title,
        re.I,
    ):
        return ""
    for words, line in [
        (
            "metro|commute|traffic",
            "POV: Group-la ‘almost there’ nu sollitu ippo dhaan metro card theduren.",
        ),
        (
            "trailer|teaser|first look",
            "Trailer paakka vandhen. Friends group-la frame-by-frame analysis nadakkudhu.",
        ),
        ("ott|streaming", "Weekend watchlist ready. Padam choose pannave weekend mudinjiduchu."),
        ("ipl|csk|cricket", "One over mattum paakalam nu TV on pannina naan, presentation varaikkum…"),
    ]:
        if re.search(r"\b(" + words + r")\b", title, re.I):
            return line
    return ""


def display_title(title):
    """Use a complete leading clause. Never cut by character count or remove caveats."""
    title = re.sub(r"\s*\|\s*(?:India|Technology|Cricket|World|Tamil Cinema) News$", "", title, flags=re.I)
    title = re.sub(r"[.]\s*(?:Watch|See pictures|Read more)$", "", title, flags=re.I)
    if len(title) <= 102:
        return title
    parts = re.split(r";\s+|[.]\s+(?=[A-Z])", title, maxsplit=1)
    if (
        len(parts) == 2
        and 32 <= len(parts[0]) <= 102
        and not re.search(
            r"\b(?:not|but|if|unless|denies|except|alleged|reportedly|may|could|likely|says|claims|until|from|only|according|clarifies|amid|after)\b",
            parts[1],
            re.I,
        )
    ):
        return parts[0]
    return title


def prompt_for(title, tag):
    options = [
        (r"metro|commute|train|traffic", "Which route do you take?"),
        (r"first look|poster", "First look paathadhum enna thonuchu?"),
        (r"ott|streaming", "Weekend watchlist-la idhu irukka?"),
        (r"trailer|teaser", "Which scene caught your eye?"),
        (r"release date|theatres", "First day or first weekend?"),
        (r"squad|playing xi", "Who would make your starting XI?"),
        (r"privacy|tracking|data sharing", "Which app permission did you last switch off?"),
    ]
    if tag in ("PUBLIC ALERT", "WORLD NEWS", "BUZZ"):
        return ""
    return next((q for regex, q in options if re.search(r"\b(?:" + regex + r")\b", title, re.I)), "")
