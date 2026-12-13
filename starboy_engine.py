import os
import re
import html
import json
import time
import random
import calendar
import textwrap
from io import BytesIO
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import quote, urljoin

import feedparser
import requests
from PIL import Image, ImageDraw, ImageFont, ImageEnhance, ImageStat

# ==============================================================================
# CONFIGURATION & SECRETS (HIGH-BUZZ TN & KOLLYWOOD ENGINE)
# ==============================================================================
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()

HISTORY_FILE = "history.json"
PENDING_FILE = "pending_batch.json"
OUTPUT_DIR = "output_cards"
os.makedirs(OUTPUT_DIR, exist_ok=True)

MAX_ARTICLE_AGE_HOURS = 36

CARD_WIDTH = 1080
CARD_HEIGHT = 1080

# Fastest, highest-quota Groq models first (avoids qwen3.8-27b 429 bottleneck)
PREFERRED_GROQ_MODELS = [
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "llama-3.1-8b-instant",
    "llama-3.3-70b-versatile",
    "qwen/qwen3-32b",
]

# Reject dry administrative/civic filler that kills Instagram engagement
BORING_NEWS_BLOCKLIST = [
    "tender", "e-tender", "corrigendum", "gazette", "review meeting held",
    "collectors instructed", "corporation council", "drainage work", "road laying",
    "inaugurates building", "foundation stone", "sensitization programme",
    "awareness camp", "memorandum submitted", "grievance day", "pensioners",
    "agricultural department", "horticulture", "cooperative society",
]

