import os
import re
import html
import json
import time
import random
import calendar
import textwrap
from io import BytesIO
from datetime import datetime, timezone
from urllib.parse import quote, urljoin

import feedparser
import requests
from PIL import Image, ImageDraw, ImageFont, ImageEnhance
from google import genai
from google.genai import types

# ==============================================================================
# CONFIGURATION & SECRETS
# ==============================================================================
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()

HISTORY_FILE = "history.json"
PENDING_FILE = "pending_batch.json"
OUTPUT_DIR = "output_cards"
os.makedirs(OUTPUT_DIR, exist_ok=True)

MAX_ARTICLE_AGE_HOURS = 36

GEMINI_MODELS = [
    "gemini-4-hydrogen",
    "gemini-3.5-flash-lite",
]

PREFERRED_GROQ_MODELS = [
    "qwen/qwen3.8-27b",
    "llama-3.3-70b-versatile",
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "qwen/qwen3-32b",
    "moonshotai/kimi-k2-instruct",
]

# DIRECT VERIFIED PUBLISHERS (NO GOOGLE NEWS REDIRECTS)
RSS_FEEDS = {
    "CINEMA_VERIFIED": [
        "https://indianexpress.com/section/entertainment/tamil/feed/",
        "https://www.pinkvilla.com/rss/south.xml",
        "https://www.indiaglitz.com/tamil/rss/news.xml",
    ],
    "TN_POLITICS_VERIFIED": [
        "https://www.thehindu.com/news/national/tamil-nadu/feeder/default.rss",
        "https://www.thehindu.com/news/cities/chennai/feeder/default.rss",
        "https://timesofindia.indiatimes.com/rssfeeds/2950623.cms",
    ],
    "SPORTS": [
        "https://www.espncricinfo.com/rss/content/story/feeds/0.xml",
        "https://www.thehindu.com/sport/cricket/feeder/default.rss",
        "https://www.thehindu.com/sport/feeder/default.rss",
    ],
    "INDIA_WORLD_TECH": [
        "https://www.thehindu.com/news/national/feeder/default.rss",
        "https://www.thehindu.com/sci-tech/technology/feeder/default.rss",
        "https://www.thehindu.com/news/international/feeder/default.rss",
        "https://feeds.bbci.co.uk/news/world/rss.xml",
    ],
}

# LIVE REDDIT COMMUNITIES FOR KOLLYWOOD & TAMIL NADU BUZZ
REDDIT_FEEDS = {
    "CINEMA_BUZZ": ["kollywood"],
    "TN_BUZZ": ["TamilNadu", "Chennai"],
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
    "TRENDING BUZZ": {"accent": (255, 214, 0), "badge_text": (15, 23, 42)},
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
    "User-Agent": "linux:starboy-news-engine:v2.3 (by /u/starboy_tn_media)",
    "Accept": "application/json",
}

BAD_IMAGE_KEYWORDS = [
    "logo", "default", "placeholder", "icon", "avatar", "sprite",
    "brand", "favicon", "1x1", "pixel", "banner-ad", "gstatic",
    "redditstatic", "redditmedia.com/avatars", "styles.redditmedia",
]

FEED_IMAGE_CACHE: dict[str, str] = {}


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
    trimmed = list(seen_links)[-600:]
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(trimmed, f, indent=2, ensure_ascii=False)


def is_recent_entry(entry) -> bool:
    published_struct = getattr(entry, "published_parsed", None) or getattr(entry, "updated_parsed", None)
    if not published_struct:
        return True
    try:
        pub_ts = calendar.timegm(published_struct)
        now_ts = datetime.now(timezone.utc).timestamp()
        age_hours = (now_ts - pub_ts) / 3600.0
        return age_hours <= MAX_ARTICLE_AGE_HOURS
    except Exception:
        return True


