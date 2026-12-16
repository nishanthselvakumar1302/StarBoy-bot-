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
from urllib.parse import urljoin, urlparse, urlunparse

import feedparser
import requests
from PIL import Image, ImageDraw, ImageFont, ImageEnhance, ImageStat, ImageFilter
from tavily import TavilyClient

# ==============================================================================
# CONFIGURATION & SECRETS (v18: NO DOTS + ALL 8 TRENDING PORTALS + 15 CARDS/RUN)
# ==============================================================================
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "").strip()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()

HISTORY_FILE = "history.json"
PENDING_FILE = "pending_batch.json"
OUTPUT_DIR = "output_cards"
os.makedirs(OUTPUT_DIR, exist_ok=True)

TARGET_TOTAL_CARDS = 15
MAX_ARTICLE_AGE_HOURS = 36
CARD_WIDTH = 1080
CARD_HEIGHT = 1350  # 4:5 Full-Screen Instagram Portrait (Pubity style)

PREFERRED_GROQ_MODELS = [
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
]

GOOGLE_TRENDS_INDIA_RSS = "https://trends.google.com/trending/rss?geo=IN"

# 1. Direct Live Scraping of All 8 Target Tamil Portals
DIRECT_PORTAL_PAGES = [
    {
        "category": "KOLLYWOOD_VIRAL",
        "url": "https://cineulagam.com/popular",
        "domain": "cineulagam.com",
        "skip_paths": ("/popular", "/tag/", "/category/", "/author/", "/page/", "/videos", "/photos"),
        "boost": 130.0,
    },
    {
        "category": "KOLLYWOOD_VIRAL",
        "url": "https://www.onlykollywood.com/",
        "domain": "onlykollywood.com",
        "skip_paths": ("/category/", "/tag/", "/author/", "/page/", "/movie-reviews/"),
        "boost": 125.0,
    },
    {
        "category": "KOLLYWOOD_VIRAL",
        "url": "https://www.behindwoods.com/tamil-movies-cinema-news-16/",
        "domain": "behindwoods.com",
        "skip_paths": ("/tag/", "/category/", "/author/", "/page/", "/tamil-movies-cinema-news-16"),
        "boost": 120.0,
    },
    {
        "category": "KOLLYWOOD_VIRAL",
        "url": "https://www.galatta.com/tamil/news/",
        "domain": "galatta.com",
        "skip_paths": ("/tamil/news", "/tag/", "/category/", "/videos", "/photos"),
        "boost": 120.0,
    },
    {
        "category": "KOLLYWOOD_VIRAL",
        "url": "https://www.indiaglitz.com/tamil",
        "domain": "indiaglitz.com",
        "skip_paths": ("/tamil", "/tag/", "/category/", "/videos", "/photos", "/reviews"),
        "boost": 115.0,
    },
    {
        "category": "KOLLYWOOD_VIRAL",
        "url": "https://www.cinemaexpress.com/tamil",
        "domain": "cinemaexpress.com",
        "skip_paths": ("/tamil", "/tag/", "/author/", "/collection/"),
        "boost": 115.0,
    },
    {
        "category": "KOLLYWOOD_VIRAL",
        "url": "https://www.dtnext.in/cinema",
        "domain": "dtnext.in",
        "skip_paths": ("/cinema", "/chennai", "/tamilnadu", "/tag/", "/author/"),
        "boost": 110.0,
    },
    {
        "category": "TN_TRENDING",
        "url": "https://www.dtnext.in/chennai",
        "domain": "dtnext.in",
        "skip_paths": ("/cinema", "/chennai", "/tamilnadu", "/tag/", "/author/"),
        "boost": 115.0,
    },
    {
        "category": "TN_TRENDING",
        "url": "https://chennailist.com/",
        "domain": "chennailist.com",
        "skip_paths": ("/category/", "/tag/", "/author/", "/page/"),
        "boost": 120.0,
    },
]

# 2. Tavily Domain Search Across All 8 Portals + Instagram & Reddit
TAVILY_SEARCH_JOBS = [
    {
        "category": "KOLLYWOOD_VIRAL",
        "query": "Tamil cinema Kollywood trending viral movie update teaser trailer box office",
        "domains": ["cineulagam.com", "onlykollywood.com", "behindwoods.com", "galatta.com", "indiaglitz.com", "cinemaexpress.com"],
        "topic": "general",
        "max_results": 12,
    },
    {
        "category": "INSTAGRAM_TN_BUZZ",
        "query": "site:instagram.com Tamil cinema Kollywood Chennai viral post reel",
        "domains": ["instagram.com"],
        "topic": "general",
        "max_results": 10,
    },
    {
        "category": "TN_TRENDING",
        "query": "Chennai Tamil Nadu trending viral news events updates today",
        "domains": ["chennailist.com", "dtnext.in", "behindwoods.com", "galatta.com"],
        "topic": "general",
        "max_results": 10,
    },
    {
        "category": "KOLLYWOOD_VIRAL",
        "query": "r/kollywood viral Tamil movie update trailer box office",
        "domains": ["reddit.com"],
        "topic": "general",
        "max_results": 8,
    },
    {
        "category": "TN_TRENDING",
        "query": "r/Chennai OR r/TamilNadu viral trending",
        "domains": ["reddit.com"],
        "topic": "general",
        "max_results": 6,
    },
]