TREND_BOOST_KEYWORDS = {
    "rajinikanth", "thalaivar", "kamal", "kamalhaasan", "vijay", "thalapathy",
    "ajith", "suriya", "suriya 49", "s49", "dhanush", "sivakarthikeyan", "str",
    "simbu", "karthi", "vikram", "jayam ravi", "ravi mohan", "vijay sethupathi",
    "anirudh", "yuvan", "ar rahman", "sai abhyankkar", "gv prakash", "adhi",
    "lokesh", "nelson", "atlee", "vetrimaaran", "arun matheswaran", "premkumar",
    "sandeep reddy vanga", "rj balaji", "santhanam", "nayanthara", "trisha",
    "sreeleela", "samantha", "sai pallavi", "dharman", "arasan", "coolie",
    "jana nayagan", "good bad ugly", "karuppu", "raaka", "96 part 2",
    "teaser", "trailer", "first look", "poster", "audio launch", "cameo",
    "tweet", "posted", "shares", "confirms", "reveals", "sets of",
    "tvk", "stalin", "dmk", "udhayanidhi", "edappadi", "admk", "aiadmk",
    "seeman", "ntk", "annamalai", "bjp", "chennai", "tamil nadu", "vandalur",
    "tiger", "t37", "holiday", "rain", "cyclone", "imd", "school", "college",
    "bail", "supreme court", "high court", "arrest", "viral", "shocking",
    "dhoni", "csk", "ruturaj", "sanju samson", "kohli", "rohit", "shubman",
    "ishan kishan", "shreyas", "siraj", "bumrah", "hardik", "ipl", "chepauk",
    "world cup", "ind vs", "india vs",
}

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
            "https://news.google.com/rss/search?q=Kollywood+OR+Rajinikanth+OR+Thalapathy+Vijay+OR+Ajith+OR+Suriya+OR+Dhanush+when:1d&hl=en-IN&gl=IN&ceid=IN:en",
            "https://www.youtube.com/feeds/videos.xml?channel_id=UCn4rEMqKtwBQ6-oEwbd4PcA",
            "https://www.youtube.com/feeds/videos.xml?channel_id=UC4zWG9LccdWGUlF77LZ8toA",
            "https://www.youtube.com/feeds/videos.xml?channel_id=UCBnxEdpoZhmSCGU1Qz_2cQA",
        ],
        "reddit": ["kollywood"],
        "default_tag": "CINEMA UPDATE",
        "allowed_tags": ["CINEMA UPDATE", "CINEMA BUZZ"],
        "hashtags": "#Kollywood #TamilCinema #CinemaUpdate #StarBoyNews #Chennai",
        "ai_scene": "Dramatic Kollywood cinema premiere stage with golden spotlights and camera lens flare, dark moody obsidian background, photorealistic",
    },
    "TAMIL_NADU": {
        "label": "Tamil Nadu Viral, Politics & Chennai Buzz",
        "max_cards": 4,
        "rss": [
            "https://news.google.com/rss/search?q=(Tamil+Nadu+OR+Chennai+OR+TVK+Vijay+OR+MK+Stalin+OR+Udhayanidhi+OR+Annamalai+OR+Seeman+OR+Vandalur)+when:1d&hl=en-IN&gl=IN&ceid=IN:en",
            "https://news.google.com/rss/search?q=(Chennai+rain+OR+school+holiday+OR+Tamil+Nadu+viral+OR+Coimbatore+OR+Madurai)+when:1d&hl=en-IN&gl=IN&ceid=IN:en",
            "https://www.thehindu.com/news/national/tamil-nadu/feeder/default.rss",
            "https://www.thehindu.com/news/cities/chennai/feeder/default.rss",
            "https://timesofindia.indiatimes.com/rssfeeds/2950623.cms",
            "https://www.dinamalar.com/rss_feed.asp",
        ],
        "reddit": ["TamilNadu", "Chennai"],
        "default_tag": "TAMIL NADU",
        "allowed_tags": ["TN POLITICS", "TAMIL NADU", "TN POLITICAL BUZZ"],
        "hashtags": "#TamilNadu #Chennai #TNNews #StarBoyNews #TNPolitics",
        "ai_scene": "Chennai iconic skyline and public rally stage under dramatic evening sky with warm golden light, photorealistic editorial photography",
    },
    "SPORTS": {
        "label": "Cricket & Sports",
        "max_cards": 2,
        "rss": [
            "https://www.espncricinfo.com/rss/content/story/feeds/0.xml",
            "https://www.thehindu.com/sport/cricket/feeder/default.rss",
            "https://news.google.com/rss/search?q=(CSK+OR+MS+Dhoni+OR+Sanju+Samson+OR+Team+India+OR+IPL+2027)+when:1d&hl=en-IN&gl=IN&ceid=IN:en",
        ],
        "reddit": ["Cricket", "csk"],
        "default_tag": "SPORTS UPDATE",
        "allowed_tags": ["SPORTS UPDATE", "SPORTS BUZZ"],
        "hashtags": "#Cricket #CSK #TeamIndia #SportsUpdate #StarBoyNews",
        "ai_scene": "Packed cricket stadium under intense night floodlights with golden stadium haze, photorealistic sports magazine photography",
    },
    "INDIA_WORLD": {
        "label": "Viral India, World & Tech",
        "max_cards": 2,
        "rss": [
            "https://www.thehindu.com/sci-tech/technology/feeder/default.rss",
            "https://feeds.bbci.co.uk/news/world/rss.xml",
            "https://news.google.com/rss/search?q=(India+viral+OR+ISRO+OR+AI+launch+OR+world+breaking+news)+when:1d&hl=en-IN&gl=IN&ceid=IN:en",
        ],
        "reddit": ["india"],
        "default_tag": "BREAKING NEWS",
        "allowed_tags": ["BREAKING NEWS", "TECH & FUTURE", "GOOD NEWS", "WORLD BUZZ"],
        "hashtags": "#BreakingNews #IndiaNews #TechNews #StarBoyNews #TrendingNow",
        "ai_scene": "Futuristic glowing digital globe and modern metropolitan skyline at night, dark obsidian and gold accents, photorealistic",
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
    "User-Agent": "linux:starboy-news-engine:v10.0 (by /u/starboy_tn_media)",
    "Accept": "application/json",
}

BAD_IMAGE_KEYWORDS = [
    "logo", "default", "placeholder", "icon", "avatar", "sprite",
    "brand", "favicon", "1x1", "pixel", "banner-ad", "gstatic",
    "redditstatic", "redditmedia.com/avatars", "styles.redditmedia",
    "th-online", "thehindu.com/theme", "static/theme", "no-image", "fallback",
    "lh3.googleusercontent.com",
]

FEED_IMAGE_CACHE: dict[str, str] = {}
LINK_SOURCE_BUCKET: dict[str, str] = {}


# ==============================================================================
# HISTORY & FRESHNESS HELPERS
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


def get_entry_age_hours(entry) -> float:
    published_struct = getattr(entry, "published_parsed", None) or getattr(entry, "updated_parsed", None)
    if not published_struct:
        return 8.0
    try:
        pub_ts = calendar.timegm(published_struct)
        now_ts = datetime.now(timezone.utc).timestamp()
        return max(0.0, (now_ts - pub_ts) / 3600.0)
    except Exception:
        return 8.0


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