def extract_rss_entry_image(entry, base_url: str) -> str:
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
# PUBLISHER RSS + REDDIT JSON TREND FETCHING
# ==============================================================================
def fetch_reddit_trending(subreddits: list[str], seen_links: set, limit: int = 4) -> list:
    items = []
    now_ts = datetime.now(timezone.utc).timestamp()
    for sub in subreddits:
        url = f"https://www.reddit.com/r/{sub}/hot.json?limit=15"
        try:
            resp = requests.get(url, headers=REDDIT_HEADERS, timeout=12)
            if resp.status_code != 200:
                print(f"⚠️ Reddit r/{sub} status {resp.status_code}")
                continue
            children = resp.json().get("data", {}).get("children", [])
            for child in children:
                post = child.get("data", {})
                if post.get("stickied") or post.get("over_18"):
                    continue
                created_utc = post.get("created_utc", 0)
                if created_utc and ((now_ts - created_utc) / 3600.0) > MAX_ARTICLE_AGE_HOURS:
                    continue
                title = html.unescape(post.get("title", "")).strip()
                permalink = f"https://www.reddit.com{post.get('permalink', '')}".strip()
                selftext = re.sub(r"\s+", " ", html.unescape(post.get("selftext", ""))).strip()
                if not title or not permalink or permalink in seen_links:
                    continue
                if any(skip in title.lower() for skip in ["weekly", "megathread", "daily discussion", "mod post"]):
                    continue

                preview_images = post.get("preview", {}).get("images", [])
                if preview_images:
                    raw_img_url = html.unescape(preview_images[0].get("source", {}).get("url", ""))
                    if raw_img_url.startswith("http"):
                        FEED_IMAGE_CACHE[permalink] = raw_img_url

                items.append({
                    "title": title[:150],
                    "summary": f"[r/{sub} | {post.get('score', 0)} upvotes] {selftext[:100]}",
                    "link": permalink,
                })
                if len(items) >= limit:
                    break
        except Exception as e:
            print(f"⚠️ Reddit r/{sub} error: {e}")
        if len(items) >= limit:
            break
    return items


def fetch_category_candidates(seen_links: set) -> dict:
    collected = {}

    for category, urls in RSS_FEEDS.items():
        print(f"🔎 Scanning {category}...")
        items = []
        limit = 5 if category in ("CINEMA_VERIFIED", "TN_POLITICS_VERIFIED") else 4
        for url in urls:
            try:
                resp = requests.get(url, headers=HEADERS, timeout=12)
                feed = feedparser.parse(resp.content)
                for entry in feed.entries[:12]:
                    if not is_recent_entry(entry):
                        continue
                    link = getattr(entry, "link", "").strip()
                    title = getattr(entry, "title", "").strip()
                    raw_summary = re.sub(r"<[^>]+>", " ", getattr(entry, "summary", ""))
                    clean_summary = re.sub(r"\s+", " ", raw_summary).strip()
                    if link and title and link not in seen_links and not any(x["link"] == link for x in items):
                        rss_img = extract_rss_entry_image(entry, link)
                        if rss_img:
                            FEED_IMAGE_CACHE[link] = rss_img
                        items.append({
                            "title": title[:150],
                            "summary": clean_summary[:110],
                            "link": link,
                        })
                    if len(items) >= limit:
                        break
            except Exception as e:
                print(f"⚠️ RSS error ({url}): {e}")
            if len(items) >= limit:
                break
        if items:
            collected[category] = items

    for buzz_cat, subs in REDDIT_FEEDS.items():
        print(f"🔥 Scanning Reddit {buzz_cat} ({', '.join(subs)})...")
        reddit_items = fetch_reddit_trending(subs, seen_links, limit=4)
        if reddit_items:
            collected[buzz_cat] = reddit_items

    return collected


