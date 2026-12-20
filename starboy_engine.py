import calendar
import difflib
import html
import io
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlparse

import feedparser
import requests
from PIL import Image, ImageDraw, ImageFont

# ==============================================================================
# 1. CONFIGURATION & CONSTANTS
# ==============================================================================
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "").strip()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = str(os.getenv("TELEGRAM_CHAT_ID", "")).strip()

GITHUB_REPOSITORY = os.getenv("GITHUB_REPOSITORY", "nishanthselvakumar1302/starboy-bot").strip()
GITHUB_BRANCH = os.getenv("GITHUB_BRANCH", "main").strip()

OUTPUT_DIR = "output_cards"
HISTORY_FILE = "history.json"
PENDING_FILE = "pending_batch.json"
GITHUB_RAW_BASE = f"https://raw.githubusercontent.com/{GITHUB_REPOSITORY}/{GITHUB_BRANCH}/{OUTPUT_DIR}"

TARGET_BATCH_SIZE = 10
MAX_ARTICLE_AGE_HOURS = 36
MIN_IMG_WIDTH = 400
MIN_IMG_HEIGHT = 280
TITLE_SIMILARITY_THRESHOLD = 0.72
MAX_CONCURRENT_SCRAPES = 8
MAX_CARD_RETENTION_DAYS = 3

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# Kollywood & Tamil Nadu first batch quotas (sum = 10)
CATEGORIES = [
    "KOLLYWOOD_VIRAL",
    "TAMIL_NADU",
    "SPORTS",
    "MEMES_WHOLESOME",
]

CATEGORY_QUOTAS = {
    "KOLLYWOOD_VIRAL": 4,
    "TAMIL_NADU": 3,
    "SPORTS": 2,
    "MEMES_WHOLESOME": 1,
}

CATEGORY_TAGS = {
    "KOLLYWOOD_VIRAL": ("CINEMA UPDATE", "CINEMA BUZZ"),
    "TAMIL_NADU": ("TAMIL NADU", "TN BUZZ"),
    "SPORTS": ("SPORTS UPDATE", "SPORTS BUZZ"),
    "MEMES_WHOLESOME": ("WHOLESOME", "VIRAL BUZZ"),
}

# ==============================================================================
# 2. STRICT FILTERS & BLOCKLISTS
# ==============================================================================
BLOCKED_DOMAINS = {
    "behindwoods.com",
    "www.behindwoods.com",
    "m.behindwoods.com",
}

BLOCKED_KEYWORDS = [
    # Blocked source & TV serial / astrology noise
    "behindwoods",
    "tv serial",
    "mega serial",
    "tamil serial",
    "sun tv serial",
    "vijay tv serial",
    "zee tamil",
    "ethirneechal",
    "siragadikka aasai",
    "baakiyalakshmi",
    "pandian stores",
    "mahanadhi",
    "kayal serial",
    "singapenne",
    "vanathai pola",
    "karthigai deepam",
    "chinna marumagal",
    "anna serial",
    "episode promo",
    "today episode",
    "trp rating",
    "trp chart",
    "rasipalan",
    "rasi palan",
    "horoscope",
    "astrology",
    "panchangam",
    "zodiac sign",
    # Graphic crime / NSFW / Instagram strike prevention
    "found dead",
    "dead body",
    "dead bodies",
    "corpse",
    "suicide",
    "commits suicide",
    "hangs self",
    "murder",
    "murdered",
    "hacked to death",
    "shot dead",
    "stabbed to death",
    "beheaded",
    "postmortem",
    "post-mortem",
    "autopsy",
    "rape",
    "raped",
    "sexual assault",
    "molest",
    "molestation",
    "pocso",
    "lynched",
    "nitrogen gas",
    "dead in hotel",
    "body recovered",
    "body found",
    "charred body",
    "fatal accident",
    "killed in crash",
    "arrested for murder",
    "dowry death",
]

BAD_IMAGE_URL_TOKENS = [
    "logo",
    "favicon",
    "sprite",
    "placeholder",
    "default-og",
    "default_image",
    "no-image",
    "noimage",
    "avatar",
    "icon-",
    "1x1",
    "pixel",
    "blank.",
    "badge",
]

BOILERPLATE_PHRASES = [
    "subscribe to",
    "read more:",
    "also read",
    "click here",
    "follow us on",
    "join our whatsapp",
    "join our telegram",
    "download the app",
    "all rights reserved",
    "copyright",
    "cookie policy",
    "privacy policy",
    "terms of use",
    "sign up for",
    "advertisement",
    "published by",
    "updated:",
    "share this article",
]