# 3. High-Volume Tamil Cinema & Music YouTube Channels
TAMIL_YOUTUBE_FEEDS = [
    ("KOLLYWOOD_VIRAL", "https://www.youtube.com/feeds/videos.xml?channel_id=UCn4rEMqKtwBQ6-oEwbd4PcA"),  # Sony Music South
    ("KOLLYWOOD_VIRAL", "https://www.youtube.com/feeds/videos.xml?channel_id=UC4zWG9LccdWGUlF77LZ8toA"),  # Think Music India
    ("KOLLYWOOD_VIRAL", "https://www.youtube.com/feeds/videos.xml?channel_id=UCBnxEdpoZhmSCGU1Qz_2cQA"),  # Sun TV
]

# 4. Category Budgets (Total = 15 Cards Per Run)
CATEGORY_CONFIG = {
    "KOLLYWOOD_VIRAL": {
        "max_cards": 7,
        "rss": [
            "https://www.cinemaexpress.com/feed",
            "https://www.onlykollywood.com/feed/",
            "https://indianexpress.com/section/entertainment/tamil/feed/",
        ],
        "hashtags": "#Kollywood #TamilCinema #Chennai #TrendingTamil #StarBoy",
    },
    "INSTAGRAM_TN_BUZZ": {
        "max_cards": 4,
        "rss": [],
        "hashtags": "#TamilReels #ChennaiTrending #KollywoodBuzz #TamilMemes #StarBoy",
    },
    "TN_TRENDING": {
        "max_cards": 4,
        "rss": [
            "https://chennailist.com/feed/",
            "https://indianexpress.com/section/cities/chennai/feed/",
            "https://www.thehindu.com/news/national/tamil-nadu/feeder/default.rss",
        ],
        "hashtags": "#TamilNadu #Chennai #TNNews #ChennaiUpdates #StarBoy",
    },
}

JUNK_OR_EVERGREEN_PATTERNS = [
    "horoscope", "panchang", "gold rate", "silver rate", "petrol price",
    "diesel price", "tender", "e-tender", "corrigendum", "gazette",
    "review meeting held", "grievance day", "awareness camp", "memorandum submitted",
    "weekly discussion", "megathread", "daily discussion", "mod post",
    "telugu", "tollywood", "hyderabad", "andhra", "mahesh babu", "allu arjun",
    "prabhas", "jr ntr", "ram charan", "nani", "balakrishna",
]

OLD_YEAR_REGEX = re.compile(r"\b(201[0-9]|202[0-5])\b")

TRUSTED_TAMIL_DOMAINS = (
    "cineulagam.com", "onlykollywood.com", "behindwoods.com", "galatta.com",
    "indiaglitz.com", "cinemaexpress.com", "dtnext.in", "chennailist.com",
)

TAMIL_VIRAL_KEYWORDS = {
    "rajinikanth", "thalaivar", "kamal", "kamalhaasan", "vijay", "thalapathy",
    "tvk", "jana nayagan", "ajith", "ak", "good bad ugly", "suriya", "karuppu",
    "dhanush", "kubera", "idli kadai", "sivakarthikeyan", "sk", "parasakthi",
    "simbu", "str", "karthi", "vikram", "vijay sethupathi", "pradeep ranganathan",
    "dragon", "anirudh", "yuvan", "ar rahman", "gv prakash", "sai abhyankkar",
    "lokesh", "nelson", "atlee", "vetrimaaran", "mari selvaraj", "pa ranjith",
    "nayanthara", "trisha", "samantha", "sai pallavi", "keerthy suresh",
    "teaser", "trailer", "first look", "glimpse", "promo", "audio launch",
    "cameo", "box office", "release date", "censored", "update", "record",
    "stalin", "dmk", "udhayanidhi", "edappadi", "admk", "aiadmk",
    "seeman", "ntk", "annamalai", "chennai", "tamil nadu", "coimbatore",
    "madurai", "trichy", "salem", "csk", "dhoni", "ruturaj", "sanju samson",
    "chepauk", "rain", "holiday", "school", "college", "metro",
}

ENTITY_CAP_KEYS = [
    "rajinikanth", "vijay", "ajith", "kamal", "suriya", "dhanush", "sivakarthikeyan",
    "stalin", "udhayanidhi", "edappadi", "seeman", "annamalai", "dhoni", "csk",
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.google.com/",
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
# TEXT CLEANING & HISTORY DEDUPLICATION
# ==============================================================================
def clean_ellipsis_and_noise(text: str) -> str:
    # Remove trailing "...", "…", or dangling punctuation from truncated RSS/HTML titles
    t = html.unescape(text or "").strip()
    t = re.sub(r"(\s*[\.…]{2,}\s*)+$", "", t)
    t = re.sub(r"\s*[\.…]{3,}\s*", " ", t)
    t = re.sub(r"[\s:;,\-–—]+$", "", t)
    return re.sub(r"\s+", " ", t).strip()


def force_english_only(text: str) -> str:
    cleaned = clean_ellipsis_and_noise(text)
    cleaned = re.sub(r"[^\x00-\x7F₹‘’“”–—]+", " ", cleaned)
    cleaned = clean_ellipsis_and_noise(cleaned)
    return cleaned


def normalize_url(url: str) -> str:
    try:
        p = urlparse(url.strip())
        query = p.query if "youtube.com" in p.netloc.lower() else ""
        return urlunparse((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), "", query, ""))
    except Exception:
        return url.strip()