# ==============================================================================
# AI EDITORIAL GENERATION (40% CINEMA | 30% TN POLITICS | 20% CRICKET | 10% WORLD/TECH)
# ==============================================================================
def build_editorial_prompt(candidates_by_cat: dict) -> str:
    include_second_tn_slot = random.random() < 0.5
    slot_5_instruction = (
        '5. "TN_BUZZ" (from TN_BUZZ or TN_POLITICS_VERIFIED): Second Tamil Nadu political speech, alliance clash, or trending Chennai/TN youth debate. Use "TN POLITICAL BUZZ" or "TAMIL NADU".'
        if include_second_tn_slot
        else '5. "INDIA_WORLD_TECH" (from INDIA_WORLD_TECH): Most shareable Indian/global breaking news, AI/tech milestone, or uplifting story. Use "BREAKING NEWS", "TECH & FUTURE", or "GOOD NEWS".'
    )

    return f"""You are Head Editor for @_.star._.boy.___, a Tamil Nadu youth news, Kollywood & cricket Instagram brand built for DM shares, comment debates, and paid brand/movie collaborations.
Select 5 distinct stories (1 per slot, no duplicate links) matching our exact channel content mix and return ONLY valid JSON: {{"drafts": [...]}}.

SLOTS TO PICK (5 CARDS TOTAL):
1. "CINEMA_UPDATE" (from CINEMA_VERIFIED): Official Kollywood / South cinema first look, teaser, trailer, song drop, release date, or box office milestone. Never pick obscure non-Indian festival reviews. Use ribbon_tag "CINEMA UPDATE".
2. "CINEMA_BUZZ" (from CINEMA_BUZZ or CINEMA_VERIFIED): Hottest Kollywood fan discussion, casting rumor, music director buzz (Yuvan, Anirudh, Sai Abhyankkar), or star clash debate. Use ribbon_tag "CINEMA BUZZ" and frame cautiously ("Fans are buzzing...", "Reports suggest...").
3. "TN_POLITICS" (from TN_POLITICS_VERIFIED or TN_BUZZ): Strongest Tamil Nadu political clash or rally speech (TVK/Vijay vs DMK/Stalin/Udhayanidhi, ADMK, NTK, BJP). Keep tone neutral & balanced so both sides debate in comments without alienating sponsors. Use "TN POLITICS" or "TN POLITICAL BUZZ".
4. "SPORTS" (from SPORTS): Most emotional/shareable CSK (Dhoni, Ruturaj, Sanju Samson), IPL, or Team India cricket story. Use "SPORTS UPDATE" or "SPORTS BUZZ".
{slot_5_instruction}

STRICT RULES:
1. Never use the word "VIRAL" in ribbon_tag.
2. Verified facts -> "CINEMA UPDATE", "TN POLITICS", "TAMIL NADU", "SPORTS UPDATE", "BREAKING NEWS", "TECH & FUTURE", "GOOD NEWS".
   Rumors/Reddit discussions/unconfirmed buzz -> "CINEMA BUZZ", "TN POLITICAL BUZZ", "SPORTS BUZZ", "WORLD BUZZ", "TRENDING BUZZ".
3. "source_link": MUST copy the exact non-empty "link" URL from the chosen candidate.
4. "headline": High-curiosity uppercase 6-11 words (magazine cover style).
5. "subject_name": Single famous person's full name in the story (e.g., "Vijay", "M. K. Stalin", "Yuvan Shankar Raja", "Ajith Kumar", "Rajinikanth", "Shreyas Iyer", "Shubman Gill", "MS Dhoni").
6. "ai_visual_scene": Dramatic, text-free cinematic scene description (10-15 words) representing the story's mood/setting (e.g., "Chepauk cricket stadium under dramatic night floodlights with golden sparks, photorealistic editorial photography") used only if no press/Wikipedia photo exists.
7. "caption": 3 punchy sentences + 1 natural debate/tag-a-friend question (NEVER write the label "Question:") + 5 relevant hashtags including #StarBoyNews.

CANDIDATES:
{json.dumps(candidates_by_cat, ensure_ascii=False)}

JSON SCHEMA:
{{"drafts": [{{"category": "CINEMA_UPDATE", "source_link": "https://...", "ribbon_tag": "CINEMA UPDATE", "headline": "UPPERCASE HEADLINE", "subject_name": "Vijay", "ai_visual_scene": "Dramatic cinema premiere spotlights on dark stage, photorealistic editorial", "caption": "Caption + natural CTA + #hashtags"}}]}}"""


