import os
import re
import math
import html
import json
import time
import calendar
import textwrap
from io import BytesIO
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import urljoin

import feedparser
import requests
from PIL import Image, ImageDraw, ImageFont, ImageEnhance, ImageStat

# ==============================================================================
# CONFIGURATION & SECRETS (v11: PHOTO-FIRST REAL-TIME TREND ALGORITHM)
# ==============================================================================
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()

HISTORY_FILE = "history.json"
PENDING_FILE = "pending_batch.json"
OUTPUT_DIR = "output_cards"
os.makedirs(OUTPUT_DIR, exist_ok=True)

# Strict freshness window — only genuinely current news
MAX_ARTICLE_AGE_HOURS = 18

CARD_WIDTH = 1080
CARD_HEIGHT = 1080

PREFERRED_GROQ_MODELS = [
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
]

# Live India search spike radar (used strictly to score & boost real-time trends)
GOOGLE_TRENDS_INDIA_RSS = "https://trends.google.com/trending/rss?geo=IN"

# Blocks evergreen profile pages, old archives, and dry bureaucratic filler
JUNK_OR_EVERGREEN_PATTERNS = [
    "auction price", "points table", "schedule 20", "dream11", "fantasy tips",
    "horoscope", "panchang", "gold rate", "silver rate", "petrol price",
    "diesel price", "tender", "e-tender", "corrigendum", "gazette",
    "review meeting held", "grievance day", "awareness camp", "memorandum submitted",
    "weekly discussion", "megathread", "daily discussion", "mod post",
    "cricbuzz.com/profiles", "/cricket-schedule/", "/live-cricket-scores/",
]

# Reject any headline mentioning an outdated year (kills "IPL 2017", etc.)
OLD_YEAR_REGEX = re.compile(r"\b(201[0-9]|202[0-5])\b")

TREND_BOOST_KEYWORDS = {
    "rajinikanth", "thalaivar", "kamal", "kamalhaasan", "vijay", "thalapathy",
    "ajith", "suriya", "dhanush", "sivakarthikeyan", "simbu", "str", "karthi",
    "vikram", "vijay sethupathi", "anirudh", "yuvan", "ar rahman", "gv prakash",
    "lokesh", "nelson", "atlee", "vetrimaaran", "nayanthara", "trisha",
    "samantha", "sai pallavi", "teaser", "trailer", "first look", "glimpse",
    "poster", "audio launch", "cameo", "box office", "release date",
    "tvk", "stalin", "dmk", "udhayanidhi", "edappadi", "admk", "aiadmk",
    "seeman", "ntk", "annamalai", "chennai", "tamil nadu", "coimbatore",
    "madurai", "vandalur", "holiday", "rain", "cyclone", "school", "college",
    "dhoni", "csk", "ruturaj", "sanju samson", "kohli", "rohit", "shubman",
    "ishan kishan", "shreyas", "bumrah", "hardik", "ipl", "chepauk", "ind vs",
    "isro", "openai", "gemini", "apple", "whatsapp", "telegram", "youtube",
}

# Key public figures capped at MAX 1 card per batch so one topic never floods your feed
ENTITY_CAP_KEYS = [
    "rajinikanth", "vijay", "ajith", "kamal", "suriya", "dhanush", "sivakarthikeyan",
    "stalin", "udhayanidhi", "edappadi", "seeman", "annamalai", "modi",
    "dhoni", "kohli", "rohit", "sanju samson", "shubman", "ishan kishan",
]

