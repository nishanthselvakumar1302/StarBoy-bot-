import os
import re
import json
import time
import textwrap
from io import BytesIO
from datetime import datetime
from urllib.parse import quote_plus, urljoin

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

GEMINI_MODELS = [
    "gemini-4-hydrogen",
    "gemini-3.5-flash-lite",
]

PREFERRED_GROQ_MODELS = [
    "llama-3.3-70b-versatile",
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "meta-llama/llama-4-maverick-17b-128e-instruct",
    "qwen/qwen3-32b",
    "openai/gpt-oss-120b",
]

# Hyper-focused feeds for Tamil Nadu Politics, TN News, Kollywood/Cinema, Sports & India/World
RSS_FEEDS = {
    "TN_POLITICS": [
        "https://news.google.com/rss/search?q=(TVK+OR+Vijay+OR+DMK+OR+Stalin+OR+Udhayanidhi+OR+ADMK+OR+Edappadi+OR+Seeman+OR+Annamalai)+Tamil+Nadu+politics&hl=en-IN&gl=IN&ceid=IN:en",
        "https://www.thehindu.com/news/national/tamil-nadu/feeder/default.rss",
    ],
    "TAMIL_NADU": [
        "https://www.thehindu.com/news/national/tamil-nadu/feeder/default.rss",
        "https://timesofindia.indiatimes.com/rssfeeds/2950623.cms",
    ],
    "CINEMA": [
        "https://news.google.com/rss/search?q=(Kollywood+OR+Tamil+cinema+OR+Yuvan+Shankar+Raja+OR+Anirudh+OR+Rajinikanth+OR+Thalapathy+Vijay+OR+Ajith+OR+Suriya)+trailer+OR+first+look+OR+update&hl=en-IN&gl=IN&ceid=IN:en",
        "https://www.thehindu.com/entertainment/movies/feeder/default.rss",
        "https://timesofindia.indiatimes.com/rssfeeds/1081479906.cms",
    ],
    "SPORTS": [
        "https://www.thehindu.com/sport/feeder/default.rss",
        "https://www.espncricinfo.com/rss/content/story/feeds/0.xml",
    ],
    "INDIA_WORLD": [
        "https://www.thehindu.com/news/national/feeder/default.rss",
        "https://www.thehindu.com/news/international/feeder/default.rss",
        "https://feeds.bbci.co.uk/news/world/rss.xml",
    ],
    "GOOD_NEWS": [
        "https://www.thehindu.com/sci-tech/feeder/default.rss",
        "https://www.thebetterindia.com/feed/",
    ],
}