# ==============================================================================
# 3. KOLLYWOOD & TAMIL NADU FIRST SOURCES (RSS + TAVILY)
# ==============================================================================
RSS_FEEDS = [
    # Kollywood, South Cinema & Pop Culture (Top Priority)
    {
        "category": "KOLLYWOOD_VIRAL",
        "url": "https://www.cinemaexpress.com/stories.rss",
    },
    {
        "category": "KOLLYWOOD_VIRAL",
        "url": (
            "https://news.google.com/rss/search?q="
            "(Kollywood+OR+%22Tamil+cinema%22+OR+%22Tamil+movie%22+OR+Rajinikanth+OR+Vijay+OR+Ajith+OR+Suriya+OR+Dhanush+OR+Simbu+OR+Sivakarthikeyan)"
            "+-serial+-behindwoods+-murder+-dead+-suicide+when:1d&hl=en-IN&gl=IN&ceid=IN:en"
        ),
    },
    {
        "category": "KOLLYWOOD_VIRAL",
        "url": (
            "https://news.google.com/rss/search?q="
            "(%22box+office%22+OR+trailer+OR+teaser+OR+%22OTT+release%22)+(Tamil+OR+Kollywood+OR+Mollywood+OR+Tollywood+OR+Anime)"
            "+-serial+-behindwoods+when:1d&hl=en-IN&gl=IN&ceid=IN:en"
        ),
    },
    # Tamil Nadu & Chennai Local
    {
        "category": "TAMIL_NADU",
        "url": "https://www.thehindu.com/news/national/tamil-nadu/feeder/default.rss",
    },
    {
        "category": "TAMIL_NADU",
        "url": "https://timesofindia.indiatimes.com/rssfeeds/-2128816011.cms",
    },
    {
        "category": "TAMIL_NADU",
        "url": (
            "https://news.google.com/rss/search?q="
            "(Chennai+OR+%22Tamil+Nadu%22+OR+Coimbatore+OR+Madurai)+(metro+OR+weather+OR+CMRL+OR+festival+OR+tech+OR+update+OR+politics)"
            "+-murder+-dead+-suicide+-rape+-killed+when:1d&hl=en-IN&gl=IN&ceid=IN:en"
        ),
    },
    # Sports
    {
        "category": "SPORTS",
        "url": "https://timesofindia.indiatimes.com/rssfeeds/4719148.cms",
    },
    {
        "category": "SPORTS",
        "url": (
            "https://news.google.com/rss/search?q="
            "(Cricket+OR+IPL+OR+CSK+OR+%22Team+India%22+OR+Dhoni+OR+Kohli+OR+Gukesh+OR+F1)"
            "+when:1d&hl=en-IN&gl=IN&ceid=IN:en"
        ),
    },
    # Wholesome & Viral Culture
    {
        "category": "MEMES_WHOLESOME",
        "url": "https://www.goodnewsnetwork.org/category/news/feed/",
    },
    {
        "category": "MEMES_WHOLESOME",
        "url": (
            "https://news.google.com/rss/search?q="
            "(wholesome+OR+heartwarming+OR+%22viral+video%22)+(India+OR+Chennai+OR+Tamil+Nadu)"
            "+-dead+-murder+-accident+when:1d&hl=en-IN&gl=IN&ceid=IN:en"
        ),
    },
]

TAVILY_SEARCH_JOBS = [
    {
        "category": "KOLLYWOOD_VIRAL",
        "query": "Kollywood Tamil cinema latest movie announcement trailer teaser poster box office update today",
        "domains": [
            "cineulagam.com",
            "onlykollywood.com",
            "galatta.com",
            "indiaglitz.com",
            "cinemaexpress.com",
            "ottplay.com",
        ],
        "topic": "news",
        "max_results": 10,
    },
    {
        "category": "KOLLYWOOD_VIRAL",
        "query": "site:x.com Kollywood Tamil cinema movie update trailer announcement Chennai viral",
        "domains": ["x.com"],
        "topic": "general",
        "max_results": 6,
    },
    {
        "category": "TAMIL_NADU",
        "query": "Tamil Nadu Chennai trending city news weather metro events politics update today",
        "domains": [
            "dtnext.in",
            "chennailist.com",
            "dailythanthi.com",
            "news7tamil.live",
            "thehindu.com",
        ],
        "topic": "news",
        "max_results": 8,
    },
    {
        "category": "SPORTS",
        "query": "Team India cricket IPL CSK major match highlight update today",
        "domains": ["timesofindia.indiatimes.com", "indianexpress.com", "espn.in"],
        "topic": "news",
        "max_results": 6,
    },
    {
        "category": "MEMES_WHOLESOME",
        "query": "wholesome heartwarming viral story trending social media India today",
        "domains": ["goodnewsnetwork.org", "chennailist.com", "hindustantimes.com"],
        "topic": "news",
        "max_results": 5,
    },
]

# ==============================================================================
# 4. STORAGE, TEXT & VALIDATION HELPERS
# ==============================================================================
def load_json(path: str, default: Any) -> Any:
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default
    return default


def save_json(path: str, data: Any) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def normalize_text(text: str) -> str:
    text = html.unescape(text or "")
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def normalize_title_key(title: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s]", "", (title or "").lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def get_domain(url: str) -> str:
    try:
        return urlparse(url).netloc.lower().strip()
    except Exception:
        return ""


def is_blocked_content(url: str, title: str, text: str = "") -> bool:
    domain = get_domain(url)
    for blocked in BLOCKED_DOMAINS:
        if domain == blocked or domain.endswith("." + blocked):
            return True

    combined = f"{url} {title} {text}".lower()
    for kw in BLOCKED_KEYWORDS:
        if kw in combined:
            return True
    return False


def is_similar_title(title: str, existing_titles: list[str]) -> bool:
    key = normalize_title_key(title)
    if not key:
        return False
    for old in existing_titles:
        old_key = normalize_title_key(old)
        if not old_key:
            continue
        if key == old_key:
            return True
        if difflib.SequenceMatcher(None, key, old_key).ratio() >= TITLE_SIMILARITY_THRESHOLD:
            return True
    return False


