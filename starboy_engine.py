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
# CONFIGURATION & SECRETS (v22: AUTO GROQ MODEL DISCOVERY + CLEAN BODY + 10 CARDS)
# ==============================================================================
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "").strip()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()

HISTORY_FILE = "history.json"
PENDING_FILE = "pending_batch.json"
OUTPUT_DIR = "output_cards"
os.makedirs(OUTPUT_DIR, exist_ok=True)

TARGET_TOTAL_CARDS = 10
MAX_CARDS_PER_DOMAIN = 4
MAX_ARTICLE_AGE_HOURS = 36
CARD_WIDTH = 1080
CARD_HEIGHT = 1350  # 4:5 Full-Screen Instagram Portrait (Pubity style)

FALLBACK_GROQ_MODELS = [
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "meta-llama/llama-4-scout-17b-16e-instruct",
]

GOOGLE_TRENDS_INDIA_RSS = "https://trends.google.com/trending/rss?geo=IN"

# 1. Direct Live Scraping of All Requested Tamil, Cinema & World Portals (No Behindwoods)
DIRECT_PORTAL_PAGES = [
    {
        "url": "https://www.dailythanthi.com/cinema/cinemanews",
        "domain": "dailythanthi.com",
        "skip_paths": ("/cinemanews", "/tag/", "/category/", "/videos", "/photos"),
        "boost": 130.0,
    },
    {
        "url": "https://cineulagam.com/popular",
        "domain": "cineulagam.com",
        "skip_paths": ("/popular", "/tag/", "/category/", "/author/", "/page/", "/videos", "/photos"),
        "boost": 125.0,
    },
    {
        "url": "https://www.onlykollywood.com/",
        "domain": "onlykollywood.com",
        "skip_paths": ("/category/", "/tag/", "/author/", "/page/", "/movie-reviews/"),
        "boost": 125.0,
    },
    {
        "url": "https://www.galatta.com/tamil/news/",
        "domain": "galatta.com",
        "skip_paths": ("/tamil/news", "/tag/", "/category/", "/videos", "/photos"),
        "boost": 120.0,
    },
    {
        "url": "https://www.indiaglitz.com/tamil",
        "domain": "indiaglitz.com",
        "skip_paths": ("/tamil", "/tag/", "/category/", "/videos", "/photos", "/reviews"),
        "boost": 115.0,
    },
    {
        "url": "https://www.cinemaexpress.com/tamil",
        "domain": "cinemaexpress.com",
        "skip_paths": ("/tamil", "/tag/", "/author/", "/collection/"),
        "boost": 115.0,
    },
    {
        "url": "https://www.dtnext.in/cinema",
        "domain": "dtnext.in",
        "skip_paths": ("/cinema", "/chennai", "/tamilnadu", "/tag/", "/author/"),
        "boost": 115.0,
    },
    {
        "url": "https://www.dtnext.in/news/tamilnadu",
        "domain": "dtnext.in",
        "skip_paths": ("/cinema", "/chennai", "/tamilnadu", "/tag/", "/author/"),
        "boost": 125.0,
    },
    {
        "url": "https://www.dtnext.in/chennai",
        "domain": "dtnext.in",
        "skip_paths": ("/cinema", "/chennai", "/tamilnadu", "/tag/", "/author/"),
        "boost": 120.0,
    },
    {
        "url": "https://news7tamil.live/",
        "domain": "news7tamil.live",
        "skip_paths": ("/category/", "/tag/", "/author/", "/page/", "/live-tv"),
        "boost": 125.0,
    },
    {
        "url": "https://chennailist.com/",
        "domain": "chennailist.com",
        "skip_paths": ("/category/", "/tag/", "/author/", "/page/"),
        "boost": 120.0,
    },
]