THEME_PALETTES = {
    "TN POLITICS": {"accent": (255, 214, 0), "badge_text": (15, 23, 42)},
    "TN POLITICAL BUZZ": {"accent": (255, 179, 0), "badge_text": (15, 23, 42)},
    "TAMIL NADU": {"accent": (255, 214, 0), "badge_text": (15, 23, 42)},
    "CINEMA UPDATE": {"accent": (255, 214, 0), "badge_text": (15, 23, 42)},
    "CINEMA BUZZ": {"accent": (255, 179, 0), "badge_text": (15, 23, 42)},
    "BREAKING NEWS": {"accent": (239, 68, 68), "badge_text": (255, 255, 255)},
    "WORLD BUZZ": {"accent": (245, 158, 11), "badge_text": (15, 23, 42)},
    "SPORTS UPDATE": {"accent": (34, 197, 94), "badge_text": (15, 23, 42)},
    "SPORTS BUZZ": {"accent": (250, 204, 21), "badge_text": (15, 23, 42)},
    "GOOD NEWS": {"accent": (56, 189, 248), "badge_text": (15, 23, 42)},
    "TRENDING BUZZ": {"accent": (255, 214, 0), "badge_text": (15, 23, 42)},
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

BAD_IMAGE_KEYWORDS = [
    "logo", "default", "placeholder", "icon", "avatar", "sprite",
    "brand", "favicon", "1x1", "pixel", "banner-ad", "google_news",
    "gstatic", "lh3.googleusercontent.com/J6_coFbogxhRI9iM864NL_liGXvsQp2AupsKei7z0cNNfDvGUmWUy20nuUhkREQyrpY4bEeIBuc",
]


# ==============================================================================
# HISTORY HELPERS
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


# ==============================================================================
# RSS FETCHING
# ==============================================================================
def fetch_category_candidates(seen_links: set) -> dict:
    collected = {}
    for category, urls in RSS_FEEDS.items():
        print(f"🔎 Scanning {category}...")
        items = []
        for url in urls:
            try:
                feed = feedparser.parse(url)
                for entry in feed.entries[:10]:
                    link = getattr(entry, "link", "").strip()
                    title = getattr(entry, "title", "").strip()
                    summary = re.sub(r"<[^>]+>", "", getattr(entry, "summary", "")).strip()
                    if link and title and link not in seen_links:
                        items.append({
                            "title": title,
                            "summary": summary[:320],
                            "link": link,
                        })
                    if len(items) >= 5:
                        break
            except Exception as e:
                print(f"⚠️ RSS error ({url}): {e}")
            if len(items) >= 5:
                break
        if items:
            collected[category] = items
    return collected


# ==============================================================================
# AI EDITORIAL GENERATION (GEMINI + AUTO-DISCOVERED GROQ MODELS)
# ==============================================================================
def build_editorial_prompt(candidates_by_cat: dict) -> str:
    return f"""
You are the Head Editor for @_.star._.boy.___, a fast-moving Tamil Nadu & global youth news/culture Instagram channel.
Pick the SINGLE strongest, freshest story from each category below and return ONLY valid JSON in the exact object format shown below.

EDITORIAL PRIORITIES:
- For TN_POLITICS: Prioritize major Tamil Nadu political clashes, TVK (Vijay) vs DMK (MK Stalin / Udhayanidhi), ADMK, NTK, BJP speeches, rallies, or trending political debates.
- For TAMIL_NADU: Prioritize impactful Chennai / Tamil Nadu state news, weather, civic updates, or trending TN happenings.
- For CINEMA: Prioritize Kollywood & South Cinema updates—first looks, teasers, trailers, box office milestones, and trending social media moments (e.g., Yuvan Shankar Raja, Anirudh, Vijay, Ajith, Rajinikanth, Suriya).
- For SPORTS: Prioritize Team India cricket, IPL/CSK updates, and major global sports news.
- For INDIA_WORLD: Prioritize major Indian national headlines and global breaking news.
- For GOOD_NEWS: Prioritize inspiring science, space, or uplifting stories.

STRICT RULES:
1. Never use the word "VIRAL" in any ribbon_tag.
2. Verified vs. Unverified Rule:
   - Confirmed factual news -> use clean tags: "TN POLITICS", "TAMIL NADU", "CINEMA UPDATE", "SPORTS UPDATE", "BREAKING NEWS", or "GOOD NEWS".
   - Rumors, insider chatter, unconfirmed reports, or social media speculation -> use BUZZ tags: "TN POLITICAL BUZZ", "CINEMA BUZZ", "SPORTS BUZZ", "WORLD BUZZ", or "TRENDING BUZZ" and attribute cautiously ("Reports suggest...", "Buzz indicates...").
3. "headline": Punchy uppercase 6-11 words, crisp magazine style.
4. "subject_name": Exact Wikipedia/Wikimedia-searchable name of the main person, team, or place in the story (e.g., "Vijay (actor)", "M. K. Stalin", "Yuvan Shankar Raja", "Shubman Gill", "Vandalur").
5. "caption": 3-4 engaging sentences + a punchy CTA question at the end + 5 relevant hashtags including #StarBoyNews.
6. Keep exact "source_link" and "category" from the chosen candidate.

INPUT CANDIDATES:
{json.dumps(candidates_by_cat, ensure_ascii=False, indent=2)}

OUTPUT JSON FORMAT:
{{
  "drafts": [
    {{
      "category": "TN_POLITICS",
      "ribbon_tag": "TN POLITICS",
      "headline": "UPPERCASE HEADLINE HERE",
      "subject_name": "Exact person or place name",
      "caption": "Engaging Instagram caption with CTA and #hashtags",
      "source_link": "https://..."
    }}
  ]
}}
"""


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
                if not any(skip in m["id"].lower() for skip in ["whisper", "guard", "tts", "embed", "vision"])
            ]
            ordered = [m for m in PREFERRED_GROQ_MODELS if m in all_ids]
            remaining = [m for m in all_ids if m not in ordered]
            combined = ordered + remaining
            if combined:
                return combined[:5]
    except Exception as e:
        print(f"⚠️ Could not fetch Groq model list: {e}")
    return PREFERRED_GROQ_MODELS