def parse_timestamp_utc(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, time.struct_time):
        try:
            return datetime.fromtimestamp(calendar.timegm(value), tz=timezone.utc)
        except Exception:
            return None
    if isinstance(value, str):
        val = value.strip()
        try:
            dt = parsedate_to_datetime(val)
            return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass
        try:
            dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
            return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass
    return None


def is_within_max_age(published_dt: datetime | None, max_hours: int = MAX_ARTICLE_AGE_HOURS) -> bool:
    if published_dt is None:
        return True
    now_utc = datetime.now(timezone.utc)
    return (now_utc - published_dt) <= timedelta(hours=max_hours)


def classify_category(default_cat: str, title: str, body: str) -> str:
    text = f"{title} {body}".lower()
    if any(k in text for k in [
        "kollywood", "rajinikanth", "ajith", "vijay", "suriya", "dhanush", "kamal haasan",
        "simbu", "silambarasan", "sivakarthikeyan", "anirudh", "lokesh kanagaraj", "vetrimaaran",
        "mani ratnam", "nelson", "ar rahman", "box office", "trailer", "teaser", "first look",
        "audio launch", "tamil cinema", "movie", "film", "cinema", "tollywood", "mollywood",
        "bollywood", "hollywood", "anime", "k-drama", "ott release", "bigg boss tamil",
    ]):
        return "KOLLYWOOD_VIRAL"
    if any(k in text for k in [
        "cricket", "ipl", "csk", "rcb", "bcci", "odi", "t20", "test match", "kohli",
        "rohit sharma", "dhoni", "shubman gill", "ishan kishan", "football", "fifa",
        "premier league", "badminton", "chess", "gukesh", "f1", "formula 1", "tennis",
    ]):
        return "SPORTS"
    if any(k in text for k in [
        "chennai", "tamil nadu", "coimbatore", "madurai", "salem", "trichy", "srirangam",
        "dmk", "aiadmk", "tvk", "stalin", "annamalai", "cmrl", "tnpsc", "metrorail",
        "marina beach", "pondy", "puducherry",
    ]):
        return "TAMIL_NADU"
    if any(k in text for k in [
        "wholesome", "heartwarming", "rescued", "viral video", "internet loves",
        "melted hearts", "meme", "kindness", "good news", "adorable",
    ]):
        return "MEMES_WHOLESOME"
    return default_cat if default_cat in CATEGORIES else "TAMIL_NADU"


def cleanup_old_cards() -> None:
    if not os.path.isdir(OUTPUT_DIR):
        return
    cutoff = time.time() - (MAX_CARD_RETENTION_DAYS * 86400)
    for fname in os.listdir(OUTPUT_DIR):
        fpath = os.path.join(OUTPUT_DIR, fname)
        if os.path.isfile(fpath) and os.path.getmtime(fpath) < cutoff:
            try:
                os.remove(fpath)
            except OSError:
                pass


# ==============================================================================
# 5. HTML SCRAPER (STDLIB ONLY — OG:DESCRIPTION, CLEAN PARAGRAPHS & OG:IMAGE)
# ==============================================================================
class ArticleHTMLParser(HTMLParser):
    IGNORED_TAGS = {"script", "style", "noscript", "nav", "footer", "header", "aside"}

    def __init__(self, base_url: str):
        super().__init__()
        self.base_url = base_url
        self.og_image = ""
        self.twitter_image = ""
        self.og_description = ""
        self.meta_description = ""
        self.published_time = ""
        self.in_p = False
        self.ignored_depth = 0
        self.current_p: list[str] = []
        self.paragraphs: list[str] = []
        self.candidate_images: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if tag in self.IGNORED_TAGS:
            self.ignored_depth += 1
            return

        if tag == "meta":
            prop = attr_map.get("property", "").lower()
            name = attr_map.get("name", "").lower()
            content = attr_map.get("content", "").strip()
            if not content:
                return
            if prop in ("og:image", "og:image:secure_url") and not self.og_image:
                self.og_image = urljoin(self.base_url, content)
            elif name in ("twitter:image", "twitter:image:src") and not self.twitter_image:
                self.twitter_image = urljoin(self.base_url, content)
            elif prop == "og:description" and not self.og_description:
                self.og_description = normalize_text(content)
            elif name == "description" and not self.meta_description:
                self.meta_description = normalize_text(content)
            elif prop in ("article:published_time", "og:updated_time") or name in ("pubdate", "publishdate", "date"):
                if not self.published_time:
                    self.published_time = content

        elif tag == "img" and self.ignored_depth == 0:
            src = attr_map.get("data-src") or attr_map.get("src") or ""
            if src and not src.startswith("data:"):
                full_src = urljoin(self.base_url, src.strip())
                if not any(tok in full_src.lower() for tok in BAD_IMAGE_URL_TOKENS):
                    self.candidate_images.append(full_src)

        elif tag == "p" and self.ignored_depth == 0:
            self.in_p = True
            self.current_p = []

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in self.IGNORED_TAGS:
            self.ignored_depth = max(0, self.ignored_depth - 1)
        elif tag == "p" and self.in_p:
            self.in_p = False
            text = normalize_text("".join(self.current_p))
            low = text.lower()
            if len(text) >= 45 and not any(bp in low for bp in BOILERPLATE_PHRASES):
                self.paragraphs.append(text)
            self.current_p = []

    def handle_data(self, data: str) -> None:
        if self.in_p and self.ignored_depth == 0:
            self.current_p.append(data)


