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
from datetime import datetime, timezone
from urllib.parse import quote, urljoin

import feedparser
import requests
from PIL import Image, ImageDraw, ImageFont, ImageEnhance, ImageStat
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

MAX_ARTICLE_AGE_HOURS = 30
CARDS_PER_CATEGORY = 4

CARD_WIDTH = 1080
CARD_HEIGHT = 1080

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

# High-velocity Kollywood, TN Politics & Cricket keywords for trend ranking
TREND_BOOST_KEYWORDS = {
    # Kollywood Stars, Directors & Music Directors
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
    # Tamil Nadu Politics & Viral Figures
    "tvk", "stalin", "dmk", "udhayanidhi", "edappadi", "admk", "aiadmk",
    "seeman", "ntk", "annamalai", "bjp", "chennai", "tamil nadu", "vandalur",
    "holiday", "bail", "governor", "assembly", "election",
    # Cricket & CSK
    "dhoni", "csk", "ruturaj", "sanju samson", "kohli", "rohit", "shubman",
    "ishan kishan", "shreyas", "siraj", "bumrah", "hardik", "ipl", "chepauk",
    "world cup", "ind vs", "india vs",
}

# 4 CORE CONTENT PILLARS (DEDICATED KOLLYWOOD TRADE FEEDS + REDDIT + NEWS)
CATEGORY_CONFIG = {
    "CINEMA": {
        "label": "Kollywood & South Cinema Buzz",
        "rss": [
            "https://www.cinemaexpress.com/feed",
            "https://www.behindwoods.com/rss/tamil-movies-cinema-news.xml",
            "https://www.indiaglitz.com/tamil/rss/news.xml",
            "https://www.galatta.com/rss/tamil-cinema-news.xml",
            "https://www.pinkvilla.com/rss/south.xml",
            "https://www.123telugu.com/feed",
            "https://indianexpress.com/section/entertainment/tamil/feed/",
            # Official Tamil Cinema Music/Studio YouTube Feeds
            "https://www.youtube.com/feeds/videos.xml?channel_id=UCn4rEMqKtwBQ6-oEwbd4PcA",  # Think Music India
            "https://www.youtube.com/feeds/videos.xml?channel_id=UC4zWG9LccdWGUlF77LZ8toA",  # Sony Music South
            "https://www.youtube.com/feeds/videos.xml?channel_id=UCBnxEdpoZhmSCGU1Qz_2cQA",  # Sun TV
        ],
        "reddit": ["kollywood"],
        "default_tag": "CINEMA UPDATE",
        "allowed_tags": ["CINEMA UPDATE", "CINEMA BUZZ", "OFFICIAL"],
        "editorial_rule": (
            "Write like @chennaiist! Pick ONLY viral Kollywood & South Cinema updates that fans share immediately: "
            "1) Direct quotes from actors/directors/music directors at audio launches or interviews (include '- Speaker Name' in quote_author), "
            "2) Official first-look posters, title announcements, cameo confirmations, or X/Instagram posts by stars (e.g., Anirudh, Yuvan, Suriya, Rajini, Kamal, SK, STR), "
            "3) Shooting-spot photos or box-office/clash buzz. "
            "NEVER pick boring festival film reviews, generic Bollywood gossip, or TV serial news!"
        ),
        "ai_scene": "Dramatic Kollywood cinema premiere stage with golden spotlights and camera lens flare, dark moody obsidian background, photorealistic",
    },
    "TAMIL_NADU": {
        "label": "Tamil Nadu Politics & City Trends",
        "rss": [
            "https://www.thehindu.com/news/national/tamil-nadu/feeder/default.rss",
            "https://www.thehindu.com/news/cities/chennai/feeder/default.rss",
            "https://timesofindia.indiatimes.com/rssfeeds/2950623.cms",
        ],
        "reddit": ["TamilNadu", "Chennai"],
        "default_tag": "TN POLITICS",
        "allowed_tags": ["TN POLITICS", "TN POLITICAL BUZZ", "TAMIL NADU", "TRENDING BUZZ"],
        "editorial_rule": (
            "Pick ONLY high-impact Tamil Nadu news that affects daily life or sparks youth debate: "
            "school/college rain or wildlife holidays, court orders, major political clashes/speeches (TVK/Vijay, DMK/Stalin/Udhayanidhi, ADMK, NTK, BJP), "
            "or viral Chennai/TN trending incidents. Skip dry tenders or routine meetings."
        ),
        "ai_scene": "Chennai iconic skyline and public rally stage under dramatic evening sky with warm golden light, photorealistic editorial photography",
    },
    "SPORTS": {
        "label": "Cricket & Sports Trends",
        "rss": [
            "https://www.espncricinfo.com/rss/content/story/feeds/0.xml",
            "https://www.thehindu.com/sport/cricket/feeder/default.rss",
            "https://www.thehindu.com/sport/feeder/default.rss",
        ],
        "reddit": ["Cricket", "csk"],
        "default_tag": "SPORTS UPDATE",
        "allowed_tags": ["SPORTS UPDATE", "SPORTS BUZZ"],
        "editorial_rule": (
            "Pick ONLY viral cricket & sports stories: player quotes (with '- Player Name' in quote_author), "
            "CSK/Dhoni/Ruturaj/Sanju Samson buzz, Team India (Rohit, Kohli, Gill, Ishan Kishan, Siraj, Bumrah) moments, or major match records."
        ),
        "ai_scene": "Packed cricket stadium under intense night floodlights with golden stadium haze, photorealistic sports magazine photography",
    },
    "INDIA_WORLD": {
        "label": "Viral India, World & Tech",
        "rss": [
            "https://www.thehindu.com/news/national/feeder/default.rss",
            "https://www.thehindu.com/sci-tech/technology/feeder/default.rss",
            "https://www.thehindu.com/news/international/feeder/default.rss",
            "https://feeds.bbci.co.uk/news/world/rss.xml",
        ],
        "reddit": ["india"],
        "default_tag": "BREAKING NEWS",
        "allowed_tags": ["BREAKING NEWS", "WORLD BUZZ", "TECH & FUTURE", "GOOD NEWS"],
        "editorial_rule": (
            "Pick ONLY viral national announcements, big infrastructure/tech milestones, or global breaking news young Indians share."
        ),
        "ai_scene": "Futuristic glowing digital globe and modern metropolitan skyline at night, dark obsidian and gold accents, photorealistic",
    },
}

