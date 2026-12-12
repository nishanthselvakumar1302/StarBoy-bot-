import os
import re
import json
import time
import textwrap
from io import BytesIO
from datetime import datetime
from urllib.parse import quote_plus
import requests
import feedparser
from google import genai
from PIL import Image, ImageDraw, ImageFont, ImageEnhance

# 1. CONFIGURATION (Use environment variables or paste your keys)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "PASTE_YOUR_GEMINI_API_KEY")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "PASTE_YOUR_TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "PASTE_YOUR_TELEGRAM_CHAT_ID")

HISTORY_FILE = "history.json"
QUEUE_FILE = "pending_batch.json"

# 2. MULTI-CATEGORY RSS SOURCES
CATEGORY_FEEDS = {
    "TAMIL_NADU": {
        "theme": "POLITICS",
        "confirmed_tag": "TAMIL NADU",
        "buzz_tag": "TN POLITICAL BUZZ",
        "urls": [
            "https://www.thehindu.com/news/national/tamil-nadu/feeder/default.rss",
            "https://news.google.com/rss/search?q=Tamil+Nadu+OR+Chennai+News+OR+TN+Viral+Video&hl=en-IN&gl=IN&ceid=IN:en",
        ],
    },
    "CINEMA": {
        "theme": "CINEMA",
        "confirmed_tag": "CINEMA UPDATE",
        "buzz_tag": "CINEMA BUZZ",
        "urls": [
            "https://news.google.com/rss/search?q=Tamil+Cinema+OR+Kollywood+OR+Box+Office+OR+OTT+Release&hl=en-IN&gl=IN&ceid=IN:en",
            "https://news.google.com/rss/search?q=Hollywood+OR+Bollywood+OR+Anime+Movie+Trailer&hl=en-IN&gl=IN&ceid=IN:en",
        ],
    },
    "WORLD_BREAKING": {
        "theme": "BREAKING",
        "confirmed_tag": "BREAKING NEWS",
        "buzz_tag": "WORLD BUZZ",
        "urls": [
            "https://feeds.bbci.co.uk/news/world/rss.xml",
            "https://www.thehindu.com/news/national/feeder/default.rss",
        ],
    },
    "SPORTS": {
        "theme": "VIRAL",
        "confirmed_tag": "SPORTS UPDATE",
        "buzz_tag": "SPORTS BUZZ",
        "urls": [
            "https://news.google.com/rss/search?q=Indian+Cricket+OR+IPL+OR+CSK+OR+FIFA&hl=en-IN&gl=IN&ceid=IN:en",
        ],
    },
    "GOOD_NEWS": {
        "theme": "WHOLESOME",
        "confirmed_tag": "GOOD NEWS",
        "buzz_tag": "TRENDING BUZZ",
        "urls": [
            "https://www.goodnewsnetwork.org/feed/",
            "https://news.google.com/rss/search?q=Heartwarming+Story+India+OR+Inspiring+Video+India&hl=en-IN&gl=IN&ceid=IN:en",
        ],
    },
}

# 3. DYNAMIC COLOR PALETTES FOR EACH CATEGORY RIBBON
THEME_STYLES = {
    "BREAKING": {"accent": (217, 56, 58), "date": (155, 62, 62), "corner": (28, 34, 56)},
    "CINEMA": {"accent": (139, 92, 246), "date": (124, 91, 166), "corner": (38, 22, 68)},
    "POLITICS": {"accent": (249, 115, 22), "date": (166, 90, 42), "corner": (56, 28, 14)},
    "VIRAL": {"accent": (6, 182, 212), "date": (58, 122, 140), "corner": (14, 46, 58)},
    "WHOLESOME": {"accent": (16, 185, 129), "date": (58, 125, 101), "corner": (14, 52, 38)},
}

BLOCKED_IMAGE_DOMAINS = (
    "googleusercontent.com",
    "gstatic.com",
    "google.com",
    "favicon",
    "logo",
    "default-image",
    "placeholder",
    "avatar",
)

def load_json(path, default):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return default

def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

def is_valid_news_image(img_url):
    if not img_url or not img_url.startswith("http"):
        return False
    lower_url = img_url.lower()
    return not any(bad in lower_url for bad in BLOCKED_IMAGE_DOMAINS)