def scrape_article(item: dict[str, Any]) -> dict[str, Any]:
    url = item.get("url", "")
    if not url or "x.com/" in url.lower():
        return item

    try:
        resp = requests.get(
            url,
            headers={"User-Agent": USER_AGENT, "Accept-Language": "en-IN,en;q=0.9"},
            timeout=15,
            allow_redirects=True,
        )
        if resp.status_code != 200 or "text/html" not in resp.headers.get("Content-Type", "").lower():
            return item

        final_url = resp.url or url
        if is_blocked_content(final_url, item.get("title", "")):
            item["blocked"] = True
            return item

        parser = ArticleHTMLParser(final_url)
        parser.feed(resp.text[:250_000])

        item["url"] = final_url
        if not item.get("published_dt") and parser.published_time:
            item["published_dt"] = parse_timestamp_utc(parser.published_time)

        parts: list[str] = []
        if parser.og_description:
            parts.append(parser.og_description)
        elif parser.meta_description:
            parts.append(parser.meta_description)
        for p in parser.paragraphs[:5]:
            if p not in parts:
                parts.append(p)
        if parts:
            item["body"] = " ".join(parts)[:2400]

        img_candidates = [
            parser.og_image,
            parser.twitter_image,
            item.get("image_url", ""),
            *parser.candidate_images[:3],
        ]
        clean_imgs = []
        for u in img_candidates:
            if u and urlparse(u).scheme in ("http", "https"):
                if not any(tok in u.lower() for tok in BAD_IMAGE_URL_TOKENS):
                    if u not in clean_imgs:
                        clean_imgs.append(u)
        item["image_candidates"] = clean_imgs
        if clean_imgs:
            item["image_url"] = clean_imgs[0]

    except Exception:
        pass
    return item


# ==============================================================================
# 6. UNIFIED NEWS COLLECTION (RSS + TAVILY)
# ==============================================================================
def collect_rss_candidates() -> list[dict[str, Any]]:
    collected: list[dict[str, Any]] = []
    for feed_cfg in RSS_FEEDS:
        try:
            parsed = feedparser.parse(feed_cfg["url"], request_headers={"User-Agent": USER_AGENT})
            for entry in parsed.get("entries", [])[:12]:
                url = (entry.get("link") or "").strip()
                title = normalize_text(entry.get("title") or "")
                summary = normalize_text(entry.get("summary") or entry.get("description") or "")
                if not url or not title:
                    continue
                if is_blocked_content(url, title, summary):
                    continue

                pub_dt = parse_timestamp_utc(entry.get("published_parsed") or entry.get("updated_parsed"))
                if not is_within_max_age(pub_dt):
                    continue

                img_url = ""
                media_content = entry.get("media_content") or []
                if media_content and isinstance(media_content, list):
                    img_url = media_content[0].get("url", "")
                if not img_url:
                    media_thumb = entry.get("media_thumbnail") or []
                    if media_thumb and isinstance(media_thumb, list):
                        img_url = media_thumb[0].get("url", "")
                if not img_url:
                    for link_obj in entry.get("links") or []:
                        if str(link_obj.get("type", "")).startswith("image/"):
                            img_url = link_obj.get("href", "")
                            break

                collected.append({
                    "category": feed_cfg["category"],
                    "title": title,
                    "body": summary,
                    "url": url,
                    "image_url": img_url,
                    "image_candidates": [img_url] if img_url else [],
                    "published_dt": pub_dt,
                    "source": get_domain(url),
                })
        except Exception as exc:
            print(f"⚠️ RSS error ({feed_cfg['url'][:60]}): {exc}")
    return collected


def collect_tavily_candidates() -> list[dict[str, Any]]:
    if not TAVILY_API_KEY:
        return []
    collected: list[dict[str, Any]] = []
    try:
        from tavily import TavilyClient

        client = TavilyClient(api_key=TAVILY_API_KEY)
        for job in TAVILY_SEARCH_JOBS:
            try:
                res = client.search(
                    query=job["query"],
                    include_domains=job.get("domains"),
                    exclude_domains=list(BLOCKED_DOMAINS),
                    topic=job.get("topic", "news"),
                    days=2,
                    max_results=job.get("max_results", 6),
                    include_images=False,
                )
                for item in res.get("results", []):
                    url = (item.get("url") or "").strip()
                    title = normalize_text(item.get("title") or "")
                    content = normalize_text(item.get("content") or "")
                    if not url or not title:
                        continue
                    if is_blocked_content(url, title, content):
                        continue

                    pub_dt = parse_timestamp_utc(item.get("published_date"))
                    if not is_within_max_age(pub_dt):
                        continue

                    img_url = item.get("image") or ""
                    collected.append({
                        "category": job["category"],
                        "title": title,
                        "body": content,
                        "url": url,
                        "image_url": img_url,
                        "image_candidates": [img_url] if img_url else [],
                        "published_dt": pub_dt,
                        "source": get_domain(url),
                    })
            except Exception as exc:
                print(f"⚠️ Tavily job error ({job['query'][:40]}): {exc}")
    except Exception as exc:
        print(f"⚠️ Tavily client init skipped: {exc}")
    return collected