def load_history() -> dict:
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return {
                        "urls": [normalize_url(u) for u in data.get("urls", []) if isinstance(u, str)],
                        "titles": [t for t in data.get("titles", []) if isinstance(t, str)],
                    }
        except Exception:
            pass
    return {"urls": [], "titles": []}


def save_history(history: dict) -> None:
    trimmed = {
        "urls": list(dict.fromkeys(history.get("urls", [])))[-1200:],
        "titles": list(dict.fromkeys(history.get("titles", [])))[-300:],
    }
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(trimmed, f, indent=2, ensure_ascii=False)


def get_strict_entry_age_hours(entry) -> float | None:
    published_struct = getattr(entry, "published_parsed", None) or getattr(entry, "updated_parsed", None)
    if not published_struct:
        return None
    try:
        pub_ts = calendar.timegm(published_struct)
        now_ts = datetime.now(timezone.utc).timestamp()
        age_hours = (now_ts - pub_ts) / 3600.0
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
    raw_html = getattr(entry, "summary", "") or ""
    img_match = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', raw_html, re.IGNORECASE)
    if img_match:
        return urljoin(base_url, img_match.group(1).strip())
    return ""


def tokenize_title(text: str) -> set[str]:
    return set(re.findall(r"\b[a-z]{4,}\b", text.lower())) - STOP_WORDS


def is_same_event(title_a: str, title_b: str) -> bool:
    tok_a = tokenize_title(title_a)
    tok_b = tokenize_title(title_b)
    if not tok_a or not tok_b:
        return False
    inter = len(tok_a & tok_b)
    union = len(tok_a | tok_b)
    return (inter / union) >= 0.35 or inter >= 3


def is_tamil_relevant(title: str, summary: str, link: str) -> bool:
    combined = f"{title} {summary} {link}".lower()
    if any(bad in combined for bad in JUNK_OR_EVERGREEN_PATTERNS):
        return False
    if any(dom in link.lower() for dom in TRUSTED_TAMIL_DOMAINS):
        return True
    return any(kw in combined for kw in TAMIL_VIRAL_KEYWORDS)


# ==============================================================================
# STAGE 1: DIRECT PORTAL SCRAPERS + TAVILY + YOUTUBE VELOCITY + TAMIL RSS
# ==============================================================================
def fetch_live_google_trends_tokens() -> set[str]:
    trend_tokens: set[str] = set()
    try:
        resp = requests.get(GOOGLE_TRENDS_INDIA_RSS, headers=HEADERS, timeout=7)
        if resp.status_code == 200:
            feed = feedparser.parse(resp.content)
            for entry in feed.entries[:30]:
                trend_tokens.update(tokenize_title(html.unescape(getattr(entry, "title", ""))))
    except Exception:
        pass
    return trend_tokens


def _fetch_direct_portal_page(cfg: dict) -> list[dict]:
    results = []
    page_url = cfg["url"]
    domain = cfg["domain"]
    try:
        resp = requests.get(page_url, headers=HEADERS, timeout=9)
        if resp.status_code != 200:
            return []

        raw_links = re.findall(
            r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>([\s\S]*?)</a>',
            resp.text,
            re.IGNORECASE,
        )
        seen_local = set()
        for raw_href, inner_html in raw_links:
            full_href = urljoin(page_url, raw_href.strip())
            parsed = urlparse(full_href)
            if domain not in parsed.netloc.lower():
                continue
            path_lower = parsed.path.lower().rstrip("/")
            if len(path_lower) < 12 or any(path_lower.endswith(s) or s in path_lower for s in cfg["skip_paths"]):
                continue
            clean_href = normalize_url(full_href)
            if clean_href in seen_local:
                continue

            title_text = re.sub(r"<[^>]+>", " ", inner_html)
            title_text = clean_ellipsis_and_noise(title_text)
            if len(title_text) < 20 or OLD_YEAR_REGEX.search(title_text):
                continue
            if any(bad in title_text.lower() for bad in JUNK_OR_EVERGREEN_PATTERNS):
                continue

            seen_local.add(clean_href)
            results.append({
                "title": title_text[:180],
                "summary": f"Trending story from {domain}.",
                "link": full_href,
                "age_hours": 1.5,
                "base_engagement": cfg["boost"],
                "rss_img": "",
            })
            if len(results) >= 12:
                break
        print(f"🔥 Direct Portal ({domain}): found {len(results)} trending stories")
    except Exception as e:
        print(f"⚠️ Direct Portal ({domain}) failed: {str(e)[:90]}")
    return results