# DIRECT PUBLISHER FEEDS ONLY (No news.google.com redirects -> 100% real article photos & dates)
CATEGORY_CONFIG = {
    "CINEMA": {
        "label": "Kollywood & South Cinema",
        "max_cards": 4,
        "rss": [
            "https://www.cinemaexpress.com/feed",
            "https://www.behindwoods.com/rss/tamil-movies-cinema-news.xml",
            "https://www.indiaglitz.com/tamil/rss/news.xml",
            "https://www.galatta.com/rss/tamil-cinema-news.xml",
            "https://www.pinkvilla.com/rss/south.xml",
            "https://www.123telugu.com/feed",
            "https://indianexpress.com/section/entertainment/tamil/feed/",
            "https://www.hindustantimes.com/feeds/rss/entertainment/rssfeed.xml",
            "https://www.youtube.com/feeds/videos.xml?channel_id=UCn4rEMqKtwBQ6-oEwbd4PcA",
            "https://www.youtube.com/feeds/videos.xml?channel_id=UC4zWG9LccdWGUlF77LZ8toA",
            "https://www.youtube.com/feeds/videos.xml?channel_id=UCBnxEdpoZhmSCGU1Qz_2cQA",
        ],
        "reddit": ["kollywood"],
        "default_tag": "CINEMA UPDATE",
        "allowed_tags": ["CINEMA UPDATE", "CINEMA BUZZ"],
        "hashtags": "#Kollywood #TamilCinema #CinemaUpdate #StarBoyNews #Chennai",
    },
    "TAMIL_NADU": {
        "label": "Tamil Nadu Politics & City",
        "max_cards": 4,
        "rss": [
            "https://www.thehindu.com/news/national/tamil-nadu/feeder/default.rss",
            "https://www.thehindu.com/news/cities/chennai/feeder/default.rss",
            "https://timesofindia.indiatimes.com/rssfeeds/2950623.cms",
            "https://indianexpress.com/section/cities/chennai/feed/",
            "https://www.hindustantimes.com/feeds/rss/trending/rssfeed.xml",
        ],
        "reddit": ["TamilNadu", "Chennai"],
        "default_tag": "TAMIL NADU",
        "allowed_tags": ["TN POLITICS", "TAMIL NADU", "TN POLITICAL BUZZ"],
        "hashtags": "#TamilNadu #Chennai #TNNews #StarBoyNews #TNPolitics",
    },
    "SPORTS": {
        "label": "Cricket & Sports",
        "max_cards": 2,
        "rss": [
            "https://www.espncricinfo.com/rss/content/story/feeds/0.xml",
            "https://www.thehindu.com/sport/cricket/feeder/default.rss",
            "https://www.hindustantimes.com/feeds/rss/sports/rssfeed.xml",
        ],
        "reddit": ["Cricket", "csk"],
        "default_tag": "SPORTS UPDATE",
        "allowed_tags": ["SPORTS UPDATE", "SPORTS BUZZ"],
        "hashtags": "#Cricket #CSK #TeamIndia #SportsUpdate #StarBoyNews",
    },
    "INDIA_WORLD": {
        "label": "Viral India, World & Tech",
        "max_cards": 2,
        "rss": [
            "https://www.indiatoday.in/rss/1206578",
            "https://www.hindustantimes.com/feeds/rss/technology/rssfeed.xml",
            "https://www.thehindu.com/sci-tech/technology/feeder/default.rss",
            "https://feeds.bbci.co.uk/news/world/rss.xml",
        ],
        "reddit": ["india"],
        "default_tag": "BREAKING NEWS",
        "allowed_tags": ["BREAKING NEWS", "TECH & FUTURE", "GOOD NEWS", "WORLD BUZZ"],
        "hashtags": "#BreakingNews #IndiaNews #TechNews #StarBoyNews #TrendingNow",
    },
}

THEME_PALETTES = {
    "CINEMA UPDATE": {"accent": (255, 214, 0), "badge_text": (15, 23, 42)},
    "CINEMA BUZZ": {"accent": (255, 179, 0), "badge_text": (15, 23, 42)},
    "TN POLITICS": {"accent": (255, 214, 0), "badge_text": (15, 23, 42)},
    "TN POLITICAL BUZZ": {"accent": (255, 179, 0), "badge_text": (15, 23, 42)},
    "TAMIL NADU": {"accent": (255, 214, 0), "badge_text": (15, 23, 42)},
    "SPORTS UPDATE": {"accent": (34, 197, 94), "badge_text": (15, 23, 42)},
    "SPORTS BUZZ": {"accent": (250, 204, 21), "badge_text": (15, 23, 42)},
    "BREAKING NEWS": {"accent": (239, 68, 68), "badge_text": (255, 255, 255)},
    "WORLD BUZZ": {"accent": (245, 158, 11), "badge_text": (15, 23, 42)},
    "TECH & FUTURE": {"accent": (56, 189, 248), "badge_text": (15, 23, 42)},
    "GOOD NEWS": {"accent": (56, 189, 248), "badge_text": (15, 23, 42)},
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.google.com/",
}

REDDIT_HEADERS = {
    "User-Agent": "linux:starboy-news-engine:v11.0 (by /u/starboy_tn_media)",
    "Accept": "application/json",
}

BAD_IMAGE_KEYWORDS = [
    "logo", "default", "placeholder", "icon", "avatar", "sprite",
    "brand", "favicon", "1x1", "pixel", "banner-ad", "gstatic",
    "redditstatic", "redditmedia.com/avatars", "styles.redditmedia",
    "th-online", "thehindu.com/theme", "static/theme", "no-image",
    "fallback", "default-img", "share-default", "social-default",
    "lh3.googleusercontent.com",
]

STOP_WORDS = {
    "with", "from", "that", "this", "after", "over", "into", "says", "will",
    "have", "news", "video", "official", "tamil", "nadu", "india", "today",
    "latest", "update", "watch", "here", "what", "when", "where", "about",
    "their", "been", "were", "more", "than", "first", "just", "report",
}


# ==============================================================================
# HISTORY & STRICT FRESHNESS HELPERS
# ==============================================================================
def load_history() -> set:
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    return set(data)
        except Exception:
            pass
    return set()


def save_history(seen_links: set) -> None:
    trimmed = list(seen_links)[-1000:]
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(trimmed, f, indent=2, ensure_ascii=False)


def get_strict_entry_age_hours(entry) -> float | None:
    """Returns exact age in hours, or None if no valid timestamp exists (strictly drops undated archives)."""
    published_struct = getattr(entry, "published_parsed", None) or getattr(entry, "updated_parsed", None)
    if not published_struct:
        return None
    try:
        pub_ts = calendar.timegm(published_struct)
        now_ts = datetime.now(timezone.utc).timestamp()
        age_hours = (now_ts - pub_ts) / 3600.0
        # Reject future-dated glitches (>2h ahead) or stale items
        if age_hours < -2.0 or age_hours > MAX_ARTICLE_AGE_HOURS:
            return None
        return max(0.0, age_hours)
    except Exception:
        return None