# ==============================================================================
# 7. DYNAMIC GROQ MODEL DISCOVERY & AI EDITORIAL ENGINE
# ==============================================================================
def discover_groq_models() -> list[str]:
    fallback_order = [
        "llama-3.3-70b-versatile",
        "llama-3.1-8b-instant",
        "qwen/qwen3-32b",
        "gemma2-9b-it",
    ]
    if not GROQ_API_KEY:
        return []

    try:
        resp = requests.get(
            "https://api.groq.com/openai/v1/models",
            headers={"Authorization": f"Bearer {GROQ_API_KEY}"},
            timeout=15,
        )
        if resp.status_code != 200:
            return fallback_order

        raw_models = resp.json().get("data", [])
        usable = []
        skip_tokens = ("whisper", "tts", "guard", "embed", "audio", "playai", "vision", "prompt-guard")
        for m in raw_models:
            mid = str(m.get("id", ""))
            if not mid or any(tok in mid.lower() for tok in skip_tokens):
                continue
            usable.append(mid)

        def score_model(mid: str) -> tuple[int, str]:
            low = mid.lower()
            if "llama-3.3-70b" in low:
                return (0, mid)
            if "llama-4" in low or "qwen" in low:
                return (1, mid)
            if "70b" in low:
                return (2, mid)
            if "llama-3.1-8b" in low:
                return (3, mid)
            if "llama" in low:
                return (4, mid)
            return (5, mid)

        usable.sort(key=score_model)
        return usable[:8] if usable else fallback_order
    except Exception:
        return fallback_order


def parse_llm_json(raw_text: str) -> dict[str, Any] | None:
    if not raw_text:
        return None
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except Exception:
        return None


def fallback_editorial(item: dict[str, Any]) -> dict[str, Any] | None:
    title = normalize_text(item.get("title", "Breaking Update"))
    body = normalize_text(item.get("body", ""))
    if is_blocked_content(item.get("url", ""), title, body):
        return None

    headline = re.sub(r"\s*[\|\-–—]\s*[^|\-–—]+$", "", title).strip().upper()
    if len(headline) > 80:
        headline = headline[:77].rsplit(" ", 1)[0] + "..."

    summary = body[:280].rsplit(" ", 1)[0] + ("..." if len(body) > 280 else "") if body else title
    cat = classify_category(item.get("category", "TAMIL_NADU"), title, body)
    verified_tag, _ = CATEGORY_TAGS.get(cat, ("TAMIL NADU", "TN BUZZ"))

    caption = (
        f"{summary}\n\n"
        f"What's your take on this update? Drop your thoughts below! 👇\n"
        f"Follow @_.star._.boy.___ for instant TN & Cinema alerts ⚡"
    )
    hashtags_map = {
        "KOLLYWOOD_VIRAL": "#Kollywood #TamilCinema #CinemaUpdate #StarBoyNews",
        "TAMIL_NADU": "#TamilNadu #ChennaiNews #TNUpdates #StarBoyNews",
        "SPORTS": "#SportsNews #Cricket #TeamIndia #StarBoyNews",
        "MEMES_WHOLESOME": "#ViralNews #Wholesome #TrendingNow #StarBoyNews",
    }
    return {
        "category": cat,
        "verification_status": "VERIFIED",
        "tag": verified_tag,
        "headline": headline,
        "summary": summary,
        "caption": caption,
        "hashtags": hashtags_map.get(cat, "#TamilNadu #StarBoyNews"),
    }


def rewrite_with_groq(item: dict[str, Any], models: list[str]) -> dict[str, Any] | None:
    if not GROQ_API_KEY or not models:
        return fallback_editorial(item)

    prompt = f"""You are the Senior Social Media Editor for @_.star._.boy.___ (a Pubity-style Kollywood, Tamil Nadu, Sports & Viral Culture Instagram page).

Transform the raw news story below into crisp, verified ENGLISH-ONLY Instagram copy.
If the source title or body is in Tamil or Tanglish, translate it accurately into natural English—never output Tamil script.

RAW TITLE: {item.get('title', '')}
SOURCE DOMAIN: {item.get('source', '')}
RAW ARTICLE BODY: {item.get('body', '')[:1800]}

STRICT RULES:
1. skip: Set true ONLY if the story is about murder, suicide, dead bodies, sexual assault, graphic accidents, TV mega-serials, horoscopes/astrology, or Behindwoods. Otherwise false.
2. headline: Punchy Pubity-style ALL-CAPS English headline (6 to 12 words, max 76 chars). No clickbait, no emojis.
3. summary: 2 concise, factual English sentences summarizing the full story cleanly.
4. caption: Engaging Instagram caption (2-3 short lines + 1 short question for comments + final line: "Follow @_.star._.boy.___ for instant TN & Cinema alerts ⚡").
5. hashtags: 5 relevant hashtags including #StarBoyNews.
6. category: Must be EXACTLY one of: KOLLYWOOD_VIRAL, TAMIL_NADU, SPORTS, MEMES_WHOLESOME.
7. verification_status: "VERIFIED" if officially announced/reported by mainstream news; "BUZZ" if rumor/speculation/social media buzz.

Return ONLY valid JSON with keys: skip, headline, summary, caption, hashtags, category, verification_status."""

    for model_id in models:
        try:
            resp = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {GROQ_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model_id,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.35,
                    "max_tokens": 550,
                },
                timeout=30,
            )
            if resp.status_code in (429, 404, 400, 503):
                if resp.status_code == 429:
                    time.sleep(1.5)
                continue
            if resp.status_code != 200:
                continue

            content = resp.json()["choices"][0]["message"]["content"]
            parsed = parse_llm_json(content)
            if not parsed:
                continue

            if parsed.get("skip") is True:
                return None

            headline = normalize_text(str(parsed.get("headline", ""))).upper()
            summary = normalize_text(str(parsed.get("summary", "")))
            if not headline or is_blocked_content(item.get("url", ""), headline, summary):
                return None

            cat = str(parsed.get("category", "")).upper().strip()
            if cat not in CATEGORIES:
                cat = classify_category(item.get("category", "TAMIL_NADU"), headline, summary)

            v_status = "BUZZ" if str(parsed.get("verification_status", "")).upper().strip() == "BUZZ" else "VERIFIED"
            verified_tag, buzz_tag = CATEGORY_TAGS.get(cat, ("TAMIL NADU", "TN BUZZ"))
            tag = buzz_tag if v_status == "BUZZ" else verified_tag

            caption = str(parsed.get("caption", "")).strip()
            hashtags = str(parsed.get("hashtags", "#StarBoyNews")).strip()
            if "#StarBoyNews" not in hashtags:
                hashtags = f"{hashtags} #StarBoyNews".strip()

            return {
                "category": cat,
                "verification_status": v_status,
                "tag": tag,
                "headline": headline,
                "summary": summary,
                "caption": caption,
                "hashtags": hashtags,
            }
        except Exception:
            continue

    return fallback_editorial(item)