def _fetch_tavily_job(job: dict) -> list[dict]:
    if not TAVILY_API_KEY:
        return []
    results = []
    try:
        client = TavilyClient(api_key=TAVILY_API_KEY)
        resp = client.search(
            query=job["query"],
            topic=job["topic"],
            time_range="day",
            include_domains=job["domains"],
            max_results=job["max_results"],
            include_answer=False,
            include_images=True,
        )
        raw_results = resp.get("results", [])
        top_images = resp.get("images", []) or []
        print(f"🔎 Tavily ({job['domains'][0]}): found {len(raw_results)} stories")

        for idx, r in enumerate(raw_results):
            link = r.get("url", "").strip()
            title = clean_ellipsis_and_noise(r.get("title", ""))
            summary = clean_ellipsis_and_noise(re.sub(r"\s+", " ", r.get("content", "")))[:200]
            if not link or not title or OLD_YEAR_REGEX.search(title):
                continue
            if not is_tamil_relevant(title, summary, link):
                continue

            page_images = r.get("images") or []
            first_img = page_images[0] if page_images and isinstance(page_images[0], str) else ""
            if not first_img and idx < len(top_images) and isinstance(top_images[idx], str):
                first_img = top_images[idx]

            is_social = any(d in link.lower() for d in ("instagram.com", "reddit.com"))
            results.append({
                "title": title[:180],
                "summary": summary,
                "link": link,
                "age_hours": 2.0,
                "base_engagement": 95.0 if is_social else 85.0,
                "rss_img": first_img,
            })
    except Exception as e:
        print(f"⚠️ Tavily ({job['domains'][0]}) failed: {str(e)[:90]}")
    return results


def _fetch_youtube_viral_feed(url: str) -> list[dict]:
    results = []
    try:
        resp = requests.get(url, headers=HEADERS, timeout=7)
        feed = feedparser.parse(resp.content)
        for entry in feed.entries[:12]:
            age_hours = get_strict_entry_age_hours(entry)
            if age_hours is None:
                continue
            link = getattr(entry, "link", "").strip()
            title = clean_ellipsis_and_noise(getattr(entry, "title", ""))
            if not link or not title or "#shorts" in title.lower():
                continue
            if len(re.findall(r"\b[A-Za-z]{2,}\b", title)) < 3:
                continue

            views = 0
            stats = getattr(entry, "media_statistics", None)
            if isinstance(stats, dict):
                views = int(stats.get("views", 0) or 0)
            views_per_hour = views / max(1.0, age_hours)
            viral_bonus = min(125.0, math.log10(max(10, views_per_hour)) * 24.0)

            results.append({
                "title": title[:180],
                "summary": f"Trending Tamil YouTube video with {views:,} views.",
                "link": link,
                "age_hours": age_hours,
                "base_engagement": 35.0 + viral_bonus,
                "rss_img": extract_rss_entry_image(entry, link),
            })
    except Exception:
        pass
    return results


def _fetch_single_rss(url: str) -> list[dict]:
    results = []
    try:
        resp = requests.get(url, headers=HEADERS, timeout=7)
        feed = feedparser.parse(resp.content)
        for entry in feed.entries[:20]:
            age_hours = get_strict_entry_age_hours(entry)
            if age_hours is None:
                continue
            link = getattr(entry, "link", "").strip()
            title = clean_ellipsis_and_noise(getattr(entry, "title", ""))
            raw_summary = re.sub(r"<[^>]+>", " ", getattr(entry, "summary", ""))
            clean_summary = clean_ellipsis_and_noise(raw_summary)[:180]
            if not link or not title or OLD_YEAR_REGEX.search(title):
                continue
            if not is_tamil_relevant(title, clean_summary, link):
                continue

            results.append({
                "title": title[:180],
                "summary": clean_summary,
                "link": link,
                "age_hours": age_hours,
                "base_engagement": 45.0,
                "rss_img": extract_rss_entry_image(entry, link),
            })
    except Exception:
        pass
    return results


# ==============================================================================
# STAGE 2 & 3: VIRAL VELOCITY SCORING & CLUSTERING
# ==============================================================================
def score_item_velocity(item: dict, cross_source_tokens: Counter, live_trends: set[str]) -> float:
    title_lower = item["title"].lower()
    tokens = tokenize_title(item["title"])

    recency_score = 100.0 * math.exp(-item["age_hours"] / 8.0)
    trends_boost = 55.0 * min(3, len(tokens & live_trends))
    consensus_boost = sum(30.0 for w in tokens if cross_source_tokens[w] >= 2)
    kw_boost = sum(24.0 for kw in TAMIL_VIRAL_KEYWORDS if kw in title_lower)
    hook_boost = 28.0 if any(q in title_lower for q in ["'", "\"", "%", "crore", "record", "official", "breaking", "viral"]) else 0.0

    return round(recency_score + trends_boost + consensus_boost + kw_boost + hook_boost + item["base_engagement"], 1)


def cluster_and_dedupe_candidates(ranked_items: list[dict], max_keep: int) -> list[dict]:
    selected = []
    entity_counts: Counter = Counter()

    for item in ranked_items:
        title_lower = item["title"].lower()
        if any(is_same_event(item["title"], prev["title"]) for prev in selected):
            continue
        matched_entities = [ent for ent in ENTITY_CAP_KEYS if re.search(rf"\b{re.escape(ent)}\b", title_lower)]
        # Allow up to 2 distinct stories per top star/leader so 15-card batches fill cleanly
        if any(entity_counts[ent] >= 2 for ent in matched_entities):
            continue
        selected.append(item)
        for ent in matched_entities:
            entity_counts[ent] += 1
        if len(selected) >= max_keep:
            break
    return selected