def extract_rss_entry_image(entry, base_url: str) -> str:
    if "youtube.com/watch" in base_url:
        vid_match = re.search(r"v=([A-Za-z0-9_-]{11})", base_url)
        if vid_match:
            return f"https://i.ytimg.com/vi/{vid_match.group(1)}/maxresdefault.jpg"

    for media in getattr(entry, "media_content", []) or []:
        u = media.get("url", "").strip()
        if u:
            return urljoin(base_url, u)
    for thumb in getattr(entry, "media_thumbnail", []) or []:
        u = thumb.get("url", "").strip()
        if u:
            return urljoin(base_url, u)
    for enc in getattr(entry, "enclosures", []) or []:
        if "image" in enc.get("type", "").lower() or enc.get("href", "").lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
            u = enc.get("href", "").strip()
            if u:
                return urljoin(base_url, u)
    raw_html = getattr(entry, "summary", "") or ""
    if getattr(entry, "content", None):
        raw_html += " " + (entry.content[0].get("value", "") or "")
    img_match = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', raw_html, re.IGNORECASE)
    if img_match:
        return urljoin(base_url, img_match.group(1).strip())
    return ""


def tokenize_title(text: str) -> set[str]:
    return set(re.findall(r"\b[a-z]{4,}\b", text.lower())) - STOP_WORDS


# ==============================================================================
# STAGE 1: LIVE GOOGLE TRENDS INDIA RADAR + DIRECT PARALLEL FETCH
# ==============================================================================
def fetch_live_google_trends_tokens() -> set[str]:
    """Fetches real-time spiking search keywords across India right now."""
    trend_tokens: set[str] = set()
    try:
        resp = requests.get(GOOGLE_TRENDS_INDIA_RSS, headers=HEADERS, timeout=7)
        if resp.status_code == 200:
            feed = feedparser.parse(resp.content)
            for entry in feed.entries[:30]:
                t = html.unescape(getattr(entry, "title", ""))
                trend_tokens.update(tokenize_title(t))
        print(f"📡 Live Google Trends India Radar loaded {len(trend_tokens)} spiking keywords.")
    except Exception as e:
        print(f"⚠️ Trends radar skipped: {e}")
    return trend_tokens


def _fetch_single_rss(url: str) -> list[dict]:
    results = []
    try:
        resp = requests.get(url, headers=HEADERS, timeout=7)
        feed = feedparser.parse(resp.content)
        for entry in feed.entries[:18]:
            age_hours = get_strict_entry_age_hours(entry)
            if age_hours is None:
                continue

            link = getattr(entry, "link", "").strip()
            title = html.unescape(getattr(entry, "title", "")).strip()
            if not link or not title or "news.google.com" in link:
                continue

            title_lower = title.lower()
            link_lower = link.lower()
            if OLD_YEAR_REGEX.search(title):
                continue
            if any(p in title_lower or p in link_lower for p in JUNK_OR_EVERGREEN_PATTERNS):
                continue

            if "youtube.com" in link_lower and not any(
                k in title_lower for k in ["teaser", "trailer", "first look", "glimpse", "promo", "official", "song", "lyrical", "speech"]
            ):
                continue

            raw_summary = re.sub(r"<[^>]+>", " ", getattr(entry, "summary", ""))
            clean_summary = re.sub(r"\s+", " ", html.unescape(raw_summary)).strip()

            results.append({
                "title": title[:150],
                "summary": clean_summary[:140],
                "link": link,
                "age_hours": age_hours,
                "base_engagement": 22.0 if "youtube.com" in link_lower else 14.0,
                "rss_img": extract_rss_entry_image(entry, link),
            })
    except Exception:
        pass
    return results


def _fetch_single_subreddit(sub: str, limit: int = 6) -> list[dict]:
    items = []
    now_ts = datetime.now(timezone.utc).timestamp()
    url = f"https://www.reddit.com/r/{sub}/hot.json?limit=25"
    try:
        resp = requests.get(url, headers=REDDIT_HEADERS, timeout=7)
        if resp.status_code != 200:
            return []
        children = resp.json().get("data", {}).get("children", [])
        for child in children:
            post = child.get("data", {})
            if post.get("stickied") or post.get("over_18"):
                continue
            created_utc = post.get("created_utc", 0)
            if not created_utc:
                continue
            age_hours = (now_ts - created_utc) / 3600.0
            if age_hours < 0 or age_hours > MAX_ARTICLE_AGE_HOURS:
                continue

            upvotes = post.get("score", 0)
            comments = post.get("num_comments", 0)
            if upvotes < 30 and comments < 10:
                continue

            title = html.unescape(post.get("title", "")).strip()
            permalink = f"https://www.reddit.com{post.get('permalink', '')}".strip()
            if not title or not permalink or OLD_YEAR_REGEX.search(title):
                continue
            if any(p in title.lower() for p in JUNK_OR_EVERGREEN_PATTERNS):
                continue

            # Only accept Reddit posts that actually have a real embedded photo
            raw_img_url = ""
            preview_images = post.get("preview", {}).get("images", [])
            if preview_images:
                raw_img_url = html.unescape(preview_images[0].get("source", {}).get("url", ""))
            if not raw_img_url.startswith("http"):
                continue

            engagement_points = min(220.0, (upvotes * 0.45) + (comments * 1.6))
            items.append({
                "title": title[:150],
                "summary": f"Buzzing on r/{sub} ({upvotes} upvotes, {comments} comments).",
                "link": permalink,
                "age_hours": age_hours,
                "base_engagement": engagement_points,
                "rss_img": raw_img_url,
            })
    except Exception:
        pass

    items.sort(key=lambda x: x["base_engagement"], reverse=True)
    return items[:limit]