# ==============================================================================
# PARALLEL RSS & REDDIT TREND ENGINE
# ==============================================================================
def score_trend_velocity(item: dict, cross_source_tokens: Counter) -> float:
    title_lower = item["title"].lower()
    score = item.get("base_engagement", 0.0)

    for kw in TREND_BOOST_KEYWORDS:
        if kw in title_lower:
            score += 32.0

    if any(q in title_lower for q in ["'", "\"", "says", "reveals", "confirms", "slams", "warns", "shares", "viral", "captured", "escapes"]):
        score += 26.0

    words = set(re.findall(r"\b[a-z]{4,}\b", title_lower))
    for w in words:
        if cross_source_tokens[w] >= 2:
            score += 20.0 * (cross_source_tokens[w] - 1)

    age_hours = item.get("age_hours", 8.0)
    score += max(0.0, (MAX_ARTICLE_AGE_HOURS - age_hours) * 1.4)
    return score


def _fetch_single_rss(url: str) -> list[dict]:
    results = []
    try:
        resp = requests.get(url, headers=HEADERS, timeout=7)
        feed = feedparser.parse(resp.content)
        for entry in feed.entries[:16]:
            age_hours = get_entry_age_hours(entry)
            if age_hours > MAX_ARTICLE_AGE_HOURS:
                continue
            link = getattr(entry, "link", "").strip()
            title = html.unescape(getattr(entry, "title", "")).strip()
            title_lower = title.lower()

            if any(b in title_lower for b in BORING_NEWS_BLOCKLIST):
                continue

            if "youtube.com" in link and not any(
                k in title_lower for k in ["teaser", "trailer", "first look", "glimpse", "promo", "official", "song", "lyrical", "speech"]
            ):
                continue

            raw_summary = re.sub(r"<[^>]+>", " ", getattr(entry, "summary", ""))
            clean_summary = re.sub(r"\s+", " ", html.unescape(raw_summary)).strip()

            if link and title:
                results.append({
                    "title": title[:140],
                    "summary": clean_summary[:110],
                    "link": link,
                    "age_hours": age_hours,
                    "base_engagement": 22.0 if "youtube.com" in link else 14.0,
                    "img": extract_rss_entry_image(entry, link),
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
            age_hours = ((now_ts - created_utc) / 3600.0) if created_utc else 8.0
            if age_hours > MAX_ARTICLE_AGE_HOURS:
                continue

            upvotes = post.get("score", 0)
            comments = post.get("num_comments", 0)
            if upvotes < 20 and comments < 6:
                continue

            title = html.unescape(post.get("title", "")).strip()
            permalink = f"https://www.reddit.com{post.get('permalink', '')}".strip()
            if not title or not permalink:
                continue
            if any(skip in title.lower() for skip in ["weekly", "megathread", "daily discussion", "mod post", "trailer thread"]):
                continue

            raw_img_url = ""
            preview_images = post.get("preview", {}).get("images", [])
            if preview_images:
                raw_img_url = html.unescape(preview_images[0].get("source", {}).get("url", ""))

            engagement_points = min(240.0, (upvotes * 0.5) + (comments * 1.8))
            items.append({
                "title": title[:140],
                "summary": f"Trending on r/{sub} ({upvotes} upvotes, {comments} comments).",
                "link": permalink,
                "age_hours": age_hours,
                "base_engagement": engagement_points,
                "img": raw_img_url if raw_img_url.startswith("http") else "",
            })
    except Exception:
        pass

    items.sort(key=lambda x: x["base_engagement"], reverse=True)
    return items[:limit]


def fetch_all_categories_parallel(seen_links: set) -> dict[str, list]:
    print("⚡ Fetching all RSS, Google News TN, YouTube & Reddit feeds in parallel...")
    tasks = []
    with ThreadPoolExecutor(max_workers=14) as executor:
        for cat_key, cfg in CATEGORY_CONFIG.items():
            for rss_url in cfg["rss"]:
                tasks.append((cat_key, executor.submit(_fetch_single_rss, rss_url)))
            for sub in cfg["reddit"]:
                tasks.append((cat_key, executor.submit(_fetch_single_subreddit, sub, 6)))

    grouped_raw: dict[str, list] = {k: [] for k in CATEGORY_CONFIG}
    seen_batch_links = set(seen_links)
    seen_titles_prefix = set()

    for cat_key, future in tasks:
        for item in future.result():
            link = item["link"]
            title_prefix = re.sub(r"[^a-z0-9]", "", item["title"].lower())[:42]
            if link in seen_batch_links or title_prefix in seen_titles_prefix:
                continue
            seen_batch_links.add(link)
            seen_titles_prefix.add(title_prefix)
            if item.get("img"):
                FEED_IMAGE_CACHE[link] = item["img"]
            LINK_SOURCE_BUCKET[link] = cat_key
            grouped_raw[cat_key].append(item)

    ranked_by_cat: dict[str, list] = {}
    stop_words = {"with", "from", "that", "this", "after", "over", "into", "says", "will", "have", "news", "video", "official", "tamil", "nadu"}

    for cat_key, raw_items in grouped_raw.items():
        token_counts: Counter = Counter()
        for it in raw_items:
            words = set(re.findall(r"\b[a-z]{4,}\b", it["title"].lower())) - stop_words
            for w in words:
                token_counts[w] += 1

        for it in raw_items:
            it["trend_score"] = round(score_trend_velocity(it, token_counts), 1)
        raw_items.sort(key=lambda x: x["trend_score"], reverse=True)

        limit = CATEGORY_CONFIG[cat_key]["max_cards"] + 2
        ranked_by_cat[cat_key] = [
            {
                "title": x["title"],
                "summary": x["summary"],
                "link": x["link"],
            }
            for x in raw_items[:limit]
        ]
    return ranked_by_cat


# ==============================================================================
# GROQ EDITORIAL ENGINE + SMART FALLBACK
# ==============================================================================
def build_batched_prompt(ranked_by_cat: dict[str, list]) -> str:
    return f"""You are Head Viral Editor for @_.star._.boy.___ (a fast-paced Tamil Nadu youth, Kollywood & cricket Instagram magazine).
Pick ONLY the most viral, youth-engaging stories from CANDIDATES below (up to 4 CINEMA, 4 TAMIL_NADU, 2 SPORTS, 2 INDIA_WORLD) and return ONLY valid JSON: {{"drafts": [...]}}.

EDITORIAL VOICE & SELECTION RULES:
- TRANSLATE TAMIL TO ENGLISH: If any candidate title/summary is in Tamil script, translate and rewrite it into crisp, punchy English!
- CINEMA: Prioritize star/director quotes (`"QUOTE" - SPEAKER NAME`), official first-look posters, cameo reveals, or viral Kollywood fan buzz.
- TAMIL_NADU: Pick ONLY high-buzz TN youth/viral stories—TVK Vijay vs DMK/Stalin/Udhayanidhi/ADMK/NTK political punches, viral rescues/wildlife (like Vandalur tiger), weather/school holidays, or major Chennai/TN breaking events. REJECT dull routine speeches or minor civic notices!
- SPORTS: Pick CSK/Dhoni/Sanju Samson buzz, Team India highlights, or big cricket records.
- INDIA_WORLD: Pick major national breakthroughs, ISRO/AI launches, or huge global viral stories.

STRICT FORMAT RULES:
1. Allowed `ribbon_tag` by category:
   - CINEMA: "CINEMA UPDATE", "CINEMA BUZZ"
   - TAMIL_NADU: "TN POLITICS", "TAMIL NADU", "TN POLITICAL BUZZ"
   - SPORTS: "SPORTS UPDATE", "SPORTS BUZZ"
   - INDIA_WORLD: "BREAKING NEWS", "TECH & FUTURE", "GOOD NEWS", "WORLD BUZZ"
2. VERIFIED VS BUZZ: Never use a `BUZZ` tag on verified news sites—use `BUZZ` tags ONLY for `reddit.com` links.
3. `source_link`: Exact URL from candidate.
4. `headline`: High-curiosity uppercase 6-11 words (magazine cover style).
5. `subject_name`: Famous person's full name in the story (or "").
6. `ai_visual_scene`: 10-12 word text-free dramatic scene prompt (used if no real photo exists).
7. `caption`: 2 energetic hook sentences + 1 fan debate question + `"Follow @_.star._.boy.___ for instant TN & Cinema alerts ⚡"` + 5 hashtags with #StarBoyNews.

CANDIDATES:
{json.dumps(ranked_by_cat, ensure_ascii=False)}

JSON FORMAT:
{{"drafts": [{{"category": "TAMIL_NADU", "source_link": "https://...", "ribbon_tag": "TAMIL NADU", "headline": "UPPERCASE HEADLINE", "subject_name": "Name", "ai_visual_scene": "Scene description", "caption": "Caption + CTA + #hashtags"}}]}}"""


def parse_drafts_json(raw_text: str) -> list:
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", raw_text, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"^```json\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
    match = re.search(r"\{[\s\S]*\}", cleaned)
    if match:
        cleaned = match.group(0)
    parsed = json.loads(cleaned)
    if isinstance(parsed, list):
        return parsed
    if isinstance(parsed, dict):
        if isinstance(parsed.get("drafts"), list):
            return parsed["drafts"]
        for val in parsed.values():
            if isinstance(val, list):
                return val
    return []


def sanitize_all_drafts(drafts: list) -> list:
    fixed = []
    seen = set()
    cat_counts: Counter = Counter()

    for d in drafts:
        link = d.get("source_link", "").strip()
        if not link or link in seen:
            continue
        cat_key = LINK_SOURCE_BUCKET.get(link) or d.get("category", "TAMIL_NADU").upper().strip()
        if cat_key not in CATEGORY_CONFIG:
            cat_key = "TAMIL_NADU"
        cfg = CATEGORY_CONFIG[cat_key]
        if cat_counts[cat_key] >= cfg["max_cards"]:
            continue

        tag = d.get("ribbon_tag", "").upper().strip()
        if tag not in cfg["allowed_tags"]:
            tag = cfg["default_tag"]
        if "reddit.com" not in link.lower() and "BUZZ" in tag:
            tag = cfg["default_tag"]

        d["category"] = cat_key
        d["ribbon_tag"] = tag
        seen.add(link)
        cat_counts[cat_key] += 1
        fixed.append(d)

    return fixed


def build_fallback_drafts_from_candidates(non_empty: dict[str, list]) -> list:
    print("🔄 Groq rate-limited — building editorial cards from top ranked feeds...")
    drafts = []
    for cat_key, items in non_empty.items():
        cfg = CATEGORY_CONFIG[cat_key]
        for item in items[:cfg["max_cards"]]:
            raw_title = re.sub(
                r"\s*[\|\-–]\s*(The Hindu|Cinema Express|Behindwoods|IndiaGlitz|Galatta|ESPNcricinfo|BBC News|Times of India|Dinamalar|Oneindia).*$",
                "",
                item["title"],
                flags=re.IGNORECASE,
            ).strip()
            # Skip non-ASCII fallback headlines if Groq is unavailable so fonts never render boxes
            if not all(ord(ch) < 128 for ch in raw_title):
                continue

            headline = raw_title.upper()
            words = headline.split()
            if len(words) > 12:
                headline = " ".join(words[:12])

            link = item["link"]
            is_reddit = "reddit.com" in link.lower()
            tag = cfg["allowed_tags"][-1] if is_reddit else cfg["default_tag"]

            summary = item.get("summary", "").strip()
            if not summary or len(summary) < 15 or not all(ord(ch) < 128 for ch in summary):
                summary = f"Big buzz across {cfg['label']} right now as fans react to this major update."

            caption = (
                f"BIG UPDATE: {raw_title}! {summary}\n\n"
                f"What is your take on this? Drop your thoughts in the comments! 👇 "
                f"Follow @_.star._.boy.___ for instant TN & Cinema alerts ⚡ {cfg['hashtags']}"
            )
            drafts.append({
                "category": cat_key,
                "source_link": link,
                "ribbon_tag": tag,
                "headline": headline,
                "subject_name": "",
                "ai_visual_scene": cfg["ai_scene"],
                "caption": caption,
            })
    return drafts


def get_available_groq_models() -> list:
    skip_keywords = [
        "whisper", "guard", "tts", "embed", "vision",
        "orpheus", "safeguard", "arabic", "allam", "qwen3.8",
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
                return combined[:5]
    except Exception as e:
        print(f"⚠️ Could not fetch Groq model list: {e}")
    return PREFERRED_GROQ_MODELS


def generate_batched_drafts(ranked_by_cat: dict[str, list]) -> tuple[list, str]:
    non_empty = {k: v for k, v in ranked_by_cat.items() if v}
    if not non_empty:
        return [], "No fresh unread articles across any category right now."

    if not GROQ_API_KEY:
        return build_fallback_drafts_from_candidates(non_empty), ""

    prompt = build_batched_prompt(non_empty)
    groq_models = get_available_groq_models()
    errors = []

    for groq_model in groq_models:
        try:
            print(f"⚡ Generating all category drafts with Groq ({groq_model})...")
            resp = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {GROQ_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": groq_model,
                    "temperature": 0.45,
                    "max_tokens": 2500,
                    "messages": [
                        {
                            "role": "system",
                            "content": "Return ONLY valid JSON with key 'drafts'. All headlines and captions must be in English.",
                        },
                        {"role": "user", "content": prompt},
                    ],
                },
                timeout=30,
            )
            if resp.status_code == 200:
                content = resp.json()["choices"][0]["message"]["content"]
                drafts = sanitize_all_drafts(parse_drafts_json(content))
                if drafts:
                    return drafts, ""
                err = f"{groq_model}: empty drafts"
            elif resp.status_code == 429:
                retry_sec = int(float(resp.headers.get("retry-after", "30")))
                err = f"{groq_model}: 429 (retry {retry_sec}s)"
                if retry_sec <= 10:
                    time.sleep(retry_sec + 1)
            else:
                err = f"{groq_model} ({resp.status_code}): {resp.text[:110]}"
            errors.append(err)
            print(f"⚠️ {err}")
        except Exception as e:
            err = f"{groq_model}: {str(e)[:90]}"
            errors.append(err)
            print(f"⚠️ {err}")

    return build_fallback_drafts_from_candidates(non_empty), " | ".join(errors[:2])


# ==============================================================================
# 4-LAYER PHOTO ENGINE (SUPPORTS GOOGLE NEWS REDIRECTS + REJECTS BLANK GRAPHICS)
# ==============================================================================
SUBJECT_ALIASES = {
    "vijay": "Vijay (actor)",
    "cm vijay": "Vijay (actor)",
    "thalapathy vijay": "Vijay (actor)",
    "tvk vijay": "Vijay (actor)",
    "stalin": "M. K. Stalin",
    "mk stalin": "M. K. Stalin",
    "udhayanidhi": "Udhayanidhi Stalin",
    "udhayanidhi stalin": "Udhayanidhi Stalin",
    "edappadi": "Edappadi K. Palaniswami",
    "eps": "Edappadi K. Palaniswami",
    "seeman": "Seeman (politician)",
    "annamalai": "K. Annamalai",
    "ajith": "Ajith Kumar",
    "rajinikanth": "Rajinikanth",
    "suriya": "Suriya",
    "yuvan": "Yuvan Shankar Raja",
    "anirudh": "Anirudh Ravichander",
    "dhanush": "Dhanush",
    "sivakarthikeyan": "Sivakarthikeyan",
    "str": "Silambarasan",
    "simbu": "Silambarasan",
    "kamal": "Kamal Haasan",
    "kamal haasan": "Kamal Haasan",
    "kamalhaasan": "Kamal Haasan",
    "lokesh kanagaraj": "Lokesh Kanagaraj",
    "arun matheswaran": "Arun Matheswaran",
    "rj balaji": "RJ Balaji",
    "santhanam": "Santhanam",
    "nayanthara": "Nayanthara",
    "trisha": "Trisha Krishnan",
    "sreeleela": "Sreeleela",
    "dhoni": "MS Dhoni",
    "ms dhoni": "MS Dhoni",
    "ruturaj": "Ruturaj Gaikwad",
    "ruturaj gaikwad": "Ruturaj Gaikwad",
    "sanju samson": "Sanju Samson",
    "shreyas iyer": "Shreyas Iyer",
    "shubman gill": "Shubman Gill",
    "rohit sharma": "Rohit Sharma",
    "virat kohli": "Virat Kohli",
    "suryakumar yadav": "Suryakumar Yadav",
    "ishan kishan": "Ishan Kishan",
    "mohammed siraj": "Mohammed Siraj",
    "hardik pandya": "Hardik Pandya",
    "jasprit bumrah": "Jasprit Bumrah",
    "csk": "Chennai Super Kings",
}


def is_valid_image_url(url: str) -> bool:
    if not url or not url.startswith("http"):
        return False
    lower = url.lower()
    if lower.endswith(".svg") or lower.endswith(".gif"):
        return False
    return not any(bad in lower for bad in BAD_IMAGE_KEYWORDS)


def is_blank_or_monochrome_graphic(img: Image.Image) -> bool:
    hsv = img.convert("HSV")
    s_channel = list(hsv.getdata(1))
    avg_saturation = sum(s_channel) / max(1, len(s_channel))

    l_channel = list(img.convert("L").getdata())
    near_white_ratio = sum(1 for px in l_channel if px > 225) / max(1, len(l_channel))

    return avg_saturation < 14.0 and near_white_ratio > 0.55


def download_valid_image(img_url: str, min_w: int = 340, min_h: int = 240) -> Image.Image | None:
    if not is_valid_image_url(img_url):
        return None
    try:
        resp = requests.get(img_url, headers=HEADERS, timeout=8)
        if resp.status_code == 200 and "image" in resp.headers.get("Content-Type", "").lower():
            img = Image.open(BytesIO(resp.content)).convert("RGB")
            if img.width >= min_w and img.height >= min_h:
                if is_blank_or_monochrome_graphic(img):
                    return None
                return img
    except Exception:
        pass
    return None


def fetch_article_lead_image(article_url: str) -> Image.Image | None:
    if not article_url or not article_url.startswith("http"):
        return None

    if article_url in FEED_IMAGE_CACHE:
        cached_url = FEED_IMAGE_CACHE[article_url]
        img = download_valid_image(cached_url)
        if img is None and "maxresdefault.jpg" in cached_url:
            img = download_valid_image(cached_url.replace("maxresdefault.jpg", "hqdefault.jpg"))
        if img is not None:
            return img

    if "reddit.com" in article_url or "youtube.com" in article_url or "news.google.com" in article_url:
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
            r'"image"\s*:\s*\[\s*"(https?://[^"]+)"',
            r'"image"\s*:\s*\{\s*"@type"\s*:\s*"ImageObject"\s*,\s*"url"\s*:\s*"(https?://[^"]+)"',
        ]
        for pat in patterns:
            for match in re.findall(pat, html_text, re.IGNORECASE):
                candidate_url = urljoin(final_url, match.strip())
                img = download_valid_image(candidate_url)
                if img is not None:
                    return img
    except Exception:
        pass
    return None


def fetch_wikipedia_or_commons_image(subject_name: str) -> Image.Image | None:
    if not subject_name:
        return None
    normalized = SUBJECT_ALIASES.get(subject_name.strip().lower(), subject_name.strip())

    try:
        api_url = "https://en.wikipedia.org/w/api.php"
        params = {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": normalized,
            "gsrlimit": 5,
            "prop": "pageimages",
            "piprop": "original|thumbnail",
            "pithumbsize": 1200,
        }
        resp = requests.get(api_url, params=params, headers=HEADERS, timeout=7)
        if resp.status_code == 200:
            pages = resp.json().get("query", {}).get("pages", {})
            for page in pages.values():
                for key in ("original", "thumbnail"):
                    src = page.get(key, {}).get("source", "")
                    img = download_valid_image(src, min_w=300, min_h=260)
                    if img is not None:
                        return img
    except Exception:
        pass

    try:
        commons_url = "https://commons.wikimedia.org/w/api.php"
        params = {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": f"filetype:bitmap {normalized}",
            "gsrnamespace": 6,
            "gsrlimit": 6,
            "prop": "imageinfo",
            "iiprop": "url",
            "iiurlwidth": 1200,
        }
        resp = requests.get(commons_url, params=params, headers=HEADERS, timeout=7)
        if resp.status_code == 200:
            pages = resp.json().get("query", {}).get("pages", {})
            for page in pages.values():
                info_list = page.get("imageinfo", [])
                if info_list:
                    src = info_list[0].get("thumburl") or info_list[0].get("url", "")
                    img = download_valid_image(src, min_w=300, min_h=260)
                    if img is not None:
                        return img
    except Exception:
        pass

    return None


def generate_ai_editorial_cover(ai_scene: str, category: str) -> Image.Image | None:
    fallback_scene = CATEGORY_CONFIG.get(category, {}).get("ai_scene", "")
    base_scene = (ai_scene or fallback_scene).strip()
    if not base_scene:
        return None
    full_prompt = (
        f"{base_scene}, dramatic dark obsidian background, warm golden rim lighting, "
        f"no text, no letters, no watermark, 8k magazine editorial photography"
    )
    seed = random.randint(1000, 999999)
    url = f"https://image.pollinations.ai/prompt/{quote(full_prompt)}?width={CARD_WIDTH}&height={CARD_HEIGHT}&nologo=true&seed={seed}"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=16)
        if resp.status_code == 200 and "image" in resp.headers.get("Content-Type", "").lower():
            img = Image.open(BytesIO(resp.content)).convert("RGB")
            if img.width >= 512 and img.height >= 512:
                return img
    except Exception:
        pass
    return None


def get_cover_photo(draft: dict) -> Image.Image | None:
    source_link = draft.get("source_link", "").strip()
    subject_name = draft.get("subject_name", "").strip()
    headline = draft.get("headline", "").strip()
    category = draft.get("category", "").upper().strip()
    ai_scene = draft.get("ai_visual_scene", "").strip()

    img = fetch_article_lead_image(source_link)
    if img is None:
        img = fetch_wikipedia_or_commons_image(subject_name)
    if img is None and headline:
        for key, alias in SUBJECT_ALIASES.items():
            if re.search(rf"\b{re.escape(key)}\b", headline.lower()):
                img = fetch_wikipedia_or_commons_image(alias)
                if img is not None:
                    break
    if img is None:
        img = generate_ai_editorial_cover(ai_scene, category)
    return img


# ==============================================================================
# CRISP 1080x1080 EDGE-TO-EDGE MAGAZINE COVER RENDERER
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


def fit_cover_crisp_edge_to_edge(img: Image.Image, target_w: int = CARD_WIDTH, target_h: int = CARD_HEIGHT) -> Image.Image:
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
        for candidate_left in (0, excess_w // 2, excess_w):
            crop_box = resized.crop((candidate_left, 0, candidate_left + target_w, int(target_h * 0.65)))
            stat = ImageStat.Stat(crop_box.convert("L"))
            score = stat.stddev[0]
            if score > best_score:
                best_score = score
                best_left = candidate_left
        return resized.crop((best_left, 0, best_left + target_w, target_h))
    else:
        new_w = target_w
        new_h = int(target_w / src_ratio)
        resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
        top = int((new_h - target_h) * 0.12)
        return resized.crop((0, top, target_w, top + target_h))


def render_news_card_with_photo(draft: dict, raw_photo: Image.Image | None, index: int) -> str | None:
    W, H = CARD_WIDTH, CARD_HEIGHT
    ribbon_tag = draft.get("ribbon_tag", "BREAKING NEWS").upper().strip()
    headline = draft.get("headline", "").upper().strip()
    source_link = draft.get("source_link", "").strip()

    if not headline or not source_link.startswith("http") or raw_photo is None:
        return None

    palette = THEME_PALETTES.get(ribbon_tag, {"accent": (255, 214, 0), "badge_text": (15, 23, 42)})
    accent = palette["accent"]
    badge_text_color = palette["badge_text"]

    canvas = fit_cover_crisp_edge_to_edge(raw_photo, W, H)
    canvas = ImageEnhance.Contrast(canvas).enhance(1.10)
    canvas = ImageEnhance.Sharpness(canvas).enhance(1.08)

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
    headline_font = load_font(52)
    meta_font = load_font(24)

    wrapped_lines = textwrap.wrap(headline, width=26)[:4]
    line_height = 62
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
# TELEGRAM DELIVERY & STATUS NOTIFIER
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
    except Exception as e:
        print(f"⚠️ Telegram alert failed: {e}")


def send_to_telegram(image_path: str, draft: dict, index: int) -> bool:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("⚠️ Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID.")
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

    ranked_by_cat = fetch_all_categories_parallel(seen_links)
    drafts, err = generate_batched_drafts(ranked_by_cat)

    photos = []
    if drafts:
        with ThreadPoolExecutor(max_workers=6) as img_exec:
            photos = list(img_exec.map(get_cover_photo, drafts))

    sent_count = 0
    batch_records = []

    for draft, raw_photo in zip(drafts, photos):
        next_idx = sent_count + 1
        card_path = render_news_card_with_photo(draft, raw_photo, next_idx)
        if not card_path:
            continue
        if send_to_telegram(card_path, draft, next_idx):
            sent_count += 1
            src = draft.get("source_link", "")
            if src:
                seen_links.add(src)
            batch_records.append({"index": next_idx, **draft})
        time.sleep(0.5)

    with open(PENDING_FILE, "w", encoding="utf-8") as f:
        json.dump(batch_records, f, indent=2, ensure_ascii=False)

    save_history(seen_links)
    elapsed = round(time.time() - t0, 1)
    print(f"🚀 Sent {sent_count} viral drafts in {elapsed}s!")

    if sent_count == 0:
        short_err = err[:320] or "No new unread articles right now."
        notify_telegram_text(
            f"ℹ️ STAR BOY check complete ({elapsed}s): 0 new cards sent.\nDetails: {short_err}"
        )


if __name__ == "__main__":
    main()