def extract_direct_rss_image(entry):
    """Only extracts verified direct RSS media tags (never guesses random links on Google News wrappers)."""
    if "media_thumbnail" in entry and entry.media_thumbnail:
        url = entry.media_thumbnail[0].get("url")
        if is_valid_news_image(url):
            return url
    if "media_content" in entry and entry.media_content:
        url = entry.media_content[0].get("url")
        if is_valid_news_image(url):
            return url
    if "enclosures" in entry and entry.enclosures:
        url = entry.enclosures[0].get("href")
        if is_valid_news_image(url):
            return url

    # Only scrape og:image if the link is a direct publisher URL (not news.google.com)
    if "news.google.com" not in entry.link:
        try:
            headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
            resp = requests.get(entry.link, headers=headers, allow_redirects=True, timeout=7)
            match = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', resp.text, re.I)
            if not match:
                match = re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']', resp.text, re.I)
            if match and is_valid_news_image(match.group(1)):
                return match.group(1)
        except Exception:
            pass

    return None

def search_subject_photo(subject_query):
    """Fetches a sharp, recognizable portrait/action photo of the exact person or subject in the news."""
    try:
        search_url = (
            f"https://www.bing.com/images/async?q={quote_plus(subject_query)}"
            f"&first=1&count=8&qft=+filterui:imagesize-large"
        )
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        }
        resp = requests.get(search_url, headers=headers, timeout=8)
        urls = re.findall(r'murl&quot;:&quot;(https?://[^&]+?)&quot;', resp.text)
        valid_urls = [u for u in urls if is_valid_news_image(u)]
        return valid_urls[:4]
    except Exception:
        return []

def fetch_category_candidates(urls, history):
    items = []
    for url in urls:
        feed = feedparser.parse(url)
        for entry in feed.entries[:4]:
            if entry.link not in history:
                items.append({
                    "title": entry.title,
                    "summary": entry.get("summary", "")[:280],
                    "link": entry.link,
                    "image_url": extract_direct_rss_image(entry),
                })
    return items[:6]

def draft_all_categories_batch(client, categorized_items):
    """Drafts all 5 categories in ONE single Gemini call + generates exact visual subject search queries."""
    prompt = f"""
    You are STAR BOY, growth-focused Instagram Editor for @_.star._.boy.___.
    For EACH category provided in INPUT_DATA below, pick the SINGLE highest-engagement, most shareable story.

    CRITICAL RULES:
    1. NEVER use the word "VIRAL" in the headline. Frame trending video stories by their real news subject.
    2. CONFIRMED vs. BUZZ:
       - Set "is_confirmed": true for officially verified news, official CCTV/press releases, or confirmed announcements.
       - Set "is_confirmed": false for political chatter, rumors, unverified clips, or early speculation, and use cautious attribution ("Reports suggest...", "Sparked debate...").
    3. SUBJECT COVER IMAGE QUERY ("image_search_query"):
       - Write a precise 3-5 word Google/Bing image search query for the EXACT main person, actor, cricketer, or subject in the headline so the cover photo clearly shows who the news is about!
       - Examples:
         * News about Vijay -> "Thalapathy Vijay TVK Tamil Nadu"
         * News about Rajinikanth -> "Superstar Rajinikanth latest"
         * News about Vandalur tiger -> "Royal Bengal tiger forest India"
         * News about Sarfaraz Khan -> "Sarfaraz Khan Indian cricketer"
    4. Write a punchy Title-Case headline (max 9 words).
    5. Write a high-retention Instagram caption with:
       - 1 scroll-stopping hook line
       - 2-3 crisp bullet points with verified facts only (never invent details)
       - Match the CTA strictly to the category tone:
         * For TAMIL_NADU & WORLD_BREAKING: NEVER say "Tag a friend". Ask for a respectful opinion ("What is your take on this? Comment below.") or public awareness ("Share this update so others stay informed.").
         * For CINEMA & SPORTS: Use hype, prediction, or FDFS/watch-party prompts ("Rate the hype 1-10 below!" or "Send this to your FDFS gang!").
         * For GOOD_NEWS: Use friendly "Tag a friend who needs to see this..." or "Send this to someone who needs a smile!" prompts.
       - End with "Follow @_.star._.boy.___ for daily updates"

    Return ONLY a valid JSON object mapping each category_key to its draft object:
    {{
      "TAMIL_NADU": {{
        "is_confirmed": true,
        "headline": "Short Punchy Title-Case Headline",
        "image_search_query": "Exact Main Person Or Subject Name",
        "caption": "Full Instagram caption",
        "hashtags": "#StarBoyUpdates #TamilNaduNews ...",
        "source_link": "exact link from input",
        "image_url": "exact image_url from input or null"
      }}
    }}

    INPUT_DATA:
    {json.dumps(categorized_items, indent=2)}
    """

    for model_name in ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash"]:
        try:
            print(f"🤖 Drafting all categories with {model_name}...")
            res = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config={"response_mime_type": "application/json"},
            )
            return json.loads(res.text)
        except Exception as e:
            print(f"⚠️ {model_name} unavailable ({e}), switching to backup model...")
            time.sleep(2)

    return {}