# ==============================================================================
# STAGE 2 & 3: VELOCITY SCORING + EVENT CLUSTERING (ZERO DUPLICATE STORIES)
# ==============================================================================
def score_item_velocity(item: dict, cross_source_tokens: Counter, live_trends: set[str]) -> float:
    title_lower = item["title"].lower()
    tokens = tokenize_title(item["title"])

    # 1. Exponential recency decay (stories < 6h old score dramatically higher)
    recency_score = 100.0 * math.exp(-item["age_hours"] / 7.0)

    # 2. Live Google Trends India search spike boost
    trend_hits = len(tokens & live_trends)
    trends_boost = 55.0 * min(3, trend_hits)

    # 3. Cross-publisher consensus (multiple outlets reporting the same breaking story)
    consensus_boost = sum(28.0 for w in tokens if cross_source_tokens[w] >= 2)

    # 4. Domain & quote engagement boost
    kw_boost = sum(22.0 for kw in TREND_BOOST_KEYWORDS if kw in title_lower)
    quote_boost = 24.0 if any(q in title_lower for q in ["'", "\"", "says", "reveals", "confirms", "slams", "warns"]) else 0.0

    return round(recency_score + trends_boost + consensus_boost + kw_boost + quote_boost + item["base_engagement"], 1)


def is_same_event(title_a: str, title_b: str) -> bool:
    """Jaccard token overlap check to block duplicate stories from different portals."""
    tok_a = tokenize_title(title_a)
    tok_b = tokenize_title(title_b)
    if not tok_a or not tok_b:
        return False
    inter = len(tok_a & tok_b)
    union = len(tok_a | tok_b)
    return (inter / union) >= 0.34 or inter >= 3


def cluster_and_dedupe_candidates(ranked_items: list[dict], max_keep: int) -> list[dict]:
    selected = []
    entity_counts: Counter = Counter()

    for item in ranked_items:
        title_lower = item["title"].lower()

        # Skip if same story already picked
        if any(is_same_event(item["title"], prev["title"]) for prev in selected):
            continue

        # Cap repeated coverage of the same celebrity/politician in a single batch
        matched_entities = [ent for ent in ENTITY_CAP_KEYS if re.search(rf"\b{re.escape(ent)}\b", title_lower)]
        if any(entity_counts[ent] >= 1 for ent in matched_entities):
            continue

        selected.append(item)
        for ent in matched_entities:
            entity_counts[ent] += 1

        if len(selected) >= max_keep:
            break
    return selected


# ==============================================================================
# STAGE 4: STRICT ARTICLE-PHOTO-ONLY VERIFICATION (ZERO WIKIPEDIA / ZERO AI)
# ==============================================================================
def is_valid_image_url(url: str) -> bool:
    if not url or not url.startswith("http"):
        return False
    lower = url.lower()
    if lower.endswith((".svg", ".gif", ".ico")):
        return False
    return not any(bad in lower for bad in BAD_IMAGE_KEYWORDS)


def is_blank_or_monochrome_graphic(img: Image.Image) -> bool:
    """Rejects flat greyscale crests, logos, and washed-out publisher placeholders."""
    hsv = img.convert("HSV")
    s_channel = list(hsv.getdata(1))
    avg_saturation = sum(s_channel) / max(1, len(s_channel))

    l_channel = list(img.convert("L").getdata())
    near_white_ratio = sum(1 for px in l_channel if px > 225) / max(1, len(l_channel))
    near_black_ratio = sum(1 for px in l_channel if px < 18) / max(1, len(l_channel))

    if avg_saturation < 14.0 and near_white_ratio > 0.50:
        return True
    if near_white_ratio > 0.85 or near_black_ratio > 0.88:
        return True
    return False


def compute_image_ahash(img: Image.Image) -> str:
    """Fast 64-bit perceptual hash to guarantee zero duplicate photos in a batch."""
    small = img.convert("L").resize((8, 8), Image.Resampling.BILINEAR)
    pixels = list(small.getdata())
    avg = sum(pixels) / 64.0
    return "".join("1" if p > avg else "0" for p in pixels)


def download_verified_article_image(img_url: str, min_w: int = 480, min_h: int = 300) -> Image.Image | None:
    if not is_valid_image_url(img_url):
        return None
    try:
        resp = requests.get(img_url, headers=HEADERS, timeout=8)
        if resp.status_code == 200 and "image" in resp.headers.get("Content-Type", "").lower():
            img = Image.open(BytesIO(resp.content)).convert("RGB")
            if img.width >= min_w and img.height >= min_h:
                aspect = img.width / img.height
                # Reject ultra-thin ad strips or tall vertical banners
                if 0.65 <= aspect <= 2.4 and not is_blank_or_monochrome_graphic(img):
                    return img
    except Exception:
        pass
    return None