# 2. Unified Tavily Discovery Jobs (Behindwoods completely excluded)
TAVILY_SEARCH_JOBS = [
    {
        "query": "Tamil cinema Kollywood trending viral movie update teaser trailer box office",
        "domains": ["dailythanthi.com", "onlykollywood.com", "galatta.com", "indiaglitz.com", "cinemaexpress.com", "cineulagam.com"],
        "topic": "general",
        "max_results": 12,
    },
    {
        "query": "Tamil Nadu Chennai trending viral news today",
        "domains": ["dtnext.in", "news7tamil.live", "dailythanthi.com", "chennailist.com"],
        "topic": "general",
        "max_results": 10,
    },
    {
        "query": "site:instagram.com Tamil cinema Kollywood Chennai viral post reel",
        "domains": ["instagram.com"],
        "topic": "general",
        "max_results": 8,
    },
    {
        "query": "trending viral world news cinema cricket sports breaking today",
        "domains": ["dtnext.in", "news7tamil.live", "indianexpress.com", "indiatoday.in"],
        "topic": "news",
        "max_results": 6,
    },
    {
        "query": "r/kollywood OR r/Chennai viral trending Tamil update",
        "domains": ["reddit.com"],
        "topic": "general",
        "max_results": 6,
    },
]

# 3. High-Volume Tamil Cinema & Music YouTube Feeds
TAMIL_YOUTUBE_FEEDS = [
    "https://www.youtube.com/feeds/videos.xml?channel_id=UCn4rEMqKtwBQ6-oEwbd4PcA",  # Sony Music South
    "https://www.youtube.com/feeds/videos.xml?channel_id=UC4zWG9LccdWGUlF77LZ8toA",  # Think Music India
    "https://www.youtube.com/feeds/videos.xml?channel_id=UCBnxEdpoZhmSCGU1Qz_2cQA",  # Sun TV
]

# 4. Unified RSS Feeds
UNIFIED_RSS_FEEDS = [
    "https://www.cinemaexpress.com/feed",
    "https://www.onlykollywood.com/feed/",
    "https://chennailist.com/feed/",
    "https://indianexpress.com/section/entertainment/tamil/feed/",
    "https://indianexpress.com/section/cities/chennai/feed/",
    "https://www.thehindu.com/news/national/tamil-nadu/feeder/default.rss",
    "https://indianexpress.com/section/world/feed/",
]

CATEGORY_HASHTAGS = {
    "KOLLYWOOD_VIRAL": "#Kollywood #TamilCinema #Chennai #TrendingTamil #StarBoy",
    "TN_TRENDING": "#TamilNadu #Chennai #TNNews #ChennaiUpdates #StarBoy",
    "SPORTS_VIRAL": "#Cricket #CSK #TeamIndia #SportsNews #StarBoy",
    "INSTAGRAM_TN_BUZZ": "#TamilReels #ChennaiTrending #KollywoodBuzz #TamilMemes #StarBoy",
    "WORLD_VIRAL": "#WorldNews #TrendingNow #BreakingNews #GlobalUpdates #StarBoy",
}

BLOCKED_DOMAINS = ("behindwoods.com",)

SERIAL_AND_JUNK_PATTERNS = [
    "serial", "mega serial", "tv show", "episode", "promo", "suntv serial",
    "vijay tv", "zee tamil", "colors tamil", "kalaignar tv",
    "ethirneechal", "siragadikka aasai", "kayal", "pandian stores",
    "singapenne", "mahanadhi", "baakiyalakshmi", "ayyanar thunai",
    "karthigai deepam", "anna serial", "sandhya raagam", "ninaithale inikkum",
    "marumagal", "moondru mudichu", "lakshmi", "sundari", "vanathai pola",
    "inaaya", "chinna marumagal", "panivizhum malarvanam", "malli",
    "bigg boss", "cooku with comali", "super singer",
    "சீரியல்", "எதிர்நீச்சல்", "சிறகடிக்க ஆசை", "கயல்", "பாண்டியன் ஸ்டோர்ஸ்",
    "சிங்கப்பெண்ணே", "மகாநதி", "பாக்கியலட்சுமி", "கார்த்திகை தீபம்", "பிக் பாஸ்",
    "horoscope", "panchang", "gold rate", "silver rate", "petrol price",
    "diesel price", "tender", "e-tender", "corrigendum", "gazette",
    "review meeting held", "grievance day", "awareness camp", "memorandum submitted",
    "weekly discussion", "megathread", "daily discussion", "mod post",
    "telugu", "tollywood", "hyderabad", "andhra", "mahesh babu", "allu arjun",
    "prabhas", "jr ntr", "ram charan", "nani", "balakrishna",
]

BOILERPLATE_PARAGRAPH_PATTERNS = (
    "account subscription", "premium stories", "unlock these with",
    "the view from india", "first day first show", "today's cache",
    "copyright", "all rights reserved", "follow us on", "subscribe",
    "cookie", "updated on :", "published on :", "copied", "read more",
    "click here", "join our whatsapp", "telegram channel", "download app",
)