def generate_batch_drafts(candidates_by_cat: dict) -> tuple[list, str]:
    if not candidates_by_cat:
        return [], "No fresh RSS articles found outside history.json."

    prompt = build_editorial_prompt(candidates_by_cat)
    last_error = "No valid API key configured (add GROQ_API_KEY or GEMINI_API_KEY)."

    if GEMINI_API_KEY:
        try:
            client = (
                genai.Client(vertexai=True, api_key=GEMINI_API_KEY)
                if GEMINI_API_KEY.startswith("AQ.")
                else genai.Client(api_key=GEMINI_API_KEY)
            )
            for model_name in GEMINI_MODELS:
                try:
                    print(f"🤖 Drafting all categories with {model_name}...")
                    response = client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            temperature=0.4,
                            response_mime_type="application/json",
                        ),
                    )
                    drafts = parse_drafts_json(response.text or "")
                    if drafts:
                        return drafts, ""
                except Exception as e:
                    last_error = str(e)
                    print(f"⚠️ {model_name} unavailable ({e}), trying next model...")
        except Exception as e:
            last_error = str(e)

    if GROQ_API_KEY:
        groq_models = get_available_groq_models()
        for groq_model in groq_models:
            try:
                print(f"⚡ Drafting all categories with Groq ({groq_model})...")
                resp = requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {GROQ_API_KEY}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": groq_model,
                        "temperature": 0.4,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {
                                "role": "system",
                                "content": "You are a JSON API. Return ONLY a valid JSON object containing a 'drafts' array.",
                            },
                            {"role": "user", "content": prompt},
                        ],
                    },
                    timeout=35,
                )
                if resp.status_code == 200:
                    content = resp.json()["choices"][0]["message"]["content"]
                    drafts = parse_drafts_json(content)
                    if drafts:
                        return drafts, ""
                    last_error = f"Groq ({groq_model}) returned empty drafts list."
                else:
                    last_error = f"Groq ({groq_model}) {resp.status_code}: {resp.text[:250]}"
                    print(f"⚠️ {last_error}")
            except Exception as e:
                last_error = f"Groq ({groq_model}) exception: {e}"
                print(f"⚠️ {last_error}")

    return [], last_error


# ==============================================================================
# ACCURATE PHOTO FETCHER (ARTICLE OG:IMAGE FIRST -> WIKIMEDIA COMMONS -> FALLBACK)
# ==============================================================================
def is_valid_image_url(url: str) -> bool:
    if not url or not url.startswith("http"):
        return False
    lower = url.lower()
    return not any(bad in lower for bad in BAD_IMAGE_KEYWORDS)


def download_valid_image(img_url: str, min_w: int = 420, min_h: int = 280) -> Image.Image | None:
    if not is_valid_image_url(img_url):
        return None
    try:
        resp = requests.get(img_url, headers=HEADERS, timeout=12)
        if resp.status_code == 200 and "image" in resp.headers.get("Content-Type", "").lower():
            img = Image.open(BytesIO(resp.content)).convert("RGB")
            if img.width >= min_w and img.height >= min_h:
                return img
    except Exception:
        pass
    return None