def fetch_exact_article_photo(item: dict) -> Image.Image | None:
    """ONLY accepts a verified, high-res photo from the exact article itself. Zero Wikipedia/AI fallbacks."""
    rss_img = item.get("rss_img", "").strip()
    if rss_img:
        img = download_verified_article_image(rss_img)
        if img is None and "maxresdefault.jpg" in rss_img:
            img = download_verified_article_image(rss_img.replace("maxresdefault.jpg", "hqdefault.jpg"))
        if img is not None:
            return img

    article_url = item["link"]
    if "reddit.com" in article_url or "youtube.com" in article_url:
        return None

    try:
        resp = requests.get(article_url, headers=HEADERS, timeout=8, allow_redirects=True)
        if resp.status_code != 200:
            return None
        final_url = resp.url
        html_text = resp.text

        patterns = [
            r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
            r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)["\']',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']twitter:image["\']',
            r'"image"\s*:\s*\{\s*"@type"\s*:\s*"ImageObject"\s*,\s*"url"\s*:\s*"(https?://[^"]+)"',
        ]
        for pat in patterns:
            for match in re.findall(pat, html_text, re.IGNORECASE):
                candidate_url = urljoin(final_url, match.strip())
                img = download_verified_article_image(candidate_url)
                if img is not None:
                    return img
    except Exception:
        pass
    return None


def discover_photo_verified_stories(seen_links: set) -> tuple[list[dict], dict[str, Image.Image]]:
    """
    Runs the full Photo-First Trend Pipeline:
    1. Fetch live Google Trends India radar + all direct RSS/Reddit feeds in parallel
    2. Score by exponential recency + live search spikes + cross-source consensus
    3. Cluster & remove duplicate events / repeated celebrity topics
    4. Download & verify exact article photos in parallel (discard any story without a real photo!)
    """
    live_trends = fetch_live_google_trends_tokens()
    print("⚡ Scanning direct publisher RSS, YouTube & Reddit feeds in parallel...")

    tasks = []
    with ThreadPoolExecutor(max_workers=14) as executor:
        for cat_key, cfg in CATEGORY_CONFIG.items():
            for rss_url in cfg["rss"]:
                tasks.append((cat_key, executor.submit(_fetch_single_rss, rss_url)))
            for sub in cfg["reddit"]:
                tasks.append((cat_key, executor.submit(_fetch_single_subreddit, sub, 6)))

    grouped_raw: dict[str, list] = {k: [] for k in CATEGORY_CONFIG}
    seen_batch_links = set(seen_links)
    all_titles_tokens: Counter = Counter()

    for cat_key, future in tasks:
        for item in future.result():
            link = item["link"]
            if link in seen_batch_links:
                continue
            seen_batch_links.add(link)
            item["category"] = cat_key
            grouped_raw[cat_key].append(item)
            for w in tokenize_title(item["title"]):
                all_titles_tokens[w] += 1

    # Rank & cluster top 2.5x candidates per category so photo-skipping still fills every slot
    photo_check_pool: list[dict] = []
    for cat_key, raw_items in grouped_raw.items():
        for it in raw_items:
            it["trend_score"] = score_item_velocity(it, all_titles_tokens, live_trends)
        raw_items.sort(key=lambda x: x["trend_score"], reverse=True)
        clustered = cluster_and_dedupe_candidates(raw_items, max_keep=CATEGORY_CONFIG[cat_key]["max_cards"] * 3)
        photo_check_pool.extend(clustered)

    if not photo_check_pool:
        return [], {}

    print(f"🖼️ Pre-verifying exact article photos for {len(photo_check_pool)} top fresh stories...")
    with ThreadPoolExecutor(max_workers=10) as img_exec:
        fetched_photos = list(img_exec.map(fetch_exact_article_photo, photo_check_pool))

    verified_stories: list[dict] = []
    photo_map: dict[str, Image.Image] = {}
    used_hashes: set[str] = set()
    cat_counts: Counter = Counter()
    global_selected_titles: list[str] = []

    for item, img in zip(photo_check_pool, fetched_photos):
        if img is None:
            continue
        cat_key = item["category"]
        if cat_counts[cat_key] >= CATEGORY_CONFIG[cat_key]["max_cards"]:
            continue
        if any(is_same_event(item["title"], prev_t) for prev_t in global_selected_titles):
            continue

        img_hash = compute_image_ahash(img)
        if img_hash in used_hashes:
            continue

        used_hashes.add(img_hash)
        cat_counts[cat_key] += 1
        global_selected_titles.append(item["title"])
        photo_map[item["link"]] = img
        verified_stories.append({
            "category": cat_key,
            "title": item["title"],
            "summary": item["summary"],
            "link": item["link"],
            "age_hours": round(item["age_hours"], 1),
        })

    print(f"✅ {len(verified_stories)} fresh, photo-verified, deduplicated stories ready for editorial rewrite.")
    return verified_stories, photo_map