def parse_drafts_json(raw_text: str) -> list:
    cleaned = re.sub(r"^```json\s*|\s*```$", "", raw_text.strip(), flags=re.IGNORECASE)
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


def get_available_groq_models() -> list:
    skip_keywords = [
        "whisper", "guard", "tts", "embed", "vision",
        "orpheus", "safeguard", "arabic", "allam", "compound",
    ]
    try:
        resp = requests.get(
            "https://api.groq.com/openai/v1/models",
            headers={"Authorization": f"Bearer {GROQ_API_KEY}"},
            timeout=15,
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
    except Exception as e:
        print(f"⚠️ Could not fetch Groq model list: {e}")
    return PREFERRED_GROQ_MODELS


def generate_batch_drafts(candidates_by_cat: dict) -> tuple[list, str]:
    if not candidates_by_cat:
        return [], "No fresh articles found within the last 36 hours."

    prompt = build_editorial_prompt(candidates_by_cat)
    errors = []

    if GEMINI_API_KEY:
        try:
            client = (
                genai.Client(vertexai=True, api_key=GEMINI_API_KEY)
                if GEMINI_API_KEY.startswith("AQ.")
                else genai.Client(api_key=GEMINI_API_KEY)
            )
            for model_name in GEMINI_MODELS:
                try:
                    print(f"🤖 Drafting weighted batch with {model_name}...")
                    response = client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            temperature=0.45,
                            max_output_tokens=3200,
                            response_mime_type="application/json",
                        ),
                    )
                    drafts = parse_drafts_json(response.text or "")
                    if drafts:
                        return drafts, ""
                except Exception as e:
                    err = f"{model_name}: {str(e)[:120]}"
                    errors.append(err)
                    print(f"⚠️ {err}")
        except Exception as e:
            errors.append(str(e)[:120])

    if GROQ_API_KEY:
        groq_models = get_available_groq_models()
        for groq_model in groq_models:
            try:
                print(f"⚡ Drafting weighted batch with Groq ({groq_model})...")
                resp = requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {GROQ_API_KEY}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": groq_model,
                        "temperature": 0.45,
                        "max_tokens": 3200,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {
                                "role": "system",
                                "content": "Return ONLY complete, valid JSON with key 'drafts'.",
                            },
                            {"role": "user", "content": prompt},
                        ],
                    },
                    timeout=45,
                )
                if resp.status_code == 200:
                    content = resp.json()["choices"][0]["message"]["content"]
                    drafts = parse_drafts_json(content)
                    if drafts:
                        return drafts, ""
                    err = f"{groq_model}: empty drafts"
                else:
                    err = f"{groq_model} ({resp.status_code}): {resp.text[:160]}"
                errors.append(err)
                print(f"⚠️ {err}")
            except Exception as e:
                err = f"{groq_model}: {str(e)[:120]}"
                errors.append(err)
                print(f"⚠️ {err}")

    summary_err = " | ".join(errors[:2]) if errors else "No valid API key configured."
    return [], summary_err


# ==============================================================================
# 4-LAYER PHOTO ENGINE (RSS/ARTICLE -> WIKI/COMMONS -> FREE AI EDITORIAL COVER)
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
    "kamal": "Kamal Haasan",
    "kamal haasan": "Kamal Haasan",
    "lokesh kanagaraj": "Lokesh Kanagaraj",
    "nayanthara": "Nayanthara",
    "trisha": "Trisha Krishnan",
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
    "hardik pandya": "Hardik Pandya",
    "jasprit bumrah": "Jasprit Bumrah",
    "kl rahul": "KL Rahul",
    "rishabh pant": "Rishabh Pant",
    "ashton turner": "Ashton Turner",
    "csk": "Chennai Super Kings",
}