def fetch_article_lead_image(article_url: str) -> Image.Image | None:
    try:
        resp = requests.get(article_url, headers=HEADERS, timeout=12, allow_redirects=True)
        if resp.status_code != 200:
            return None
        final_url = resp.url
        html = resp.text

        # Check og:image, twitter:image, and JSON-LD image URLs from the actual news article
        patterns = [
            r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
            r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)["\']',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']twitter:image["\']',
            r'"image"\s*:\s*\[\s*"(https?://[^"]+)"',
            r'"image"\s*:\s*\{\s*"@type"\s*:\s*"ImageObject"\s*,\s*"url"\s*:\s*"(https?://[^"]+)"',
        ]
        for pat in patterns:
            for match in re.findall(pat, html, re.IGNORECASE):
                candidate_url = urljoin(final_url, match.strip())
                img = download_valid_image(candidate_url)
                if img is not None:
                    print(f"🖼️ Matched exact article photo: {candidate_url[:70]}...")
                    return img
    except Exception as e:
        print(f"⚠️ Article image fetch skipped: {e}")
    return None


def fetch_wikimedia_subject_image(subject_name: str) -> Image.Image | None:
    if not subject_name:
        return None
    try:
        api_url = "https://en.wikipedia.org/w/api.php"
        params = {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": subject_name,
            "gsrlimit": 3,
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
                    img = download_valid_image(src, min_w=350, min_h=300)
                    if img is not None:
                        print(f"🖼️ Matched Wikimedia subject photo for '{subject_name}'")
                        return img
    except Exception as e:
        print(f"⚠️ Wikimedia search skipped: {e}")
    return None


def get_cover_photo(article_url: str, subject_name: str) -> Image.Image:
    # 1. Exact press photo from the news article itself
    img = fetch_article_lead_image(article_url)
    # 2. Verified real photo of the named politician/actor/cricketer/place via Wikipedia API
    if img is None:
        img = fetch_wikimedia_subject_image(subject_name)
    # 3. Clean obsidian editorial canvas (never random unrelated stock photos)
    if img is None:
        img = Image.new("RGB", (1080, 1350), (14, 18, 28))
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
        top = int((new_h - target_h) * 0.15)
        return resized.crop((0, top, target_w, top + target_h))


def render_news_card(draft: dict, index: int) -> str:
    W, H = 1080, 1350
    ribbon_tag = draft.get("ribbon_tag", "BREAKING NEWS").upper().strip()
    headline = draft.get("headline", "LATEST UPDATE").upper().strip()
    palette = THEME_PALETTES.get(ribbon_tag, {"accent": (255, 214, 0), "badge_text": (15, 23, 42)})
    accent = palette["accent"]
    badge_text_color = palette["badge_text"]

    # 1. Background cover photo
    raw_photo = get_cover_photo(draft.get("source_link", ""), draft.get("subject_name", ""))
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

    for idx, draft in enumerate(drafts, start=1):
        card_path = render_news_card(draft, idx)
        if send_to_telegram(card_path, draft, idx):
            sent_count += 1
            src = draft.get("source_link", "")
            if src:
                seen_links.add(src)
            batch_records.append({"index": idx, **draft})
        time.sleep(1.5)

    with open(PENDING_FILE, "w", encoding="utf-8") as f:
        json.dump(batch_records, f, indent=2, ensure_ascii=False)

    save_history(seen_links)
    print(f"🚀 Sent {sent_count} category drafts to Telegram!")

    if sent_count == 0:
        short_err = (error_reason or "Unknown reason")[:300]
        notify_telegram_text(
            f"⚠️ STAR BOY run finished with 0 drafts sent.\nReason: {short_err}"
        )


if __name__ == "__main__":
    main()