# ==============================================================================
# 8. PHOTO VERIFICATION & SEAMLESS ADAPTIVE PUBITY JPEG RENDERER
# ==============================================================================
def fetch_verified_image(image_candidates: list[str]) -> Image.Image | None:
    for url in image_candidates:
        if not url or urlparse(url).scheme not in ("http", "https"):
            continue
        if any(tok in url.lower() for tok in BAD_IMAGE_URL_TOKENS):
            continue
        try:
            resp = requests.get(
                url,
                headers={"User-Agent": USER_AGENT, "Accept": "image/*,*/*;q=0.8"},
                timeout=15,
            )
            if resp.status_code != 200:
                continue
            ctype = resp.headers.get("Content-Type", "").lower()
            if "svg" in ctype or "html" in ctype:
                continue

            img = Image.open(io.BytesIO(resp.content))
            img.load()
            w, h = img.size
            if w < MIN_IMG_WIDTH or h < MIN_IMG_HEIGHT:
                continue
            return img.convert("RGB")
        except Exception:
            continue
    return None


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "C:/Windows/Fonts/arial.ttf",
        ]
    )
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def build_card_canvas(verified_img: Image.Image) -> tuple[Image.Image, int, int, int]:
    """
    Adaptive Pubity canvas:
    - Wide 16:9 / split-screen photos (ratio > 1.25): 1080x1080 with full uncropped width
      flush at the top and bottom 30% feathered smoothly into pure obsidian black
      (no sliced faces, no floating box seam, no empty vertical gap).
    - Portrait / square photos: Full-bleed 1080x1350 (4:5) with top-safe head framing.
    Returns (rgba_canvas, card_w, card_h, photo_bottom_y).
    """
    img = verified_img.convert("RGB")
    src_ratio = img.width / max(img.height, 1)

    if src_ratio > 1.25:
        card_w, card_h = 1080, 1080
        canvas = Image.new("RGBA", (card_w, card_h), (8, 10, 15, 255))

        # Only trim extreme ultra-panoramic banners (> 2.1:1) slightly; keep 16:9 & 2:1 uncropped
        if src_ratio > 2.1:
            target_w_crop = int(img.height * 2.1)
            left = (img.width - target_w_crop) // 2
            img = img.crop((left, 0, left + target_w_crop, img.height))
            src_ratio = img.width / max(img.height, 1)

        fg_w = card_w
        fg_h = min(card_h, max(1, int(card_w / src_ratio)))
        fg = img.resize((fg_w, fg_h), Image.Resampling.LANCZOS).convert("RGBA")

        # Smoothly feather the bottom 30% of the wide photo into pure obsidian black
        fade_h = max(110, int(fg_h * 0.30))
        mask = Image.new("L", (fg_w, fg_h), 255)
        mask_draw = ImageDraw.Draw(mask)
        for i in range(fade_h):
            y = fg_h - fade_h + i
            alpha = int(255 * ((1.0 - (i / max(1, fade_h - 1))) ** 1.65))
            mask_draw.line([(0, y), (fg_w, y)], fill=alpha)
        fg.putalpha(mask)

        canvas.alpha_composite(fg, (0, 0))
        return canvas, card_w, card_h, fg_h

    # Portrait or square -> Full-bleed 1080x1350
    card_w, card_h = 1080, 1350
    dst_ratio = card_w / card_h
    if src_ratio > dst_ratio:
        new_h = card_h
        new_w = int(card_h * src_ratio)
        resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
        left = (new_w - card_w) // 2
        cropped = resized.crop((left, 0, left + card_w, card_h))
    else:
        new_w = card_w
        new_h = int(card_w / src_ratio)
        resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
        top = int((new_h - card_h) * 0.08)
        cropped = resized.crop((0, top, card_w, top + card_h))

    return cropped.convert("RGBA"), card_w, card_h, card_h


def wrap_centered_lines(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont,
    max_width: int,
    max_lines: int = 4,
) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)

    if len(lines) > max_lines:
        lines = lines[:max_lines]
        if not lines[-1].endswith("..."):
            lines[-1] = lines[-1].rsplit(" ", 1)[0] + "..."
    return lines