CATEGORY_AI_SCENES = {
    "CINEMA_UPDATE": "Dramatic cinema premiere stage with golden spotlights and film camera lens flare, dark moody background, photorealistic magazine cover",
    "CINEMA_BUZZ": "Kollywood recording studio and cinema projector beam in dark atmospheric room with warm gold rim lighting, photorealistic",
    "TN_POLITICS": "Chennai iconic skyline and public rally stage under dramatic evening sky with warm golden light, photorealistic editorial photography",
    "TN_BUZZ": "Vibrant Chennai city twilight street lights and Marina coast atmosphere, moody cinematic dark tones, photorealistic",
    "SPORTS": "Packed cricket stadium under intense night floodlights with golden stadium haze, photorealistic sports magazine photography",
    "INDIA_WORLD_TECH": "Futuristic glowing digital globe and modern metropolitan skyline at night, dark obsidian and gold accents, photorealistic",
}


def is_valid_image_url(url: str) -> bool:
    if not url or not url.startswith("http"):
        return False
    lower = url.lower()
    if lower.endswith(".svg") or lower.endswith(".gif"):
        return False
    return not any(bad in lower for bad in BAD_IMAGE_KEYWORDS)


def download_valid_image(img_url: str, min_w: int = 340, min_h: int = 240) -> Image.Image | None:
    if not is_valid_image_url(img_url):
        return None
    try:
        resp = requests.get(img_url, headers=HEADERS, timeout=14)
        if resp.status_code == 200 and "image" in resp.headers.get("Content-Type", "").lower():
            img = Image.open(BytesIO(resp.content)).convert("RGB")
            if img.width >= min_w and img.height >= min_h:
                return img
    except Exception:
        pass
    return None


def fetch_article_lead_image(article_url: str) -> Image.Image | None:
    if not article_url or not article_url.startswith("http"):
        return None

    # Layer 1: RSS media / Reddit preview image
    if article_url in FEED_IMAGE_CACHE:
        img = download_valid_image(FEED_IMAGE_CACHE[article_url])
        if img is not None:
            print("🖼️ Matched RSS/Reddit feed media image!")
            return img

    if "reddit.com" in article_url:
        return None

    # Layer 2: Direct article page og:image / twitter:image / JSON-LD
    try:
        resp = requests.get(article_url, headers=HEADERS, timeout=12, allow_redirects=True)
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
                    print(f"🖼️ Matched exact article photo: {candidate_url[:70]}...")
                    return img
    except Exception as e:
        print(f"⚠️ Article image fetch skipped: {e}")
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
        resp = requests.get(api_url, params=params, headers=HEADERS, timeout=10)
        if resp.status_code == 200:
            pages = resp.json().get("query", {}).get("pages", {})
            for page in pages.values():
                for key in ("original", "thumbnail"):
                    src = page.get(key, {}).get("source", "")
                    img = download_valid_image(src, min_w=300, min_h=260)
                    if img is not None:
                        print(f"🖼️ Matched Wikipedia photo for '{normalized}'")
                        return img
    except Exception as e:
        print(f"⚠️ Wikipedia search skipped: {e}")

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
        resp = requests.get(commons_url, params=params, headers=HEADERS, timeout=10)
        if resp.status_code == 200:
            pages = resp.json().get("query", {}).get("pages", {})
            for page in pages.values():
                info_list = page.get("imageinfo", [])
                if info_list:
                    src = info_list[0].get("thumburl") or info_list[0].get("url", "")
                    img = download_valid_image(src, min_w=300, min_h=260)
                    if img is not None:
                        print(f"🖼️ Matched Wikimedia Commons photo for '{normalized}'")
                        return img
    except Exception as e:
        print(f"⚠️ Commons search skipped: {e}")

    return None