OLD_YEAR_REGEX = re.compile(r"\b(201[0-9]|202[0-5])\b")
TAMIL_CHAR_REGEX = re.compile(r"[\u0B80-\u0BFF]")

TRUSTED_PORTAL_DOMAINS = (
    "dailythanthi.com", "cineulagam.com", "onlykollywood.com",
    "galatta.com", "indiaglitz.com", "cinemaexpress.com", "dtnext.in",
    "news7tamil.live", "chennailist.com",
)

CINEMA_KEYWORDS = {
    "movie", "film", "cinema", "kollywood", "teaser", "trailer", "first look",
    "glimpse", "audio launch", "box office", "crore", "director", "actor",
    "actress", "ott", "netflix", "prime video", "hotstar", "song", "album",
    "rajinikanth", "thalaivar", "kamal", "vijay", "thalapathy", "ajith", "ak",
    "suriya", "dhanush", "sivakarthikeyan", "simbu", "str", "karthi", "vikram",
    "vijay sethupathi", "pradeep ranganathan", "anirudh", "ar rahman", "yuvan",
    "lokesh", "nelson", "atlee", "vetrimaaran", "nayanthara", "trisha", "samantha",
    "படம்", "சினிமா", "டீசர்", "ட்ரெய்லர்", "பாக்ஸ் ஆபிஸ்", "வசூல்", "இயக்குனர்", "நடிகர்",
}

SPORTS_KEYWORDS = {
    "cricket", "ipl", "csk", "dhoni", "ruturaj", "sanju samson", "chepauk",
    "kohli", "rohit", "odi", "t20", "test", "world cup", "auction", "wicket",
    "century", "match", "stadium", "football", "chess", "gukesh", "olympics",
    "கிரிக்கெட்", "ஐபிஎல்", "தோனி", "போட்டி",
}

TN_KEYWORDS = {
    "tamil nadu", "tamilnadu", "chennai", "coimbatore", "madurai", "trichy",
    "salem", "tirunelveli", "vellore", "stalin", "dmk", "udhayanidhi",
    "edappadi", "admk", "aiadmk", "tvk", "seeman", "ntk", "annamalai",
    "cm vijay", "assembly", "metro", "rain", "weather", "school", "college",
    "தமிழ்நாடு", "சென்னை", "கோவை", "மதுரை", "ஸ்டாலின்", "திமுக", "அதிமுக", "தவெக",
}

TAMIL_VIRAL_KEYWORDS = CINEMA_KEYWORDS | SPORTS_KEYWORDS | TN_KEYWORDS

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
    "Accept-Language": "en-US,en;q=0.9,ta;q=0.8",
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
# CONTENT-BASED AUTO-CATEGORIZER & TEXT CLEANING
# ==============================================================================
def classify_story_by_content(title: str, body: str, link: str) -> str:
    lower_link = link.lower()
    if "instagram.com" in lower_link:
        return "INSTAGRAM_TN_BUZZ"

    combined = f"{title} {body[:260]}".lower()
    cinema_hits = sum(1 for kw in CINEMA_KEYWORDS if kw in combined)
    sports_hits = sum(1 for kw in SPORTS_KEYWORDS if kw in combined)
    tn_hits = sum(1 for kw in TN_KEYWORDS if kw in combined)

    if sports_hits >= 2 and sports_hits > cinema_hits:
        return "SPORTS_VIRAL"
    if tn_hits >= 1 and tn_hits >= cinema_hits:
        return "TN_TRENDING"
    if cinema_hits >= 1:
        return "KOLLYWOOD_VIRAL"
    if any(d in lower_link for d in ("chennailist.com", "dtnext.in", "news7tamil.live", "dailythanthi.com")):
        return "TN_TRENDING"
    return "WORLD_VIRAL"


def clean_ellipsis_and_noise(text: str) -> str:
    t = html.unescape(text or "").strip()
    t = re.sub(
        r"Updated on\s*:\s*\d{1,2}\s+[A-Za-z]+\s+\d{4},?\s*\d{1,2}:\d{2}\s*(?:am|pm)?\s*(?:Copied)?",
        " ",
        t,
        flags=re.IGNORECASE,
    )
    t = re.sub(r"(\s*[\.…]{2,}\s*)+$", "", t)
    t = re.sub(r"\s*[\.…]{3,}\s*", " ", t)
    t = re.sub(r"[\s:;,\-–—]+$", "", t)
    return re.sub(r"\s+", " ", t).strip()