THEME_PALETTES = {
    "OFFICIAL": {"accent": (255, 214, 0), "badge_text": (15, 23, 42)},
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
    "User-Agent": "linux:starboy-news-engine:v5.0 (by /u/starboy_tn_media)",
    "Accept": "application/json",
}

BAD_IMAGE_KEYWORDS = [
    "logo", "default", "placeholder", "icon", "avatar", "sprite",
    "brand", "favicon", "1x1", "pixel", "banner-ad", "gstatic",
    "redditstatic", "redditmedia.com/avatars", "styles.redditmedia",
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
        return 10.0
    try:
        pub_ts = calendar.timegm(published_struct)
        now_ts = datetime.now(timezone.utc).timestamp()
        return max(0.0, (now_ts - pub_ts) / 3600.0)
    except Exception:
        return 10.0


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
# VIRALITY SCORING & TREND RANKING ENGINE
# ==============================================================================
def score_trend_velocity(item: dict, cross_source_tokens: Counter) -> float:
    title_lower = item["title"].lower()
    score = item.get("base_engagement", 0.0)

    for kw in TREND_BOOST_KEYWORDS:
        if kw in title_lower:
            score += 28.0

    # Extra boost for direct quote headlines (e.g. 'Actor X says...', 'Director Y reveals...')
    if any(q in title_lower for q in ["'", "\"", "says", "reveals", "confirms", "opens up", "shares"]):
        score += 18.0

    words = set(re.findall(r"\b[a-z]{4,}\b", title_lower))
    for w in words:
        if cross_source_tokens[w] >= 2:
            score += 18.0 * (cross_source_tokens[w] - 1)

    age_hours = item.get("age_hours", 10.0)
    score += max(0.0, (MAX_ARTICLE_AGE_HOURS - age_hours) * 1.5)
    return score


def fetch_reddit_trending(subreddits: list[str], bucket_name: str, seen_links: set, limit: int = 7) -> list:
    items = []
    now_ts = datetime.now(timezone.utc).timestamp()
    for sub in subreddits:
        url = f"https://www.reddit.com/r/{sub}/hot.json?limit=25"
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
                age_hours = ((now_ts - created_utc) / 3600.0) if created_utc else 10.0
                if age_hours > MAX_ARTICLE_AGE_HOURS:
                    continue

                upvotes = post.get("score", 0)
                comments = post.get("num_comments", 0)
                if upvotes < 20 and comments < 6:
                    continue

                title = html.unescape(post.get("title", "")).strip()
                permalink = f"https://www.reddit.com{post.get('permalink', '')}".strip()
                selftext = re.sub(r"\s+", " ", html.unescape(post.get("selftext", ""))).strip()
                if not title or not permalink or permalink in seen_links:
                    continue
                if any(skip in title.lower() for skip in ["weekly", "megathread", "daily discussion", "mod post", "trailer thread"]):
                    continue

                preview_images = post.get("preview", {}).get("images", [])
                if preview_images:
                    raw_img_url = html.unescape(preview_images[0].get("source", {}).get("url", ""))
                    if raw_img_url.startswith("http"):
                        FEED_IMAGE_CACHE[permalink] = raw_img_url

                LINK_SOURCE_BUCKET[permalink] = bucket_name
                engagement_points = min(220.0, (upvotes * 0.45) + (comments * 1.6))
                items.append({
                    "title": title[:160],
                    "summary": f"[r/{sub}: {upvotes} upvotes, {comments} comments] {selftext[:120]}",
                    "link": permalink,
                    "age_hours": age_hours,
                    "base_engagement": engagement_points,
                })
        except Exception as e:
            print(f"⚠️ Reddit r/{sub} error: {e}")

    items.sort(key=lambda x: x["base_engagement"], reverse=True)
    return items[:limit]


def fetch_candidates_for_category(cat_key: str, cfg: dict, seen_links: set) -> list:
    print(f"🔎 Scanning & ranking trends for {cat_key} ({cfg['label']})...")
    raw_items = []

    for url in cfg["rss"]:
        try:
            resp = requests.get(url, headers=HEADERS, timeout=12)
            feed = feedparser.parse(resp.content)
            for entry in feed.entries[:18]:
                age_hours = get_entry_age_hours(entry)
                if age_hours > MAX_ARTICLE_AGE_HOURS:
                    continue
                link = getattr(entry, "link", "").strip()
                title = getattr(entry, "title", "").strip()
                raw_summary = re.sub(r"<[^>]+>", " ", getattr(entry, "summary", ""))
                clean_summary = re.sub(r"\s+", " ", raw_summary).strip()

                if "youtube.com" in link and not any(
                    k in title.lower() for k in ["teaser", "trailer", "first look", "glimpse", "promo", "official", "song", "lyrical", "speech"]
                ):
                    continue

                if link and title and link not in seen_links and not any(x["link"] == link for x in raw_items):
                    rss_img = extract_rss_entry_image(entry, link)
                    if rss_img:
                        FEED_IMAGE_CACHE[link] = rss_img
                    LINK_SOURCE_BUCKET[link] = cat_key
                    raw_items.append({
                        "title": title[:160],
                        "summary": clean_summary[:120],
                        "link": link,
                        "age_hours": age_hours,
                        "base_engagement": 22.0 if "youtube.com" in link else 12.0,
                    })
        except Exception as e:
            print(f"⚠️ RSS error ({url}): {e}")

    if cfg["reddit"]:
        reddit_items = fetch_reddit_trending(cfg["reddit"], cat_key, seen_links, limit=7)
        for r_item in reddit_items:
            if not any(x["link"] == r_item["link"] for x in raw_items):
                raw_items.append(r_item)

    token_counts: Counter = Counter()
    stop_words = {"with", "from", "that", "this", "after", "over", "into", "says", "will", "have", "news", "video", "official"}
    for it in raw_items:
        words = set(re.findall(r"\b[a-z]{4,}\b", it["title"].lower())) - stop_words
        for w in words:
            token_counts[w] += 1

    for it in raw_items:
        it["trend_score"] = round(score_trend_velocity(it, token_counts), 1)
    raw_items.sort(key=lambda x: x["trend_score"], reverse=True)

    return [
        {
            "title": x["title"],
            "summary": x["summary"],
            "link": x["link"],
            "trend_score": x["trend_score"],
        }
        for x in raw_items[:10]
    ]


# ==============================================================================
# PER-CATEGORY AI EDITORIAL GENERATION (@chennaiist VIRAL QUOTE & UPDATE STYLE)
# ==============================================================================
def build_category_prompt(cat_key: str, cfg: dict, candidates: list, count: int = CARDS_PER_CATEGORY) -> str:
    allowed_str = ", ".join(f'"{t}"' for t in cfg["allowed_tags"])
    return f"""You are Head Content Editor for @_.star._.boy.___ (a viral Tamil Nadu pop-culture, Kollywood & cricket Instagram page styled like @chennaiist).
From the candidates below in **{cfg['label']}**, pick ONLY the **{count} most viral, fan-shareable updates** and return ONLY valid JSON: {{"drafts": [...]}}.

CATEGORY INSTRUCTION:
{cfg['editorial_rule']}

WRITING STYLE (@chennaiist FORMAT):
- Instead of boring newspaper headlines, write crisp, punchy **1–2 sentence statements or direct quotes** that fans immediately share!
- Examples of great `headline` style:
  * "Back with The One." (with `quote_author`: "- Anirudh")
  * "Producer Thanu confirms that Sandeep Reddy Vanga has made a cameo in Arasan." (with `quote_author`: "")
  * "I'm doing a film with STR." (with `quote_author`: "- Santhanam")
  * "Superstar Rajinikanth and Kamal Haasan from the sets of Dharman 🔥" (with `quote_author`: "")
  * "Suriya 49 — Directed by Arun Matheswaran, an Anirudh Musical." (with `quote_author`: "")

STRICT RULES:
1. Allowed `ribbon_tag` values ONLY: {allowed_str}. Never use the word "VIRAL".
2. FACTUAL GROUNDING: Stick strictly to the facts, names, and quotes in each candidate. Never invent cities or fake quotes.
3. "source_link": Copy the exact non-empty "link" URL from the chosen candidate.
4. "headline": Crisp, high-impact 7–16 words (sentence case—NOT all-caps—so it reads like an authentic social media breaking card).
5. "quote_author": If the headline is a direct quote or statement by a person, put "- Name" (e.g., "- Anirudh", "- RJ Balaji", "- Shubman Gill"); otherwise leave empty `""`.
6. "subject_name": Single most famous star, leader, or cricketer in the story (e.g., "Anirudh Ravichander", "Suriya", "Vijay", "Rajinikanth", "Sivakarthikeyan", "Shubman Gill").
7. "ai_visual_scene": Dramatic, text-free cinematic scene description (10-15 words) used only if no real photo exists.
8. "caption": 2 punchy hook sentences + 1 natural fan debate question + `"Follow @_.star._.boy.___ for instant TN & Cinema alerts ⚡"` + 5 hashtags including #StarBoyNews.

CANDIDATES:
{json.dumps(candidates, ensure_ascii=False)}

JSON SCHEMA:
{{"drafts": [{{"category": "{cat_key}", "source_link": "https://...", "ribbon_tag": "{cfg['default_tag']}", "headline": "Punchy social statement or quote here", "quote_author": "- Speaker Name", "subject_name": "Star Name", "ai_visual_scene": "Cinematic editorial background description", "caption": "Caption + CTA + #hashtags"}}]}}"""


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


def sanitize_category_drafts(drafts: list, cat_key: str, cfg: dict) -> list:
    fixed = []
    seen = set()
    for d in drafts:
        link = d.get("source_link", "").strip()
        if not link or link in seen:
            continue
        seen.add(link)
        d["category"] = cat_key
        tag = d.get("ribbon_tag", "").upper().strip()
        if tag not in cfg["allowed_tags"]:
            d["ribbon_tag"] = cfg["default_tag"]
        fixed.append(d)
    return fixed[:CARDS_PER_CATEGORY]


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


def generate_category_drafts(
    cat_key: str, cfg: dict, candidates: list, groq_models: list
) -> tuple[list, str]:
    if not candidates:
        return [], f"No fresh trending articles for {cat_key}."

    target_count = min(CARDS_PER_CATEGORY, len(candidates))
    prompt = build_category_prompt(cat_key, cfg, candidates, count=target_count)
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
                    print(f"🤖 Drafting top {cat_key} trends with {model_name}...")
                    response = client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            temperature=0.45,
                            max_output_tokens=2600,
                            response_mime_type="application/json",
                        ),
                    )
                    drafts = sanitize_category_drafts(parse_drafts_json(response.text or ""), cat_key, cfg)
                    if drafts:
                        return drafts, ""
                except Exception as e:
                    err = f"{model_name}: {str(e)[:120]}"
                    errors.append(err)
                    print(f"⚠️ {err}")
        except Exception as e:
            errors.append(str(e)[:120])

    if GROQ_API_KEY:
        for groq_model in groq_models:
            try:
                print(f"⚡ Drafting top {cat_key} trends with Groq ({groq_model})...")
                resp = requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {GROQ_API_KEY}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": groq_model,
                        "temperature": 0.45,
                        "max_tokens": 2600,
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
                    drafts = sanitize_category_drafts(parse_drafts_json(content), cat_key, cfg)
                    if drafts:
                        return drafts, ""
                    err = f"{groq_model}: empty drafts"
                elif resp.status_code == 429:
                    err = f"{groq_model} rate limited (429), sleeping 5s..."
                    print(f"⚠️ {err}")
                    time.sleep(5)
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
# 4-LAYER PHOTO ENGINE (RSS/YT/REDDIT -> ARTICLE -> WIKI/COMMONS -> FREE AI)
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

    if article_url in FEED_IMAGE_CACHE:
        cached_url = FEED_IMAGE_CACHE[article_url]
        img = download_valid_image(cached_url)
        if img is None and "maxresdefault.jpg" in cached_url:
            img = download_valid_image(cached_url.replace("maxresdefault.jpg", "hqdefault.jpg"))
        if img is not None:
            print("🖼️ Matched RSS/YouTube/Reddit media image!")
            return img

    if "reddit.com" in article_url or "youtube.com" in article_url:
        return None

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
    fallback_scene = CATEGORY_CONFIG.get(category, {}).get("ai_scene", "")
    base_scene = (ai_scene or fallback_scene).strip()
    if not base_scene:
        return None
    full_prompt = (
        f"{base_scene}, dramatic dark obsidian background, warm golden rim lighting, "
        f"no text, no letters, no watermark, 8k magazine editorial photography"
    )
    seed = random.randint(1000, 999999)
    url = f"https://image.pollinations.ai/prompt/{quote(full_prompt)}?width={CARD_WIDTH}&height=740&nologo=true&seed={seed}"
    try:
        print(f"🎨 Generating AI editorial cover ({base_scene[:55]}...)...")
        resp = requests.get(url, headers=HEADERS, timeout=30)
        if resp.status_code == 200 and "image" in resp.headers.get("Content-Type", "").lower():
            img = Image.open(BytesIO(resp.content)).convert("RGB")
            if img.width >= 512 and img.height >= 400:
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
# @chennaiist-STYLE 1080x1080 TOP-HEADER + FULL UNCROPPED PHOTO RENDERER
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