# ==============================================================================
# STAGE 4: PHOTO & FULL-TITLE VERIFICATION
# ==============================================================================
def is_valid_image_url(url: str) -> bool:
    if not url or not url.startswith("http"):
        return False
    lower = url.lower()
    if lower.endswith((".svg", ".gif", ".ico")):
        return False
    return not any(bad in lower for bad in BAD_IMAGE_KEYWORDS)


def is_blank_or_monochrome_graphic(img: Image.Image) -> bool:
    hsv = img.convert("HSV")
    s_channel = list(hsv.get_flattened_data(1)) if hasattr(hsv, "get_flattened_data") else list(hsv.getdata(1))
    avg_saturation = sum(s_channel) / max(1, len(s_channel))
    gray = img.convert("L")
    l_channel = list(gray.get_flattened_data()) if hasattr(gray, "get_flattened_data") else list(gray.getdata())
    near_white_ratio = sum(1 for px in l_channel if px > 225) / max(1, len(l_channel))
    near_black_ratio = sum(1 for px in l_channel if px < 18) / max(1, len(l_channel))
    return (avg_saturation < 14.0 and near_white_ratio > 0.50) or near_white_ratio > 0.85 or near_black_ratio > 0.88


def compute_image_ahash(img: Image.Image) -> str:
    small = img.convert("L").resize((8, 8), Image.Resampling.BILINEAR)
    pixels = list(small.get_flattened_data()) if hasattr(small, "get_flattened_data") else list(small.getdata())
    avg = sum(pixels) / 64.0
    return "".join("1" if p > avg else "0" for p in pixels)


def download_verified_article_image(img_url: str, min_w: int = 340, min_h: int = 200) -> Image.Image | None:
    if not is_valid_image_url(img_url):
        return None
    try:
        resp = requests.get(img_url, headers=HEADERS, timeout=8)
        if resp.status_code == 200 and "image" in resp.headers.get("Content-Type", "").lower():
            img = Image.open(BytesIO(resp.content)).convert("RGB")
            if img.width >= min_w and img.height >= min_h:
                aspect = img.width / img.height
                if 0.55 <= aspect <= 2.5 and not is_blank_or_monochrome_graphic(img):
                    return img
    except Exception:
        pass
    return None