def contains_tamil_script(text: str) -> bool:
    return bool(TAMIL_CHAR_REGEX.search(text or ""))


def is_clean_english_sentence(text: str, min_words: int = 4) -> bool:
    if not text or contains_tamil_script(text):
        return False
    if re.search(r'["\']\s*,', text) or text.count('"') % 2 != 0:
        return False
    alpha_words = re.findall(r"\b[A-Za-z]{2,}\b", text)
    return len(alpha_words) >= min_words


def force_english_only(text: str) -> str:
    cleaned = clean_ellipsis_and_noise(text)
    cleaned = re.sub(r"[^\x00-\x7F₹‘’“”–—]+", " ", cleaned)
    return clean_ellipsis_and_noise(cleaned)


def make_complete_short_headline(clean_title: str, max_words: int = 11) -> str:
    for sep in (" | ", " - ", " – ", " — "):
        if sep in clean_title:
            parts = [p.strip() for p in clean_title.split(sep) if len(p.strip().split()) >= 4]
            if parts:
                clean_title = max(parts, key=lambda s: len(s.split()) if len(s.split()) <= max_words else 0) or parts[0]
                break
    words = clean_title.split()
    if len(words) <= max_words:
        return clean_title.upper()
    if ";" in clean_title:
        first_clause = clean_title.split(";")[0].strip()
        if len(first_clause.split()) >= 4:
            return first_clause.upper()
    return " ".join(words[:max_words]).upper()


def normalize_url(url: str) -> str:
    try:
        p = urlparse(url.strip())
        query = p.query if "youtube.com" in p.netloc.lower() else ""
        return urlunparse((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), "", query, ""))
    except Exception:
        return url.strip()


def get_domain_key(url: str) -> str:
    return urlparse(url).netloc.lower().replace("www.", "").replace("tamil.", "")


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


def is_valid_story(title: str, summary: str, link: str) -> bool:
    lower_link = link.lower()
    if any(b in lower_link for b in BLOCKED_DOMAINS):
        return False
    combined = f"{title} {summary} {link}".lower()
    if any(bad in combined for bad in SERIAL_AND_JUNK_PATTERNS):
        return False
    if any(dom in lower_link for dom in TRUSTED_PORTAL_DOMAINS):
        return True
    return any(kw in combined for kw in TAMIL_VIRAL_KEYWORDS)