# ==============================================================================
# STAGE 5: COMPACT GROQ REWRITER + CLEAN FALLBACK
# ==============================================================================
def build_rewrite_prompt(verified_stories: list[dict]) -> str:
    return f"""You are Head Editor for @_.star._.boy.___ (a viral Tamil Nadu, Kollywood & Cricket Instagram magazine).
Rewrite ALL {len(verified_stories)} photo-verified breaking stories below into punchy magazine cards and return ONLY valid JSON: {{"drafts": [...]}}.

RULES:
1. Keep every story's exact `source_link` and `category` from the input.
2. `ribbon_tag` MUST be from the category's allowed tags:
   - CINEMA: "CINEMA UPDATE" (verified) or "CINEMA BUZZ" (reddit.com only)
   - TAMIL_NADU: "TN POLITICS", "TAMIL NADU" (verified), or "TN POLITICAL BUZZ" (reddit.com only)
   - SPORTS: "SPORTS UPDATE" (verified) or "SPORTS BUZZ" (reddit.com only)
   - INDIA_WORLD: "BREAKING NEWS", "TECH & FUTURE", "GOOD NEWS" (verified), or "WORLD BUZZ" (reddit.com only)
3. `headline`: Crisp uppercase 6-11 words. NEVER include publisher names (like "- The Hindu" or "- Times of India"). If it's a star quote, use `"QUOTE" - SPEAKER`.
4. `caption`: 2 energetic hook sentences grounded strictly in the facts + 1 natural fan debate question + `"Follow @_.star._.boy.___ for instant TN & Cinema alerts ⚡"` + 5 relevant hashtags including #StarBoyNews.
5. Never invent facts. Translate any non-English title cleanly into punchy English.

STORIES:
{json.dumps(verified_stories, ensure_ascii=False)}

JSON FORMAT:
{{"drafts": [{{"category": "CINEMA", "source_link": "https://...", "ribbon_tag": "CINEMA UPDATE", "headline": "UPPERCASE HEADLINE", "caption": "2 hook sentences + question + CTA + #hashtags"}}]}}"""