def render_news_card(
    run_stamp: str,
    index: int,
    headline: str,
    verified_img: Image.Image,
) -> str:
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    base, card_w, card_h, photo_bottom_y = build_card_canvas(verified_img)
    overlay = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Full-bleed portrait cards get a smooth obsidian lower gradient for headline contrast
    if card_h == 1350:
        fade_start = int(card_h * 0.48)
        for y in range(fade_start, card_h):
            progress = (y - fade_start) / max(1, card_h - fade_start)
            alpha = int(min(248, (progress ** 1.55) * 248))
            draw.line([(0, y), (card_w, y)], fill=(8, 10, 15, alpha))
    else:
        # Subtle protective lower-edge shade on 1080x1080 wide cards
        fade_start = max(0, photo_bottom_y - 160)
        for y in range(fade_start, card_h):
            progress = (y - fade_start) / max(1, card_h - fade_start)
            alpha = int(min(245, (progress ** 1.35) * 245))
            draw.line([(0, y), (card_w, y)], fill=(8, 10, 15, alpha))

    # Dynamic font sizing so 2-3 line headlines look punchy and 4-line headlines fit cleanly
    headline_clean = headline.upper()
    headline_font = load_font(60, bold=True)
    line_height = 72
    lines = wrap_centered_lines(draw, headline_clean, headline_font, card_w - 110, max_lines=5)
    if len(lines) >= 4:
        headline_font = load_font(52, bold=True)
        line_height = 64
        lines = wrap_centered_lines(draw, headline_clean, headline_font, card_w - 110, max_lines=4)

    total_text_h = len(lines) * line_height
    sb_gap = 52

    if card_h == 1080:
        # Balance the SB + headline block snugly in the dark zone below the feathered photo
        zone_top = max(int(card_h * 0.50), photo_bottom_y - 45)
        zone_bottom = card_h - 54
        block_h = sb_gap + total_text_h
        sb_y = zone_top + max(0, (zone_bottom - zone_top - block_h) // 2) + 14
        text_start_y = sb_y + sb_gap
    else:
        text_start_y = card_h - 92 - total_text_h
        sb_y = text_start_y - sb_gap

    # Clean "——— SB ———" Pubity brand divider
    sb_font = load_font(28, bold=True)
    sb_text = "SB"
    sb_box = draw.textbbox((0, 0), sb_text, font=sb_font)
    sb_w = sb_box[2] - sb_box[0]
    cx = card_w // 2
    draw.text((cx - sb_w // 2, sb_y - 14), sb_text, font=sb_font, fill=(255, 255, 255, 255))
    draw.line([(cx - 210, sb_y + 2), (cx - sb_w // 2 - 20, sb_y + 2)], fill=(255, 255, 255, 215), width=3)
    draw.line([(cx + sb_w // 2 + 20, sb_y + 2), (cx + 210, sb_y + 2)], fill=(255, 255, 255, 215), width=3)

    # Centered bold white uppercase headline with subtle drop shadow
    y_cursor = text_start_y
    for line in lines:
        lb = draw.textbbox((0, 0), line, font=headline_font)
        lw = lb[2] - lb[0]
        x = (card_w - lw) // 2
        draw.text((x + 2, y_cursor + 3), line, font=headline_font, fill=(0, 0, 0, 195))
        draw.text((x, y_cursor), line, font=headline_font, fill=(255, 255, 255, 255))
        y_cursor += line_height

    final_img = Image.alpha_composite(base, overlay).convert("RGB")
    filename = f"starboy_{run_stamp}_card_{index}.jpg"
    out_path = os.path.join(OUTPUT_DIR, filename)
    final_img.save(out_path, "JPEG", quality=92, optimize=True)
    return out_path.replace("\\", "/")


# ==============================================================================
# 9. TELEGRAM SENDER WITH 429 RETRY-AFTER HANDLING
# ==============================================================================
def send_telegram_card(index: int, draft: dict[str, Any]) -> bool:
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        print("⚠️ Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID.")
        return False

    caption = (
        f"🔥 #{index} | [{draft.get('tag', 'NEWS')}] ({draft.get('verification_status', 'VERIFIED')})\n\n"
        f"{draft.get('summary', '')}\n\n"
        f"📝 CAPTION:\n{draft.get('caption', '')}\n\n"
        f"{draft.get('hashtags', '')}\n"
        f"🔗 {draft.get('source_url', '')}"
    )[:1020]

    reply_markup = {
        "inline_keyboard": [
            [
                {"text": f"✅ Approve #{index}", "callback_data": f"approve_{index}"},
                {"text": f"❌ Reject #{index}", "callback_data": f"reject_{index}"},
            ]
        ]
    }

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto"
    img_path = draft.get("image_path", "")

    for attempt in range(3):
        try:
            with open(img_path, "rb") as img_f:
                resp = requests.post(
                    url,
                    data={
                        "chat_id": TELEGRAM_CHAT_ID,
                        "caption": caption,
                        "reply_markup": json.dumps(reply_markup),
                    },
                    files={"photo": (os.path.basename(img_path), img_f, "image/jpeg")},
                    timeout=30,
                )
            if resp.status_code == 200 and resp.json().get("ok"):
                return True
            if resp.status_code == 429:
                retry_after = int(resp.json().get("parameters", {}).get("retry_after", 5))
                time.sleep(retry_after + 1)
                continue
            print(f"⚠️ Telegram error (attempt {attempt + 1}): {resp.text[:160]}")
            time.sleep(2)
        except Exception as exc:
            print(f"⚠️ Telegram send exception: {exc}")
            time.sleep(2)
    return False


# ==============================================================================
# 10. KOLLYWOOD-FIRST BATCH SELECTION & MAIN ORCHESTRATOR
# ==============================================================================
def select_prioritized_queue(scraped_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_cat: dict[str, list[dict[str, Any]]] = {c: [] for c in CATEGORIES}
    for item in scraped_items:
        cat = classify_category(item.get("category", "TAMIL_NADU"), item.get("title", ""), item.get("body", ""))
        item["category"] = cat
        by_cat[cat].append(item)

    primary: list[dict[str, Any]] = []
    overflow: list[dict[str, Any]] = []

    # Fill strictly by Kollywood-first quotas first, then keep ordered backups
    for cat in CATEGORIES:
        quota = CATEGORY_QUOTAS.get(cat, 0)
        bucket = by_cat.get(cat, [])
        primary.extend(bucket[:quota])
        overflow.extend(bucket[quota:])

    return primary + overflow


def main() -> None:
    print("🚀 Starting STAR BOY News Engine (Kollywood & TN First)...")
    cleanup_old_cards()

    history_data = load_json(HISTORY_FILE, {"urls": [], "titles": []})
    if isinstance(history_data, list):
        history_data = {"urls": history_data, "titles": []}
    seen_urls: set[str] = set(history_data.get("urls", []))
    seen_titles: list[str] = list(history_data.get("titles", []))

    # Step 1: Collect from RSS + Tavily
    raw_items = collect_rss_candidates() + collect_tavily_candidates()
    print(f"📥 Collected {len(raw_items)} raw candidates before deduplication.")

    # Step 2: Pre-scrape deduplication & strict blocklist check
    unique_items: list[dict[str, Any]] = []
    batch_titles: list[str] = []
    for item in raw_items:
        url = item.get("url", "")
        title = item.get("title", "")
        if not url or not title or url in seen_urls:
            continue
        if is_blocked_content(url, title, item.get("body", "")):
            continue
        if is_similar_title(title, seen_titles) or is_similar_title(title, batch_titles):
            continue
        unique_items.append(item)
        batch_titles.append(title)

    print(f"🧹 {len(unique_items)} unique, fresh candidates passed pre-filter.")

    # Step 3: Concurrent article scraping (og:image, og:description, clean paragraphs)
    scraped_items: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=MAX_CONCURRENT_SCRAPES) as pool:
        futures = [pool.submit(scrape_article, it) for it in unique_items[:50]]
        for fut in as_completed(futures):
            try:
                res = fut.result()
                if not res.get("blocked") and is_within_max_age(res.get("published_dt")):
                    if not is_blocked_content(res.get("url", ""), res.get("title", ""), res.get("body", "")):
                        scraped_items.append(res)
            except Exception:
                continue

    # Step 4: Order queue with Kollywood & TN priority
    work_queue = select_prioritized_queue(scraped_items)
    groq_models = discover_groq_models()
    print(f"🤖 Active Groq models discovered: {groq_models[:4]}")

    run_stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
    batch_records: list[dict[str, Any]] = []
    used_final_titles: list[str] = []

    for item in work_queue:
        if len(batch_records) >= TARGET_BATCH_SIZE:
            break

        img_candidates = item.get("image_candidates") or ([item.get("image_url")] if item.get("image_url") else [])
        verified_img = fetch_verified_image(img_candidates)
        if verified_img is None:
            continue

        editorial = rewrite_with_groq(item, groq_models)
        if editorial is None:
            continue  # Skipped by safety/crime/serial filter

        headline = editorial.get("headline", "")
        if is_similar_title(headline, used_final_titles):
            continue

        idx = len(batch_records) + 1
        img_path = render_news_card(
            run_stamp=run_stamp,
            index=idx,
            headline=headline,
            verified_img=verified_img,
        )
        filename = os.path.basename(img_path)

        draft = {
            "index": idx,
            "category": editorial.get("category", "TAMIL_NADU"),
            "verification_status": editorial.get("verification_status", "VERIFIED"),
            "tag": editorial.get("tag", "TAMIL NADU"),
            "headline": headline,
            "summary": editorial.get("summary", ""),
            "caption": editorial.get("caption", ""),
            "hashtags": editorial.get("hashtags", "#StarBoyNews"),
            "source_url": item.get("url", ""),
            "image_path": img_path,
            "image_url": f"{GITHUB_RAW_BASE}/{filename}",
            "status": "PENDING",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        sent = send_telegram_card(idx, draft)
        print(f"{'✅' if sent else '⚠️'} Card #{idx} [{draft['category']}]: {headline}")

        batch_records.append(draft)
        used_final_titles.append(headline)
        seen_urls.add(item.get("url", ""))
        seen_titles.append(item.get("title", ""))
        time.sleep(1.0)

    if batch_records:
        save_json(PENDING_FILE, batch_records)
        save_json(
            HISTORY_FILE,
            {
                "urls": list(seen_urls)[-500:],
                "titles": seen_titles[-500:],
            },
        )
        print(f"🎉 Finished! Saved {len(batch_records)} verified JPEG cards to {PENDING_FILE}.")
    else:
        print("ℹ️ No new photo-verified stories found in this run.")


if __name__ == "__main__":
    main()