def fetch_exact_article_photo_and_full_title(item: dict) -> tuple[Image.Image | None, str]:
    """Fetches the article photo AND upgrades truncated titles using the page's full og:title."""
    full_title = item["title"]
    rss_img = item.get("rss_img", "").strip()
    if rss_img:
        img = download_verified_article_image(rss_img)
        if img is None and "maxresdefault.jpg" in rss_img:
            img = download_verified_article_image(rss_img.replace("maxresdefault.jpg", "hqdefault.jpg"))
        if img is not None:
            return img, full_title

    article_url = item["link"]
    if "youtube.com" in article_url:
        return None, full_title

    try:
        resp = requests.get(article_url, headers=HEADERS, timeout=9, allow_redirects=True)
        if resp.status_code != 200:
            return None, full_title
        final_url = resp.url
        html_text = resp.text

        # Extract full untruncated og:title if available
        og_t = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']', html_text, re.IGNORECASE)
        if not og_t:
            og_t = re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:title["\']', html_text, re.IGNORECASE)
        if og_t:
            candidate_t = clean_ellipsis_and_noise(og_t.group(1))
            if len(candidate_t) > len(full_title) and not OLD_YEAR_REGEX.search(candidate_t):
                full_title = candidate_t[:180]

        patterns = [
            r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
            r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)["\']',
        ]
        for pat in patterns:
            for match in re.findall(pat, html_text, re.IGNORECASE):
                img = download_verified_article_image(urljoin(final_url, match.strip()))
                if img is not None:
                    return img, full_title
    except Exception:
        pass
    return None, full_title


def discover_photo_verified_stories(history: dict) -> tuple[list[dict], dict[str, Image.Image]]:
    live_trends = fetch_live_google_trends_tokens()
    print("⚡ Scanning all 8 Tamil Portals (Cineulagam, OnlyKollywood, Behindwoods, Galatta, IndiaGlitz, CinemaExpress, DTNext, ChennaiList) + YouTube & IG...")

    seen_urls = set(history.get("urls", []))
    past_titles = history.get("titles", [])

    tasks = []
    with ThreadPoolExecutor(max_workers=18) as executor:
        for p_cfg in DIRECT_PORTAL_PAGES:
            tasks.append((p_cfg["category"], executor.submit(_fetch_direct_portal_page, p_cfg)))
        for job in TAVILY_SEARCH_JOBS:
            tasks.append((job["category"], executor.submit(_fetch_tavily_job, job)))
        for cat_key, yt_url in TAMIL_YOUTUBE_FEEDS:
            tasks.append((cat_key, executor.submit(_fetch_youtube_viral_feed, yt_url)))
        for cat_key, cfg in CATEGORY_CONFIG.items():
            for rss_url in cfg["rss"]:
                tasks.append((cat_key, executor.submit(_fetch_single_rss, rss_url)))

    grouped_raw: dict[str, list] = {k: [] for k in CATEGORY_CONFIG}
    seen_batch_urls = set(seen_urls)
    all_titles_tokens: Counter = Counter()

    for cat_key, future in tasks:
        for item in future.result():
            norm_link = normalize_url(item["link"])
            if norm_link in seen_batch_urls:
                continue
            if any(is_same_event(item["title"], old_t) for old_t in past_titles):
                continue
            seen_batch_urls.add(norm_link)
            item["category"] = cat_key
            grouped_raw[cat_key].append(item)
            for w in tokenize_title(item["title"]):
                all_titles_tokens[w] += 1

    photo_check_pool: list[dict] = []
    for cat_key, raw_items in grouped_raw.items():
        for it in raw_items:
            it["trend_score"] = score_item_velocity(it, all_titles_tokens, live_trends)
        raw_items.sort(key=lambda x: x["trend_score"], reverse=True)
        # Keep generous pool (4x target) so we reliably verify 15 clean photos
        photo_check_pool.extend(cluster_and_dedupe_candidates(raw_items, max_keep=CATEGORY_CONFIG[cat_key]["max_cards"] * 4))

    if not photo_check_pool:
        return [], {}

    with ThreadPoolExecutor(max_workers=12) as img_exec:
        fetched_results = list(img_exec.map(fetch_exact_article_photo_and_full_title, photo_check_pool))

    verified_stories: list[dict] = []
    photo_map: dict[str, Image.Image] = {}
    used_hashes: set[str] = set()
    cat_counts: Counter = Counter()
    global_selected_titles: list[str] = []
    overflow_pool: list[tuple[dict, Image.Image, str]] = []

    # First pass: fill each category up to its quota
    for item, (img, full_title) in zip(photo_check_pool, fetched_results):
        if img is None:
            continue
        cat_key = item["category"]
        if any(is_same_event(full_title, prev_t) for prev_t in global_selected_titles):
            continue
        img_hash = compute_image_ahash(img)
        if img_hash in used_hashes:
            continue

        if cat_counts[cat_key] >= CATEGORY_CONFIG[cat_key]["max_cards"]:
            overflow_pool.append((item, img, full_title))
            continue

        used_hashes.add(img_hash)
        cat_counts[cat_key] += 1
        global_selected_titles.append(full_title)
        photo_map[item["link"]] = img
        verified_stories.append({
            "category": cat_key,
            "title": full_title,
            "summary": item["summary"],
            "link": item["link"],
        })

    # Second pass: backfill from overflow so every run delivers up to TARGET_TOTAL_CARDS (15)
    for item, img, full_title in overflow_pool:
        if len(verified_stories) >= TARGET_TOTAL_CARDS:
            break
        if any(is_same_event(full_title, prev_t) for prev_t in global_selected_titles):
            continue
        img_hash = compute_image_ahash(img)
        if img_hash in used_hashes:
            continue

        used_hashes.add(img_hash)
        global_selected_titles.append(full_title)
        photo_map[item["link"]] = img
        verified_stories.append({
            "category": item["category"],
            "title": full_title,
            "summary": item["summary"],
            "link": item["link"],
        })

    print(f"✅ {len(verified_stories)} viral Tamil Nadu & Kollywood stories verified (Target: {TARGET_TOTAL_CARDS}).")
    return verified_stories, photo_map


# ==============================================================================
# STAGE 5: PUBITY-STYLE ENGLISH-ONLY VIRAL HOOK REWRITER (GROQ)
# ==============================================================================
def build_rewrite_prompt(verified_stories: list[dict]) -> str:
    return f"""You are Head Editor for @_.star._.boy.___ (a viral Tamil Nadu & Kollywood Instagram page styled like Pubity).
Rewrite ALL {len(verified_stories)} stories below into complete, punchy, viral ENGLISH-ONLY Instagram headlines and return ONLY valid JSON: {{"drafts": [...]}}.

RULES:
1. Keep every story's exact `source_link` and `category`. Return ALL {len(verified_stories)} items.
2. ENGLISH ONLY: Translate ANY Tamil words or script (such as Cineulagam Tamil titles) into crisp, fluent English. Never output Tamil script or non-Latin characters.
3. NO TRAILING DOTS: Never end a headline or sentence with "..." or ellipsis. Write a complete grammatical headline (6-11 words) in Pubity uppercase style.
4. `caption`: 2 complete, high-curiosity English sentences (no trailing dots) + 1 viral comment-bait question + `"Follow @_.star._.boy.___ for daily Tamil & Kollywood viral updates"` + 5 Tamil/Kollywood hashtags including #StarBoy.
5. Never include website/channel names in the headline. Never invent facts.

STORIES:
{json.dumps(verified_stories, ensure_ascii=False)}

JSON FORMAT:
{{"drafts": [{{"category": "KOLLYWOOD_VIRAL", "source_link": "https://...", "headline": "COMPLETE UPPERCASE VIRAL HEADLINE", "caption": "2 complete sentences + question + CTA + #hashtags"}}]}}"""


def clean_publisher_suffix(title: str) -> str:
    cleaned = re.sub(
        r"\s*[\|\-–—]\s*(The Hindu|Cinema Express|Behindwoods|IndiaGlitz|Galatta|ChennaiList|Cineulagam|Only Kollywood|DT Next|Sony Music South|Think Music India|Sun TV|Polimer News|Thanthi TV|Times of India|Indian Express|Reddit|Instagram).*$",
        "",
        title,
        flags=re.IGNORECASE,
    )
    return clean_ellipsis_and_noise(cleaned)


def parse_drafts_json(raw_text: str) -> list:
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", raw_text, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"^```json\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
    match = re.search(r"\{[\s\S]*\}", cleaned)
    if match:
        cleaned = match.group(0)
    parsed = json.loads(cleaned)
    return parsed.get("drafts", []) if isinstance(parsed, dict) else []


def sanitize_drafts(drafts: list, valid_links: dict[str, dict]) -> list:
    fixed = []
    seen = set()
    for d in drafts:
        link = d.get("source_link", "").strip()
        if link not in valid_links or link in seen:
            continue
        seen.add(link)
        orig = valid_links[link]

        headline = force_english_only(clean_publisher_suffix(d.get("headline", ""))).upper().strip()
        if len(headline.split()) < 3:
            headline = force_english_only(clean_publisher_suffix(orig["title"])).upper().strip()
        if len(headline.split()) < 3:
            continue

        d["category"] = orig["category"]
        d["headline"] = headline
        d["caption"] = force_english_only(d.get("caption", ""))
        d["original_title"] = orig["title"]
        fixed.append(d)
    return fixed


def build_clean_fallback_drafts(verified_stories: list[dict]) -> list:
    drafts = []
    for story in verified_stories:
        cfg = CATEGORY_CONFIG[story["category"]]
        clean_title = force_english_only(clean_publisher_suffix(story["title"]))
        if len(clean_title.split()) < 3:
            continue
        headline = clean_ellipsis_and_noise(" ".join(clean_title.upper().split()[:10]))
        caption = (
            f"{clean_title}.\n\n"
            f"What's your reaction to this? Drop your thoughts below!\n"
            f"Follow @_.star._.boy.___ for daily Tamil & Kollywood viral updates {cfg['hashtags']}"
        )
        drafts.append({
            "category": story["category"],
            "source_link": story["link"],
            "headline": headline,
            "original_title": story["title"],
            "caption": caption,
        })
    return drafts


def rewrite_stories_with_groq(verified_stories: list[dict]) -> list[dict]:
    if not verified_stories:
        return []
    valid_links = {s["link"]: s for s in verified_stories}
    if not GROQ_API_KEY:
        return build_clean_fallback_drafts(verified_stories)

    # Process in 2 batches of up to 8 stories so Groq never truncates JSON when generating 15 cards
    all_drafts: list[dict] = []
    batch_size = 8
    for i in range(0, len(verified_stories), batch_size):
        chunk = verified_stories[i : i + batch_size]
        chunk_links = {s["link"]: s for s in chunk}
        prompt = build_rewrite_prompt(chunk)
        chunk_done = False

        for model_id in PREFERRED_GROQ_MODELS:
            try:
                resp = requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                    json={
                        "model": model_id,
                        "temperature": 0.45,
                        "max_tokens": 2600,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {
                                "role": "system",
                                "content": "Return ONLY valid JSON with key 'drafts'. Translate ALL Tamil script into fluent English. Never end headlines with '...'. Use ONLY English ASCII letters, numbers, and ₹.",
                            },
                            {"role": "user", "content": prompt},
                        ],
                    },
                    timeout=35,
                )
                if resp.status_code == 200:
                    drafts = sanitize_drafts(parse_drafts_json(resp.json()["choices"][0]["message"]["content"]), chunk_links)
                    if drafts:
                        all_drafts.extend(drafts)
                        chunk_done = True
                        break
            except Exception:
                pass

        if not chunk_done:
            all_drafts.extend(build_clean_fallback_drafts(chunk))

    return all_drafts if all_drafts else build_clean_fallback_drafts(verified_stories)


# ==============================================================================
# STAGE 6: PUBITY-STYLE 1080x1350 (4:5) VISUAL CARD RENDERER
# ==============================================================================
def load_condensed_bold_font(size: int):
    for path in [
        "/usr/share/fonts/truetype/liberation2/LiberationSansNarrow-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSansNarrow-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "C:/Windows/Fonts/impact.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ]:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def fit_cover_face_safe(img: Image.Image, target_w: int = CARD_WIDTH, target_h: int = CARD_HEIGHT) -> Image.Image:
    src_ratio = img.width / img.height
    dst_ratio = target_w / target_h
    if src_ratio > dst_ratio:
        new_h = target_h
        new_w = int(target_h * src_ratio)
        resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
        excess_w = new_w - target_w
        if excess_w <= 4:
            return resized.crop((0, 0, target_w, target_h))
        best_left = excess_w // 2
        best_score = -1.0
        for left in (excess_w // 2, excess_w // 4, (3 * excess_w) // 4):
            crop_box = resized.crop((left, 0, left + target_w, int(target_h * 0.55)))
            score = ImageStat.Stat(crop_box.convert("L")).stddev[0]
            if left == excess_w // 2:
                score *= 1.08
            if score > best_score:
                best_score = score
                best_left = left
        return resized.crop((best_left, 0, best_left + target_w, target_h))
    else:
        new_w = target_w
        new_h = int(target_w / src_ratio)
        resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
        top = int((new_h - target_h) * 0.08)
        return resized.crop((0, top, target_w, top + target_h))


def render_news_card(draft: dict, raw_photo: Image.Image, index: int) -> str | None:
    W, H = CARD_WIDTH, CARD_HEIGHT
    headline = force_english_only(draft.get("headline", "")).upper().strip()
    if not headline or raw_photo is None:
        return None

    # 1. Full-bleed 4:5 portrait photo with subtle contrast & vibrancy pop
    canvas = fit_cover_face_safe(raw_photo, W, H)
    canvas = ImageEnhance.Contrast(canvas).enhance(1.10)
    canvas = ImageEnhance.Color(canvas).enhance(1.06)

    # 2. Smooth deep-black gradient fade across bottom 48% (Pubity style)
    gradient = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    g_draw = ImageDraw.Draw(gradient)
    fade_start = int(H * 0.48)
    for y in range(fade_start, H):
        progress = (y - fade_start) / (H - fade_start)
        alpha = int(min(252, (progress ** 1.35) * 255))
        g_draw.line([(0, y), (W, y)], fill=(5, 7, 10, alpha))

    canvas = Image.alpha_composite(canvas.convert("RGBA"), gradient)

    # 3. Dynamic condensed white headline sizing & line wrapping
    words_len = len(headline)
    font_size = 76 if words_len <= 42 else (66 if words_len <= 64 else 58)
    wrap_width = 21 if font_size == 76 else (24 if font_size == 66 else 27)
    headline_font = load_condensed_bold_font(font_size)
    watermark_font = load_condensed_bold_font(34)

    wrapped_lines = textwrap.wrap(headline, width=wrap_width)[:4]
    line_height = int(font_size * 1.12)
    block_height = len(wrapped_lines) * line_height
    bottom_margin = 95
    headline_top = H - bottom_margin - block_height

    # 4. Crisp drop-shadow layer for maximum legibility
    shadow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    s_draw = ImageDraw.Draw(shadow_layer)
    curr_y = headline_top
    for line in wrapped_lines:
        bbox = s_draw.textbbox((0, 0), line, font=headline_font)
        line_w = bbox[2] - bbox[0]
        x = (W - line_w) // 2
        s_draw.text((x, curr_y + 4), line, font=headline_font, fill=(0, 0, 0, 210))
        curr_y += line_height
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=6))
    canvas = Image.alpha_composite(canvas, shadow_layer)

    draw = ImageDraw.Draw(canvas)

    # 5. Thin horizontal white divider + centered 'SB' monogram watermark
    div_y = headline_top - 34
    brand_mark = "SB"
    m_bbox = draw.textbbox((0, 0), brand_mark, font=watermark_font)
    mark_w = m_bbox[2] - m_bbox[0]
    mark_h = m_bbox[3] - m_bbox[1]
    center_x = W // 2
    gap = (mark_w // 2) + 22
    line_span = 250

    draw.line([(center_x - line_span, div_y), (center_x - gap, div_y)], fill=(255, 255, 255, 190), width=2)
    draw.line([(center_x + gap, div_y), (center_x + line_span, div_y)], fill=(255, 255, 255, 190), width=2)
    draw.text((center_x - (mark_w // 2), div_y - (mark_h // 2) - 4), brand_mark, font=watermark_font, fill=(255, 255, 255, 235))

    # 6. Centered pure-white bold uppercase headline
    curr_y = headline_top
    for line in wrapped_lines:
        bbox = draw.textbbox((0, 0), line, font=headline_font)
        line_w = bbox[2] - bbox[0]
        x = (W - line_w) // 2
        draw.text((x, curr_y), line, font=headline_font, fill=(255, 255, 255, 255))
        curr_y += line_height

    out_path = os.path.join(OUTPUT_DIR, f"starboy_card_{index}.png")
    canvas.convert("RGB").save(out_path, "PNG", optimize=True)
    return out_path


def send_to_telegram(image_path: str, draft: dict, index: int) -> bool:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return False
    caption_text = (
        f"🔥 #{index} | [{draft.get('category', 'VIRAL')}]\n\n"
        f"{draft.get('caption', '')}\n\n"
        f"🔗 Source: {draft.get('source_link', '')}"
    )[:1020]
    reply_markup = {"inline_keyboard": [[{"text": f"✅ Approve #{index}", "callback_data": f"approve_{index}"}]]}

    try:
        with open(image_path, "rb") as photo_file:
            resp = requests.post(
                f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto",
                data={"chat_id": TELEGRAM_CHAT_ID, "caption": caption_text, "reply_markup": json.dumps(reply_markup)},
                files={"photo": photo_file},
                timeout=20,
            )
        if resp.status_code == 200:
            return True
    except Exception as e:
        print(f"⚠️ Telegram send failed: {e}")
    return False


def main():
    t0 = time.time()
    history = load_history()

    verified_stories, photo_map = discover_photo_verified_stories(history)
    drafts = rewrite_stories_with_groq(verified_stories)

    sent_count = 0
    batch_records = []

    for draft in drafts:
        if sent_count >= TARGET_TOTAL_CARDS:
            break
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
            history["urls"].append(normalize_url(src))
            history["titles"].append(draft.get("original_title") or draft.get("headline", ""))
            batch_records.append({"index": next_idx, **draft})
        time.sleep(0.6)

    with open(PENDING_FILE, "w", encoding="utf-8") as f:
        json.dump(batch_records, f, indent=2, ensure_ascii=False)

    save_history(history)
    print(f"🚀 Sent {sent_count} Pubity-style English-only Tamil viral cards in {round(time.time() - t0, 1)}s!")


if __name__ == "__main__":
    main()