def fit_photo_panel(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    """Fits photo into the bottom 1080x740 panel cleanly without slicing faces or adding blur."""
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
            crop_box = resized.crop((candidate_left, 0, candidate_left + target_w, int(target_h * 0.75)))
            stat = ImageStat.Stat(crop_box.convert("L"))
            if stat.stddev[0] > best_score:
                best_score = stat.stddev[0]
                best_left = candidate_left
        return resized.crop((best_left, 0, best_left + target_w, target_h))
    else:
        new_w = target_w
        new_h = int(target_w / src_ratio)
        resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
        top = int((new_h - target_h) * 0.12)  # Top-biased so faces are never clipped
        return resized.crop((0, top, target_w, top + target_h))


def render_news_card(draft: dict, index: int) -> str | None:
    W, H = CARD_WIDTH, CARD_HEIGHT
    ribbon_tag = draft.get("ribbon_tag", "BREAKING NEWS").upper().strip()
    headline = draft.get("headline", "").strip()
    quote_author = draft.get("quote_author", "").strip()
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

    # Fonts
    brand_font = load_font(23)
    tag_font = load_font(21)
    headline_font = load_font(38)
    author_font = load_font(30)

    # Wrap headline for clean top header panel
    wrapped_lines = textwrap.wrap(headline, width=42)[:3]
    line_height = 48
    text_block_h = len(wrapped_lines) * line_height
    author_h = 44 if quote_author else 0

    header_h = 112 + text_block_h + author_h + 28
    header_h = max(290, min(390, header_h))
    photo_h = H - header_h

    # 1. Pure obsidian dark canvas (#0A0D14)
    canvas = Image.new("RGB", (W, H), (10, 13, 20))
    draw = ImageDraw.Draw(canvas)

    # 2. Top Brand Header: @_.star._.boy.___ on left + Category Pill on right
    draw.text((48, 34), "STAR BOY", font=brand_font, fill=(255, 255, 255))
    sb_bbox = draw.textbbox((48, 34), "STAR BOY", font=brand_font)
    draw.text((sb_bbox[2] + 12, 34), "|  @_.star._.boy.___", font=tag_font, fill=(148, 163, 184))

    tag_bbox = draw.textbbox((0, 0), ribbon_tag, font=tag_font)
    tag_w = (tag_bbox[2] - tag_bbox[0]) + 28
    tag_h = 34
    tag_x = W - 48 - tag_w
    tag_y = 30
    draw.rounded_rectangle([tag_x, tag_y, tag_x + tag_w, tag_y + tag_h], radius=6, fill=accent)
    draw.text((tag_x + 14, tag_y + 5), ribbon_tag, font=tag_font, fill=badge_text_color)

    # Subtle divider line under brand bar
    draw.line([(48, 82), (W - 48, 82)], fill=(30, 41, 59), width=2)

    # 3. Punchy Quote / Statement Text in Upper Header
    curr_y = 102
    for line in wrapped_lines:
        draw.text((48, curr_y), line, font=headline_font, fill=(248, 250, 252))
        curr_y += line_height

    if quote_author:
        if not quote_author.startswith("-"):
            quote_author = f"- {quote_author}"
        draw.text((48, curr_y + 8), quote_author, font=author_font, fill=accent)

    # 4. Crisp Full-Width Photo Panel in Lower 70% (zero blur, zero face cropping)
    photo_panel = fit_photo_panel(raw_photo, W, photo_h)
    photo_panel = ImageEnhance.Contrast(photo_panel).enhance(1.06)
    photo_panel = ImageEnhance.Sharpness(photo_panel).enhance(1.06)
    canvas.paste(photo_panel, (0, header_h))

    # Thin gold accent separator between header and photo
    draw.rectangle([0, header_h, W, header_h + 4], fill=accent)

    out_path = os.path.join(OUTPUT_DIR, f"starboy_card_{index}.png")
    canvas.save(out_path, "PNG", optimize=True)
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
        if resp.status_code == 429:
            retry_after = resp.json().get("parameters", {}).get("retry_after", 5)
            print(f"⚠️ Telegram rate limit hit, waiting {retry_after}s...")
            time.sleep(retry_after + 1)
        else:
            print(f"⚠️ Telegram API error ({resp.status_code}): {resp.text}")
    except Exception as e:
        print(f"⚠️ Telegram send failed: {e}")
    return False


# ==============================================================================
# MAIN RUNNER
# ==============================================================================
def main():
    seen_links = load_history()
    groq_models = get_available_groq_models() if GROQ_API_KEY else []

    sent_count = 0
    batch_records = []
    errors = []

    for cat_key, cfg in CATEGORY_CONFIG.items():
        candidates = fetch_candidates_for_category(cat_key, cfg, seen_links)
        drafts, err = generate_category_drafts(cat_key, cfg, candidates, groq_models)
        if err:
            errors.append(f"{cat_key}: {err}")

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
            time.sleep(2.0)

        time.sleep(2.5)

    with open(PENDING_FILE, "w", encoding="utf-8") as f:
        json.dump(batch_records, f, indent=2, ensure_ascii=False)

    save_history(seen_links)
    print(f"🚀 Sent {sent_count} viral drafts across all categories to Telegram!")

    if sent_count == 0:
        short_err = (" | ".join(errors)[:350]) or "No complete drafts with valid cover photos."
        notify_telegram_text(
            f"⚠️ STAR BOY run finished with 0 drafts sent.\nReason: {short_err}"
        )


if __name__ == "__main__":
    main()