def load_font(size, bold=False):
    candidates = [
        "Montserrat-ExtraBold.ttf" if bold else "Inter-Regular.ttf",
        r"C:\Windows\Fonts\segoeuib.ttf" if bold else r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arialbd.ttf" if bold else r"C:\Windows\Fonts\arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()

def build_full_bleed_photo(image_url, width, height, subject_query=""):
    urls_to_try = []
    # Prioritize direct RSS photo first, then subject-matched search results
    if is_valid_news_image(image_url):
        urls_to_try.append(image_url)
    if subject_query:
        urls_to_try.extend(search_subject_photo(subject_query))

    for url in urls_to_try:
        try:
            resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=8)
            photo = Image.open(BytesIO(resp.content)).convert("RGB")
            if photo.width < 400 or photo.height < 300:
                continue
            target_ratio = width / height
            img_ratio = photo.width / photo.height
            if img_ratio > target_ratio:
                new_w = int(photo.height * target_ratio)
                left = (photo.width - new_w) // 2
                photo = photo.crop((left, 0, left + new_w, photo.height))
            else:
                new_h = int(photo.width / target_ratio)
                # Keep top-biased crop so faces/heads are never cut off!
                top = max(0, int((photo.height - new_h) * 0.20))
                photo = photo.crop((0, top, photo.width, top + new_h))
            photo = photo.resize((width, height), Image.Resampling.LANCZOS)
            return ImageEnhance.Contrast(photo).enhance(1.08)
        except Exception:
            continue

    fallback = Image.new("RGB", (width, height), (28, 32, 42))
    fdraw = ImageDraw.Draw(fallback)
    for y in range(height):
        ratio = y / height
        fdraw.line(
            [(0, y), (width, y)],
            fill=(
                int(55 * (1 - ratio) + 12 * ratio),
                int(48 * (1 - ratio) + 14 * ratio),
                int(42 * (1 - ratio) + 18 * ratio),
            ),
        )
    return fallback

def apply_bottom_black_gradient(img):
    W, H = img.size
    gradient = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(gradient)
    fade_start, fade_end = int(H * 0.36), int(H * 0.80)
    for y in range(fade_start, H):
        alpha = 255 if y >= fade_end else int(255 * (((y - fade_start) / (fade_end - fade_start)) ** 1.45))
        gdraw.line([(0, y), (W, y)], fill=(5, 6, 8, alpha))
    return Image.alpha_composite(img.convert("RGBA"), gradient).convert("RGB")

def draw_slanted_badge(draw, x, y, text, font, accent_color, corner_color):
    slant, pad_x, pad_y = 18, 26, 14
    bbox = draw.textbbox((0, 0), text, font=font)
    box_w = (bbox[2] - bbox[0]) + pad_x * 2
    box_h = (bbox[3] - bbox[1]) + pad_y * 2

    draw.polygon(
        [(x + 14, y - 10), (x + box_w - 35, y - 10), (x + box_w - 35 - slant, y + 8), (x + 14 - slant, y + 8)],
        fill=corner_color,
    )
    draw.polygon(
        [(x + slant, y), (x + slant + box_w, y), (x + box_w, y + box_h), (x, y + box_h)],
        fill=accent_color,
    )

    stripe_x = x + slant + box_w + 10
    for i in range(2):
        sx = stripe_x + i * 18
        draw.polygon(
            [(sx, y), (sx + 8, y), (sx + 8 - slant, y + box_h), (sx - slant, y + box_h)],
            fill=accent_color,
        )

    draw.text((x + slant + pad_x, y + pad_y - 3), text, fill=(255, 255, 255), font=font)