def parse_drafts_json(raw_text: str) -> list:
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", raw_text, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"^```json\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
    match = re.search(r"\{[\s\S]*\}", cleaned)
    if match:
        cleaned = match.group(0)
    parsed = json.loads(cleaned)
    if isinstance(parsed, dict) and isinstance(parsed.get("drafts"), list):
        return parsed["drafts"]
    if isinstance(parsed, list):
        return parsed
    return []


def clean_publisher_suffix(title: str) -> str:
    return re.sub(
        r"\s*[\|\-–—]\s*(The Hindu|Cinema Express|Behindwoods|IndiaGlitz|Galatta|ESPNcricinfo|BBC News|Times of India|The Times of India|Hindustan Times|Indian Express|India Today|Pinkvilla|123telugu|News18|Cricbuzz).*$",
        "",
        title,
        flags=re.IGNORECASE,
    ).strip()


def sanitize_drafts(drafts: list, valid_links: dict[str, dict]) -> list:
    fixed = []
    seen = set()
    for d in drafts:
        link = d.get("source_link", "").strip()
        if link not in valid_links or link in seen:
            continue
        seen.add(link)
        orig = valid_links[link]
        cat_key = orig["category"]
        cfg = CATEGORY_CONFIG[cat_key]

        tag = d.get("ribbon_tag", "").upper().strip()
        if tag not in cfg["allowed_tags"]:
            tag = cfg["default_tag"]
        if "reddit.com" not in link.lower() and "BUZZ" in tag:
            tag = cfg["default_tag"]

        headline = clean_publisher_suffix(d.get("headline", "")).upper().strip()
        if not headline:
            headline = clean_publisher_suffix(orig["title"]).upper()

        d["category"] = cat_key
        d["ribbon_tag"] = tag
        d["headline"] = headline
        fixed.append(d)
    return fixed


def build_clean_fallback_drafts(verified_stories: list[dict]) -> list:
    print("🔄 Groq temporarily rate-limited — applying clean headline formatter...")
    drafts = []
    for story in verified_stories:
        cat_key = story["category"]
        cfg = CATEGORY_CONFIG[cat_key]
        clean_title = clean_publisher_suffix(story["title"])
        if not all(ord(ch) < 128 for ch in clean_title):
            continue

        words = clean_title.upper().split()
        headline = " ".join(words[:12])

        summary = story.get("summary", "").strip()
        # Prevent ugly duplicate title+summary repetition
        if not summary or summary.lower().startswith(clean_title.lower()[:35]) or not all(ord(ch) < 128 for ch in summary):
            body = f"{clean_title}."
        else:
            body = f"{clean_title}\n\n{summary}"

        is_reddit = "reddit.com" in story["link"].lower()
        tag = cfg["allowed_tags"][-1] if is_reddit else cfg["default_tag"]

        caption = (
            f"{body}\n\n"
            f"What's your take on this update? Drop your thoughts below! 👇\n"
            f"Follow @_.star._.boy.___ for instant TN & Cinema alerts ⚡ {cfg['hashtags']}"
        )
        drafts.append({
            "category": cat_key,
            "source_link": story["link"],
            "ribbon_tag": tag,
            "headline": headline,
            "caption": caption,
        })
    return drafts


def get_available_groq_models() -> list:
    skip_keywords = [
        "whisper", "guard", "tts", "embed", "vision",
        "orpheus", "safeguard", "arabic", "allam", "qwen3.8", "gpt-oss",
    ]
    try:
        resp = requests.get(
            "https://api.groq.com/openai/v1/models",
            headers={"Authorization": f"Bearer {GROQ_API_KEY}"},
            timeout=10,
        )
        if resp.status_code == 200:
            all_ids = [
                m["id"]
                for m in resp.json().get("data", [])
                if not any(skip in m["id"].lower() for skip in skip_keywords)
            ]
            ordered = [m for m in PREFERRED_GROQ_MODELS if m in all_ids]
            remaining = [m for m in all_ids if m not in ordered]
            combined = ordered + remaining
            if combined:
                return combined[:4]
    except Exception:
        pass
    return PREFERRED_GROQ_MODELS


def rewrite_stories_with_groq(verified_stories: list[dict]) -> list[dict]:
    if not verified_stories:
        return []
    valid_links = {s["link"]: s for s in verified_stories}

    if not GROQ_API_KEY:
        return build_clean_fallback_drafts(verified_stories)

    prompt = build_rewrite_prompt(verified_stories)
    for model_id in get_available_groq_models():
        try:
            print(f"⚡ Rewriting {len(verified_stories)} verified stories with Groq ({model_id})...")
            resp = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {GROQ_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model_id,
                    "temperature": 0.4,
                    "max_tokens": 2200,
                    "messages": [
                        {
                            "role": "system",
                            "content": "Return ONLY valid JSON with key 'drafts'. Clean English only.",
                        },
                        {"role": "user", "content": prompt},
                    ],
                },
                timeout=30,
            )
            if resp.status_code == 200:
                content = resp.json()["choices"][0]["message"]["content"]
                drafts = sanitize_drafts(parse_drafts_json(content), valid_links)
                if drafts:
                    return drafts
            elif resp.status_code == 429:
                retry_sec = int(float(resp.headers.get("retry-after", "30")))
                print(f"⚠️ {model_id}: 429 (retry {retry_sec}s)")
                if retry_sec <= 8:
                    time.sleep(retry_sec + 1)
            else:
                print(f"⚠️ {model_id} ({resp.status_code}): {resp.text[:100]}")
        except Exception as e:
            print(f"⚠️ {model_id}: {str(e)[:90]}")

    return build_clean_fallback_drafts(verified_stories)


# ==============================================================================
# FACE-SAFE 1080x1080 EDGE-TO-EDGE MAGAZINE COVER RENDERER
# ==============================================================================
def load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    font_candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/calibrib.ttf",
    ]
    for path in font_candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def fit_cover_face_safe(img: Image.Image, target_w: int = CARD_WIDTH, target_h: int = CARD_HEIGHT) -> Image.Image:
    """
    Edge-to-edge 1080x1080 crop that preserves heads/faces:
    - Landscape photos: center-weighted detail crop (avoids cutting centered subjects)
    - Portrait photos: top-anchored (6%) so heads & foreheads are NEVER chopped off
    """
    src_ratio = img.width / img.height
    dst_ratio = target_w / target_h

    if src_ratio > dst_ratio:
        new_h = target_h
        new_w = int(target_h * src_ratio)
        resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
        excess_w = new_w - target_w
        if excess_w <= 4:
            return resized.crop((0, 0, target_w, target_h))

        # Check center, slightly left, slightly right (keeps centered faces intact)
        candidates = [excess_w // 2, excess_w // 4, (3 * excess_w) // 4]
        best_left = excess_w // 2
        best_score = -1.0
        for left in candidates:
            crop_box = resized.crop((left, 0, left + target_w, int(target_h * 0.55)))
            score = ImageStat.Stat(crop_box.convert("L")).stddev[0]
            if left == excess_w // 2:
                score *= 1.08  # Gentle center bias for editorial portraits
            if score > best_score:
                best_score = score
                best_left = left
        return resized.crop((best_left, 0, best_left + target_w, target_h))
    else:
        new_w = target_w
        new_h = int(target_w / src_ratio)
        resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
        top = int((new_h - target_h) * 0.06)
        return resized.crop((0, top, target_w, top + target_h))


def render_news_card(draft: dict, raw_photo: Image.Image, index: int) -> str | None:
    W, H = CARD_WIDTH, CARD_HEIGHT
    ribbon_tag = draft.get("ribbon_tag", "BREAKING NEWS").upper().strip()
    headline = draft.get("headline", "").upper().strip()

    if not headline or raw_photo is None:
        return None

    palette = THEME_PALETTES.get(ribbon_tag, {"accent": (255, 214, 0), "badge_text": (15, 23, 42)})
    accent = palette["accent"]
    badge_text_color = palette["badge_text"]

    canvas = fit_cover_face_safe(raw_photo, W, H)
    canvas = ImageEnhance.Contrast(canvas).enhance(1.08)
    canvas = ImageEnhance.Sharpness(canvas).enhance(1.06)

    gradient = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    g_draw = ImageDraw.Draw(gradient)
    fade_start = int(H * 0.44)
    for y in range(fade_start, H):
        progress = (y - fade_start) / (H - fade_start)
        alpha = int(min(248, (progress ** 1.45) * 255))
        g_draw.line([(0, y), (W, y)], fill=(8, 10, 16, alpha))

    canvas = Image.alpha_composite(canvas.convert("RGBA"), gradient)
    draw = ImageDraw.Draw(canvas)

    tag_font = load_font(28)
    headline_font = load_font(50)
    meta_font = load_font(24)

    wrapped_lines = textwrap.wrap(headline, width=27)[:4]
    line_height = 60
    block_height = len(wrapped_lines) * line_height
    bottom_margin = 98
    headline_top = H - bottom_margin - block_height

    tag_bbox = draw.textbbox((0, 0), ribbon_tag, font=tag_font)
    tag_w = (tag_bbox[2] - tag_bbox[0]) + 44
    tag_h = 48
    ribbon_x = 60
    ribbon_y = headline_top - tag_h - 22
    slant = 15

    ribbon_poly = [
        (ribbon_x + slant, ribbon_y),
        (ribbon_x + tag_w + slant, ribbon_y),
        (ribbon_x + tag_w, ribbon_y + tag_h),
        (ribbon_x, ribbon_y + tag_h),
    ]
    draw.polygon(ribbon_poly, fill=accent)
    draw.text((ribbon_x + 24, ribbon_y + 9), ribbon_tag, font=tag_font, fill=badge_text_color)

    bar_x = 60
    draw.rectangle([bar_x, headline_top + 6, bar_x + 9, headline_top + block_height - 6], fill=accent)

    curr_y = headline_top
    for line in wrapped_lines:
        draw.text((bar_x + 26, curr_y), line, font=headline_font, fill=(255, 255, 255))
        curr_y += line_height

    footer_y = H - 62
    draw.line([(60, footer_y - 14), (W - 60, footer_y - 14)], fill=(255, 255, 255, 70), width=2)
    date_str = datetime.now().strftime("%d/%m/%Y")
    draw.text((60, footer_y), date_str, font=meta_font, fill=accent)

    handle = "@_.star._.boy.___"
    h_bbox = draw.textbbox((0, 0), handle, font=meta_font)
    h_w = h_bbox[2] - h_bbox[0]
    draw.text((W - 60 - h_w, footer_y), handle, font=meta_font, fill=(226, 232, 240))

    out_path = os.path.join(OUTPUT_DIR, f"starboy_card_{index}.png")
    canvas.convert("RGB").save(out_path, "PNG", optimize=True)
    return out_path


# ==============================================================================
# TELEGRAM DELIVERY
# ==============================================================================
def notify_telegram_text(message: str) -> None:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
            data={"chat_id": TELEGRAM_CHAT_ID, "text": message[:4000]},
            timeout=10,
        )
    except Exception:
        pass


def send_to_telegram(image_path: str, draft: dict, index: int) -> bool:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return False

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto"
    caption_text = (
        f"🔥 #{index} | [{draft.get('ribbon_tag', 'UPDATE')}]\n\n"
        f"{draft.get('caption', '')}\n\n"
        f"🔗 Source: {draft.get('source_link', '')}"
    )[:1020]

    reply_markup = {
        "inline_keyboard": [
            [{"text": f"✅ Approve #{index}", "callback_data": f"approve_{index}"}]
        ]
    }

    try:
        with open(image_path, "rb") as photo_file:
            resp = requests.post(
                url,
                data={
                    "chat_id": TELEGRAM_CHAT_ID,
                    "caption": caption_text,
                    "reply_markup": json.dumps(reply_markup),
                },
                files={"photo": photo_file},
                timeout=20,
            )
        if resp.status_code == 200:
            return True
        if resp.status_code == 429:
            retry_after = resp.json().get("parameters", {}).get("retry_after", 4)
            time.sleep(retry_after + 1)
    except Exception as e:
        print(f"⚠️ Telegram send failed: {e}")
    return False


# ==============================================================================
# MAIN RUNNER
# ==============================================================================
def main():
    t0 = time.time()
    seen_links = load_history()

    # Stages 1–4: Discover, score against Google Trends India, deduplicate, and pre-verify exact article photos
    verified_stories, photo_map = discover_photo_verified_stories(seen_links)

    # Stage 5: Rewrite only photo-verified, fresh, clustered stories with Groq
    drafts = rewrite_stories_with_groq(verified_stories)

    sent_count = 0
    batch_records = []

    for draft in drafts:
        src = draft.get("source_link", "")
        raw_photo = photo_map.get(src)
        if raw_photo is None:
            continue
        next_idx = sent_count + 1
        card_path = render_news_card(draft, raw_photo, next_idx)
        if not card_path:
            continue
        if send_to_telegram(card_path, draft, next_idx):
            sent_count += 1
            seen_links.add(src)
            batch_records.append({"index": next_idx, **draft})
        time.sleep(0.5)

    with open(PENDING_FILE, "w", encoding="utf-8") as f:
        json.dump(batch_records, f, indent=2, ensure_ascii=False)

    save_history(seen_links)
    elapsed = round(time.time() - t0, 1)
    print(f"🚀 Sent {sent_count} photo-verified, current trending cards in {elapsed}s!")

    if sent_count == 0:
        notify_telegram_text(
            f"ℹ️ STAR BOY check complete ({elapsed}s): No new photo-verified breaking stories in the last {MAX_ARTICLE_AGE_HOURS}h."
        )


if __name__ == "__main__":
    main()