# ==============================================================================
# STAGE 1: UNIFIED COLLECTION FROM ALL PORTALS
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
            if not is_valid_story(title_text, "", full_href):
                continue

            seen_local.add(clean_href)
            results.append({
                "title": title_text[:200],
                "summary": "",
                "link": full_href,
                "age_hours": 1.5,
                "base_engagement": cfg["boost"],
                "rss_img": "",
            })
            if len(results) >= 10:
                break
        print(f"🔥 Direct Portal ({domain}): collected {len(results)} stories")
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
        print(f"🔎 Tavily ({job['domains'][0]}): collected {len(raw_results)} stories")

        for idx, r in enumerate(raw_results):
            link = r.get("url", "").strip()
            title = clean_ellipsis_and_noise(r.get("title", ""))
            summary = clean_ellipsis_and_noise(re.sub(r"\s+", " ", r.get("content", "")))[:450]
            if not link or not title or OLD_YEAR_REGEX.search(title):
                continue
            if not is_valid_story(title, summary, link):
                continue

            page_images = r.get("images") or []
            first_img = page_images[0] if page_images and isinstance(page_images[0], str) else ""
            if not first_img and idx < len(top_images) and isinstance(top_images[idx], str):
                first_img = top_images[idx]

            is_social = any(d in link.lower() for d in ("instagram.com", "reddit.com"))
            results.append({
                "title": title[:200],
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
            if not is_valid_story(title, "", link):
                continue

            views = 0
            stats = getattr(entry, "media_statistics", None)
            if isinstance(stats, dict):
                views = int(stats.get("views", 0) or 0)
            views_per_hour = views / max(1.0, age_hours)
            viral_bonus = min(125.0, math.log10(max(10, views_per_hour)) * 24.0)

            results.append({
                "title": title[:200],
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
            clean_summary = clean_ellipsis_and_noise(raw_summary)[:450]
            if not link or not title or OLD_YEAR_REGEX.search(title):
                continue
            if not is_valid_story(title, clean_summary, link):
                continue

            results.append({
                "title": title[:200],
                "summary": clean_summary,
                "link": link,
                "age_hours": age_hours,
                "base_engagement": 50.0,
                "rss_img": extract_rss_entry_image(entry, link),
            })
    except Exception:
        pass
    return results


# ==============================================================================
# STAGE 2 & 3: VIRAL VELOCITY RANKING & DEDUPLICATION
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
        if any(entity_counts[ent] >= 2 for ent in matched_entities):
            continue
        selected.append(item)
        for ent in matched_entities:
            entity_counts[ent] += 1
        if len(selected) >= max_keep:
            break
    return selected


# ==============================================================================
# STAGE 4: PHOTO + CLEAN ARTICLE BODY EXTRACTION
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


def extract_article_details_from_html(html_text: str, fallback_title: str, fallback_summary: str) -> tuple[str, str]:
    full_title = fallback_title
    og_t = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']', html_text, re.IGNORECASE)
    if not og_t:
        og_t = re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:title["\']', html_text, re.IGNORECASE)
    if og_t:
        cand = clean_ellipsis_and_noise(og_t.group(1))
        if len(cand) >= len(full_title) and not OLD_YEAR_REGEX.search(cand):
            full_title = cand[:220]

    og_desc = ""
    og_d = re.search(r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\']([^"\']+)["\']', html_text, re.IGNORECASE)
    if not og_d:
        og_d = re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:description["\']', html_text, re.IGNORECASE)
    if og_d:
        og_desc = clean_ellipsis_and_noise(og_d.group(1))

    body_zone = re.sub(r"<(header|nav|footer|aside|script|style)[^>]*>[\s\S]*?</\1>", " ", html_text, flags=re.IGNORECASE)
    paragraphs = re.findall(r"<p[^>]*>([\s\S]*?)</p>", body_zone, re.IGNORECASE)
    clean_paras = []
    for p in paragraphs:
        txt = clean_ellipsis_and_noise(re.sub(r"<[^>]+>", " ", p))
        low = txt.lower()
        if len(txt) < 60:
            continue
        if any(bp in low for bp in BOILERPLATE_PARAGRAPH_PATTERNS):
            continue
        clean_paras.append(txt)
        if len(" ".join(clean_paras)) >= 600:
            break

    if clean_paras:
        full_body = " ".join(clean_paras)[:700]
    elif len(og_desc) >= 40:
        full_body = og_desc[:550]
    else:
        full_body = fallback_summary

    return full_title, full_body


def fetch_exact_article_photo_and_body(item: dict) -> tuple[Image.Image | None, str, str]:
    full_title = item["title"]
    full_body = item.get("summary", "")
    article_url = item["link"]

    if "youtube.com" in article_url:
        rss_img = item.get("rss_img", "").strip()
        img = download_verified_article_image(rss_img) if rss_img else None
        if img is None and "maxresdefault.jpg" in rss_img:
            img = download_verified_article_image(rss_img.replace("maxresdefault.jpg", "hqdefault.jpg"))
        return img, full_title, full_body

    try:
        resp = requests.get(article_url, headers=HEADERS, timeout=9, allow_redirects=True)
        if resp.status_code != 200:
            return None, full_title, full_body
        final_url = resp.url
        html_text = resp.text

        full_title, full_body = extract_article_details_from_html(html_text, full_title, full_body)

        if not is_valid_story(full_title, full_body, final_url):
            return None, full_title, full_body

        rss_img = item.get("rss_img", "").strip()
        if rss_img:
            img = download_verified_article_image(rss_img)
            if img is not None:
                return img, full_title, full_body

        patterns = [
            r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
            r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)["\']',
        ]
        for pat in patterns:
            for match in re.findall(pat, html_text, re.IGNORECASE):
                img = download_verified_article_image(urljoin(final_url, match.strip()))
                if img is not None:
                    return img, full_title, full_body
    except Exception:
        pass
    return None, full_title, full_body


def discover_photo_verified_stories(history: dict) -> tuple[list[dict], dict[str, Image.Image]]:
    live_trends = fetch_live_google_trends_tokens()
    print("⚡ Collecting trending stories across all portals...")

    seen_urls = set(history.get("urls", []))
    past_titles = history.get("titles", [])

    futures = []
    with ThreadPoolExecutor(max_workers=20) as executor:
        for p_cfg in DIRECT_PORTAL_PAGES:
            futures.append(executor.submit(_fetch_direct_portal_page, p_cfg))
        for job in TAVILY_SEARCH_JOBS:
            futures.append(executor.submit(_fetch_tavily_job, job))
        for yt_url in TAMIL_YOUTUBE_FEEDS:
            futures.append(executor.submit(_fetch_youtube_viral_feed, yt_url))
        for rss_url in UNIFIED_RSS_FEEDS:
            futures.append(executor.submit(_fetch_single_rss, rss_url))

    raw_pool: list[dict] = []
    seen_batch_urls = set(seen_urls)
    all_titles_tokens: Counter = Counter()

    for future in futures:
        for item in future.result():
            norm_link = normalize_url(item["link"])
            if norm_link in seen_batch_urls:
                continue
            if any(is_same_event(item["title"], old_t) for old_t in past_titles):
                continue
            seen_batch_urls.add(norm_link)
            raw_pool.append(item)
            for w in tokenize_title(item["title"]):
                all_titles_tokens[w] += 1

    for it in raw_pool:
        it["trend_score"] = score_item_velocity(it, all_titles_tokens, live_trends)
    raw_pool.sort(key=lambda x: x["trend_score"], reverse=True)

    photo_check_pool = cluster_and_dedupe_candidates(raw_pool, max_keep=TARGET_TOTAL_CARDS * 5)
    if not photo_check_pool:
        return [], {}

    with ThreadPoolExecutor(max_workers=12) as img_exec:
        fetched_results = list(img_exec.map(fetch_exact_article_photo_and_body, photo_check_pool))

    verified_stories: list[dict] = []
    photo_map: dict[str, Image.Image] = {}
    used_hashes: set[str] = set()
    domain_counts: Counter = Counter()
    global_selected_titles: list[str] = []

    for item, (img, full_title, full_body) in zip(photo_check_pool, fetched_results):
        if len(verified_stories) >= TARGET_TOTAL_CARDS + 8:
            break
        if img is None:
            continue
        dom_key = get_domain_key(item["link"])
        if domain_counts[dom_key] >= MAX_CARDS_PER_DOMAIN:
            continue
        if any(is_same_event(full_title, prev_t) for prev_t in global_selected_titles):
            continue
        img_hash = compute_image_ahash(img)
        if img_hash in used_hashes:
            continue

        detected_category = classify_story_by_content(full_title, full_body, item["link"])
        used_hashes.add(img_hash)
        domain_counts[dom_key] += 1
        global_selected_titles.append(full_title)
        photo_map[item["link"]] = img
        verified_stories.append({
            "category": detected_category,
            "title": full_title,
            "article_details": full_body,
            "link": item["link"],
        })

    print(f"✅ Verified {len(verified_stories)} candidate stories across {len(domain_counts)} portals.")
    return verified_stories, photo_map


# ==============================================================================
# STAGE 5: DYNAMIC GROQ MODEL DISCOVERY + ENGLISH TRANSLATION + PUBITY HOOKS
# ==============================================================================
def get_available_groq_models() -> list[str]:
    """Queries Groq's live /models endpoint so deprecated model IDs never cause HTTP 404s."""
    if not GROQ_API_KEY:
        return []
    try:
        resp = requests.get(
            "https://api.groq.com/openai/v1/models",
            headers={"Authorization": f"Bearer {GROQ_API_KEY}"},
            timeout=15,
        )
        if resp.status_code == 200:
            models = resp.json().get("data", [])
            skip_terms = ("whisper", "guard", "tts", "playai", "embed", "safeguard")
            chat_models = [
                m["id"]
                for m in models
                if m.get("id") and not any(s in m["id"].lower() for s in skip_terms)
            ]
            priority_order = ("70b", "32b", "120b", "qwen", "llama-4", "llama-3", "gemma", "mistral", "8b")
            chat_models.sort(
                key=lambda mid: next((i for i, k in enumerate(priority_order) if k in mid.lower()), 99)
            )
            if chat_models:
                print(f"🤖 Active Groq models detected: {chat_models[:4]}")
                return chat_models[:4]
        else:
            print(f"⚠️ Groq /models HTTP {resp.status_code}: {resp.text[:140]}")
    except Exception as e:
        print(f"⚠️ Groq /models lookup failed: {str(e)[:90]}")
    return FALLBACK_GROQ_MODELS


def build_rewrite_prompt(verified_stories: list[dict]) -> str:
    return f"""You are Head Editor for @_.star._.boy.___ (a viral Tamil Nadu & Kollywood Instagram page styled like Pubity).
Process ALL {len(verified_stories)} stories below and return ONLY valid JSON: {{"drafts": [...]}}.

CRITICAL RULES:
1. Keep every story's exact `source_link`. Return ALL {len(verified_stories)} stories.
2. AUTO-CATEGORIZE BY NEWS CONTENT: Choose `category` strictly from:
   - `"KOLLYWOOD_VIRAL"` (Cinema, actors, trailers, box office, music)
   - `"TN_TRENDING"` (Tamil Nadu & Chennai news, politics, wildlife, weather, civic events)
   - `"SPORTS_VIRAL"` (Cricket, IPL, CSK, Indian & global sports)
   - `"INSTAGRAM_TN_BUZZ"` (Viral social media/Instagram trends)
   - `"WORLD_VIRAL"` (Major global or national breaking news)
3. MANDATORY ENGLISH TRANSLATION: Many `title` and `article_details` fields are in Tamil script. Translate the full story into crisp, natural English. NEVER leave Tamil script or broken half-translated fragments.
4. `headline` (SHORT COMPLETE CARD HOOK): Write a complete, punchy, grammatical uppercase English headline (6-11 words) in Pubity style. Never cut off mid-sentence, never end with `...`, and never include website names.
5. `caption` (DETAILED POST DESCRIPTION): Write a rich 3 to 4 sentence English news summary explaining the full context from `article_details` (who, what, numbers/dates, why it matters) + 1 engaging comment question + `"Follow @_.star._.boy.___ for daily Tamil & Kollywood viral updates"` + 5 relevant hashtags including #StarBoy.
6. Exclude TV serial news if any. Never invent facts.

STORIES:
{json.dumps(verified_stories, ensure_ascii=False)}

JSON FORMAT:
{{"drafts": [{{"category": "TN_TRENDING", "source_link": "https://...", "headline": "COMPLETE SHORT UPPERCASE HEADLINE", "caption": "Detailed 3-4 sentence English news description + question + CTA + #hashtags"}}]}}"""


def clean_publisher_suffix(title: str) -> str:
    cleaned = re.sub(
        r"\s*[\|\-–—]\s*(Daily Thanthi|DT Next|News7 Tamil|The Hindu|Cinema Express|IndiaGlitz|Galatta|ChennaiList|Cineulagam|Only Kollywood|Sony Music South|Think Music India|Sun TV|Polimer News|Thanthi TV|Times of India|Indian Express|Reddit|Instagram).*$",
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
    allowed_cats = set(CATEGORY_HASHTAGS.keys())
    for d in drafts:
        link = d.get("source_link", "").strip()
        if link not in valid_links or link in seen:
            continue
        seen.add(link)
        orig = valid_links[link]

        raw_h = clean_publisher_suffix(d.get("headline", ""))
        raw_c = clean_ellipsis_and_noise(d.get("caption", ""))

        if contains_tamil_script(raw_h) or contains_tamil_script(raw_c):
            continue

        headline = force_english_only(raw_h).upper().strip()
        caption = force_english_only(raw_c).strip()

        if not is_clean_english_sentence(headline, min_words=4) or not is_clean_english_sentence(caption, min_words=10):
            continue

        cat = d.get("category", "").strip().upper()
        d["category"] = cat if cat in allowed_cats else orig["category"]
        d["headline"] = headline
        d["caption"] = caption
        d["original_title"] = orig["title"]
        fixed.append(d)
    return fixed


def translate_single_story_with_groq(story: dict, active_models: list[str] | None = None) -> dict | None:
    if not GROQ_API_KEY:
        return None
    models_to_try = active_models or get_available_groq_models()
    prompt = build_rewrite_prompt([story])
    for model_id in models_to_try:
        try:
            resp = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={
                    "model": model_id,
                    "temperature": 0.35,
                    "max_tokens": 900,
                    "messages": [
                        {"role": "system", "content": "Return ONLY valid JSON with key 'drafts'. Translate Tamil into fluent English."},
                        {"role": "user", "content": prompt},
                    ],
                },
                timeout=30,
            )
            if resp.status_code == 200:
                res = sanitize_drafts(parse_drafts_json(resp.json()["choices"][0]["message"]["content"]), {story["link"]: story})
                if res:
                    return res[0]
            else:
                print(f"⚠️ Groq single ({model_id}) HTTP {resp.status_code}: {resp.text[:120]}")
        except Exception as e:
            print(f"⚠️ Groq single ({model_id}) error: {str(e)[:90]}")
        time.sleep(0.5)
    return None


def build_strict_english_fallback(verified_stories: list[dict], active_models: list[str] | None = None) -> list:
    drafts = []
    for story in verified_stories:
        if contains_tamil_script(story["title"]) or contains_tamil_script(story.get("article_details", "")):
            rescued = translate_single_story_with_groq(story, active_models)
            if rescued:
                drafts.append(rescued)
            continue

        tags = CATEGORY_HASHTAGS.get(story["category"], CATEGORY_HASHTAGS["KOLLYWOOD_VIRAL"])
        clean_title = force_english_only(clean_publisher_suffix(story["title"]))
        clean_body = force_english_only(story.get("article_details", ""))
        if not is_clean_english_sentence(clean_title, min_words=5):
            continue

        headline = make_complete_short_headline(clean_title, max_words=11)
        detail_para = clean_body if len(clean_body) > 45 else clean_title
        caption = (
            f"{clean_title}. {detail_para}\n\n"
            f"What's your take on this? Drop your thoughts below!\n"
            f"Follow @_.star._.boy.___ for daily Tamil & Kollywood viral updates {tags}"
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
    if not GROQ_API_KEY:
        print("⚠️ GROQ_API_KEY is empty! Using strict English fallback.")
        return build_strict_english_fallback(verified_stories)

    active_models = get_available_groq_models()
    all_drafts: list[dict] = []
    batch_size = 5
    for i in range(0, len(verified_stories), batch_size):
        if len(all_drafts) >= TARGET_TOTAL_CARDS:
            break
        chunk = verified_stories[i : i + batch_size]
        chunk_links = {s["link"]: s for s in chunk}
        prompt = build_rewrite_prompt(chunk)
        chunk_done = False

        for model_id in active_models:
            try:
                resp = requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                    json={
                        "model": model_id,
                        "temperature": 0.4,
                        "max_tokens": 2800,
                        "messages": [
                            {
                                "role": "system",
                                "content": "Return ONLY valid JSON with key 'drafts'. Auto-categorize based on content and translate ALL Tamil stories into complete, fluent English.",
                            },
                            {"role": "user", "content": prompt},
                        ],
                    },
                    timeout=40,
                )
                if resp.status_code == 200:
                    drafts = sanitize_drafts(parse_drafts_json(resp.json()["choices"][0]["message"]["content"]), chunk_links)
                    if drafts:
                        all_drafts.extend(drafts)
                        done_links = {d["source_link"] for d in drafts}
                        missed = [s for s in chunk if s["link"] not in done_links]
                        if missed:
                            all_drafts.extend(build_strict_english_fallback(missed, active_models))
                        chunk_done = True
                        break
                else:
                    print(f"⚠️ Groq batch ({model_id}) HTTP {resp.status_code}: {resp.text[:140]}")
            except Exception as e:
                print(f"⚠️ Groq batch ({model_id}) exception: {str(e)[:100]}")
            time.sleep(0.8)

        if not chunk_done:
            all_drafts.extend(build_strict_english_fallback(chunk, active_models))

    return all_drafts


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

    canvas = fit_cover_face_safe(raw_photo, W, H)
    canvas = ImageEnhance.Contrast(canvas).enhance(1.10)
    canvas = ImageEnhance.Color(canvas).enhance(1.06)

    gradient = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    g_draw = ImageDraw.Draw(gradient)
    fade_start = int(H * 0.48)
    for y in range(fade_start, H):
        progress = (y - fade_start) / (H - fade_start)
        alpha = int(min(252, (progress ** 1.35) * 255))
        g_draw.line([(0, y), (W, y)], fill=(5, 7, 10, alpha))

    canvas = Image.alpha_composite(canvas.convert("RGBA"), gradient)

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
    print(f"🚀 Sent {sent_count}/{TARGET_TOTAL_CARDS} complete English viral cards in {round(time.time() - t0, 1)}s!")


if __name__ == "__main__":
    main()