def generate_ai_editorial_cover(ai_scene: str, category: str) -> Image.Image | None:
    """Layer 4: Free zero-key AI editorial background via Pollinations Flux when no real photo exists."""
    base_scene = (ai_scene or CATEGORY_AI_SCENES.get(category, "")).strip()
    if not base_scene:
        return None
    full_prompt = (
        f"{base_scene}, dramatic dark obsidian background, warm golden rim lighting, "
        f"no text, no letters, no watermark, 8k magazine editorial photography"
    )
    seed = random.randint(1000, 999999)
    url = f"https://image.pollinations.ai/prompt/{quote(full_prompt)}?width=1080&height=1350&nologo=true&seed={seed}"
    try:
        print(f"🎨 Generating AI editorial cover ({base_scene[:55]}...)...")
        resp = requests.get(url, headers=HEADERS, timeout=30)
        if resp.status_code == 200 and "image" in resp.headers.get("Content-Type", "").lower():
            img = Image.open(BytesIO(resp.content)).convert("RGB")
            if img.width >= 512 and img.height >= 512:
                return img
    except Exception as e:
        print(f"⚠️ AI cover generation skipped: {e}")
    return None


def get_cover_photo(draft: dict) -> Image.Image | None:
    source_link = draft.get("source_link", "").strip()
    subject_name = draft.get("subject_name", "").strip()
    headline = draft.get("headline", "").strip()
    category = draft.get("category", "").upper().strip()
    ai_scene = draft.get("ai_visual_scene", "").strip()

    # 1. RSS media / Reddit preview / Article og:image
    img = fetch_article_lead_image(source_link)
    # 2. Named person/team portrait on Wikipedia or Wikimedia Commons
    if img is None:
        img = fetch_wikipedia_or_commons_image(subject_name)
    # 3. Keyword match from headline against known players/actors/leaders
    if img is None and headline:
        for key, alias in SUBJECT_ALIASES.items():
            if re.search(rf"\b{re.escape(key)}\b", headline.lower()):
                img = fetch_wikipedia_or_commons_image(alias)
                if img is not None:
                    break
    # 4. Free AI editorial scene cover so high-engagement news is never skipped
    if img is None:
        img = generate_ai_editorial_cover(ai_scene, category)
    return img


# ==============================================================================
# 1080x1350 PORTRAIT CARD RENDERER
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


def fit_cover_top_biased(img: Image.Image, target_w: int = 1080, target_h: int = 1350) -> Image.Image:
    src_ratio = img.width / img.height
    dst_ratio = target_w / target_h
    if src_ratio > dst_ratio:
        new_h = target_h
        new_w = int(target_h * src_ratio)
        resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
        left = (new_w - target_w) // 2
        return resized.crop((left, 0, left + target_w, target_h))
    else:
        new_w = target_w
        new_h = int(target_w / src_ratio)
        resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
        top = int((new_h - target_h) * 0.12)
        return resized.crop((0, top, target_w, top + target_h))