def render_card(draft, output_path):
    W, H = 1080, 1350
    palette = THEME_STYLES.get(draft["theme"], THEME_STYLES["BREAKING"])
    accent, date_col, corner = palette["accent"], palette["date"], palette["corner"]

    subject_query = draft.get("image_search_query") or draft["headline"]
    img = apply_bottom_black_gradient(
        build_full_bleed_photo(draft.get("image_url"), W, H, subject_query=subject_query)
    )
    draw = ImageDraw.Draw(img)

    head_font = load_font(68, bold=True)
    lines = textwrap.wrap(draft["headline"], width=22)[:3]
    line_height = 82
    left_margin = 92
    handle_y = H - 135
    head_bottom_y = handle_y - 52
    head_top_y = head_bottom_y - (len(lines) * line_height)

    draw_slanted_badge(draw, left_margin, head_top_y - 76, draft["tag"], load_font(27, bold=True), accent, corner)
    draw.rectangle([left_margin, head_top_y + 6, left_margin + 11, head_bottom_y - 6], fill=accent)

    text_x = left_margin + 32
    y_cursor = head_top_y
    last_end_x, last_y = text_x, y_cursor
    for line in lines:
        draw.text((text_x, y_cursor), line, fill=(255, 255, 255), font=head_font)
        bbox = draw.textbbox((text_x, y_cursor), line, font=head_font)
        last_end_x, last_y = bbox[2], y_cursor
        y_cursor += line_height

    date_font = load_font(30, bold=False)
    date_str = datetime.now().strftime("%d/%m/%Y")
    if last_end_x + 210 < W - 70:
        draw.text((last_end_x + 22, last_y + 34), date_str, fill=date_col, font=date_font)
    else:
        draw.text((text_x, y_cursor + 4), date_str, fill=date_col, font=date_font)

    draw.text((left_margin, handle_y), "@_.star._.boy.___", fill=(255, 255, 255), font=load_font(34, bold=True))
    img.save(output_path)
    print(f"✅ Saved {output_path} [{draft['tag']}] -> Photo query: '{subject_query}'")

def send_card_to_telegram(idx, draft, img_path):
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto"
    status_label = "VERIFIED" if draft.get("is_confirmed", True) else "BUZZ / UNCONFIRMED"
    source_url = draft.get("source_link") or draft.get("link") or ""
    caption = (
        f"📌 DRAFT #{idx} [{draft['tag']} • {status_label}]\n\n"
        f"{draft.get('caption', '')}\n\n"
        f"{draft.get('hashtags', '')}\n\n"
        f"🔗 {source_url}"
    )
    keyboard = {
        "inline_keyboard": [[
            {"text": f"✅ Approve #{idx}", "callback_data": f"approve_{idx}"},
            {"text": f"❌ Reject #{idx}", "callback_data": f"reject_{idx}"}
        ]]
    }
    with open(img_path, "rb") as photo:
        res = requests.post(
            url,
            data={"chat_id": TELEGRAM_CHAT_ID, "caption": caption[:1024], "reply_markup": json.dumps(keyboard)},
            files={"photo": photo},
            timeout=30,
        )
    if not res.ok:
        print(f"Telegram Error on #{idx}:", res.text)

if __name__ == "__main__":
    history = load_json(HISTORY_FILE, [])
    client = genai.Client(api_key=GEMINI_API_KEY)
    categorized_items = {}

    for cat_key, meta in CATEGORY_FEEDS.items():
        print(f"🔍 Scanning {cat_key}...")
        items = fetch_category_candidates(meta["urls"], history)
        if items:
            categorized_items[cat_key] = items

    drafts_map = draft_all_categories_batch(client, categorized_items)
    batch = []

    for idx, (cat_key, meta) in enumerate(CATEGORY_FEEDS.items(), start=1):
        draft = drafts_map.get(cat_key)
        if not draft or "headline" not in draft:
            continue
        fallback_item = categorized_items.get(cat_key, [{}])[0]
        source_url = draft.get("source_link") or draft.get("link") or fallback_item.get("link", "")
        draft["source_link"] = source_url
        if not draft.get("image_url"):
            draft["image_url"] = fallback_item.get("image_url")

        is_confirmed = bool(draft.get("is_confirmed", True))
        draft["theme"] = meta["theme"]
        draft["tag"] = meta["confirmed_tag"] if is_confirmed else meta["buzz_tag"]
        draft["category_key"] = cat_key

        img_path = f"starboy_card_{idx}.png"
        render_card(draft, img_path)
        draft["image_path"] = img_path
        batch.append(draft)
        send_card_to_telegram(idx, draft, img_path)
        if source_url:
            history.append(source_url)
        time.sleep(1.5)

    save_json(QUEUE_FILE, batch)
    save_json(HISTORY_FILE, history[-300:])
    print(f"🚀 Sent {len(batch)} category drafts to Telegram!")