def render_news_card(draft: dict, index: int) -> str | None:
    W, H = 1080, 1350
    ribbon_tag = draft.get("ribbon_tag", "BREAKING NEWS").upper().strip()
    headline = draft.get("headline", "").upper().strip()
    source_link = draft.get("source_link", "").strip()

    if not headline or not source_link.startswith("http"):
        print(f"⚠️ Skipping incomplete draft #{index} (missing headline or source link).")
        return None

    raw_photo = get_cover_photo(draft)
    if raw_photo is None:
        print(f"⚠️ Skipping draft #{index} ('{headline}') because no valid cover photo was found.")
        return None

    palette = THEME_PALETTES.get(ribbon_tag, {"accent": (255, 214, 0), "badge_text": (15, 23, 42)})
    accent = palette["accent"]
    badge_text_color = palette["badge_text"]

    # 1. Background cover photo
    canvas = fit_cover_top_biased(raw_photo, W, H)
    canvas = ImageEnhance.Contrast(canvas).enhance(1.08)

    # 2. Smooth bottom black gradient fade
    gradient = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    g_draw = ImageDraw.Draw(gradient)
    fade_start = int(H * 0.38)
    for y in range(fade_start, H):
        progress = (y - fade_start) / (H - fade_start)
        alpha = int(min(248, (progress ** 1.55) * 255))
        g_draw.line([(0, y), (W, y)], fill=(8, 10, 16, alpha))

    canvas = Image.alpha_composite(canvas.convert("RGBA"), gradient)
    draw = ImageDraw.Draw(canvas)

    # 3. Fonts
    tag_font = load_font(30)
    headline_font = load_font(58)
    meta_font = load_font(26)

    # 4. Wrap headline lines & compute bottom layout
    wrapped_lines = textwrap.wrap(headline, width=24)[:4]
    line_height = 70
    block_height = len(wrapped_lines) * line_height
    bottom_margin = 115
    headline_top = H - bottom_margin - block_height

    # 5. Slanted ribbon tag above headline
    tag_bbox = draw.textbbox((0, 0), ribbon_tag, font=tag_font)
    tag_w = (tag_bbox[2] - tag_bbox[0]) + 48
    tag_h = 52
    ribbon_x = 68
    ribbon_y = headline_top - tag_h - 26
    slant = 16

    ribbon_poly = [
        (ribbon_x + slant, ribbon_y),
        (ribbon_x + tag_w + slant, ribbon_y),
        (ribbon_x + tag_w, ribbon_y + tag_h),
        (ribbon_x, ribbon_y + tag_h),
    ]
    draw.polygon(ribbon_poly, fill=accent)
    draw.text((ribbon_x + 26, ribbon_y + 10), ribbon_tag, font=tag_font, fill=badge_text_color)

    # 6. Vertical accent bar + headline text
    bar_x = 68
    draw.rectangle([bar_x, headline_top + 6, bar_x + 10, headline_top + block_height - 6], fill=accent)

    curr_y = headline_top
    for line in wrapped_lines:
        draw.text((bar_x + 28, curr_y), line, font=headline_font, fill=(255, 255, 255))
        curr_y += line_height

    # 7. Footer bar: DD/MM/YYYY date stamp & @_.star._.boy.___ handle
    footer_y = H - 72
    draw.line([(68, footer_y - 16), (W - 68, footer_y - 16)], fill=(255, 255, 255, 65), width=2)
    date_str = datetime.now().strftime("%d/%m/%Y")
    draw.text((68, footer_y), date_str, font=meta_font, fill=accent)

    handle = "@_.star._.boy.___"
    h_bbox = draw.textbbox((0, 0), handle, font=meta_font)
    h_w = h_bbox[2] - h_bbox[0]
    draw.text((W - 68 - h_w, footer_y), handle, font=meta_font, fill=(226, 232, 240))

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
            timeout=15,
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
                timeout=30,
            )
        if resp.status_code == 200:
            return True
        print(f"⚠️ Telegram API error ({resp.status_code}): {resp.text}")
    except Exception as e:
        print(f"⚠️ Telegram send failed: {e}")
    return False


# ==============================================================================
# MAIN RUNNER
# ==============================================================================
def main():
    seen_links = load_history()
    candidates = fetch_category_candidates(seen_links)
    drafts, error_reason = generate_batch_drafts(candidates)

    sent_count = 0
    batch_records = []

    for draft in drafts:
        next_idx = sent_count + 1
        card_path = render_news_card(draft, next_idx)
        if not card_path:
            continue
        if send_to_telegram(card_path, draft, next_idx):
            sent_count += 1
            src = draft.get("source_link", "")
            if src:
                seen_links.add(src)
            batch_records.append({"index": next_idx, **draft})
        time.sleep(1.5)

    with open(PENDING_FILE, "w", encoding="utf-8") as f:
        json.dump(batch_records, f, indent=2, ensure_ascii=False)

    save_history(seen_links)
    print(f"🚀 Sent {sent_count} category drafts to Telegram!")

    if sent_count == 0:
        short_err = (error_reason or "No complete drafts with valid cover photos.")[:350]
        notify_telegram_text(
            f"⚠️ STAR BOY run finished with 0 drafts sent.\nReason: {short_err}"
        )


if __name__ == "__main__":
    main()
