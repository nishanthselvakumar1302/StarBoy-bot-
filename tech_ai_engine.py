"""AI, consumer devices and practical digital updates."""

key = "TECH_AI"
label = "Tech & AI"
limit, hours, budget = 5, 36, 30
feeds = (
    "https://www.theverge.com/rss/index.xml",
    "https://techcrunch.com/feed/",
    "https://indianexpress.com/section/technology/feed/",
    "https://www.thehindu.com/sci-tech/technology/feeder/default.rss",
    "https://feeds.bbci.co.uk/news/technology/rss.xml",
)
pages = ()
priority = (
    "ai",
    "artificial intelligence",
    "openai",
    "anthropic",
    "chatgpt",
    "gemini",
    "claude",
    "whatsapp",
    "instagram",
    "android",
    "iphone",
    "india launch",
    "copilot",
    "deepseek",
)
topics = (
    "google",
    "apple",
    "samsung",
    "meta",
    "microsoft",
    "nvidia",
    "pixel",
    "smartphone",
    "apps",
    "app",
    "smartphones",
    "privacy",
    "data breach",
    "laptop",
    "youtube",
    "gadget",
    "robot",
    "robots",
    "smartwatch",
    "xiaomi",
    "oneplus",
    "vivo",
    "realme",
    "ios",
    "windows",
)


def accepts(item, core):
    title = item["title"]
    return core.matches(title, priority + topics) and not core.matches(
        title,
        (
            "who is",
            "i threw",
            "my experience",
            "welcomes",
            "wedding",
            "birthday",
            "family",
            "wife",
            "third child",
            "christmas",
            "salary",
            "deals",
            "discount",
            "coupon",
            "sale",
            "buy now",
            "affiliate",
            "stock price",
            "shares jump",
        ),
    )


def event(title):
    """Avoid a second card for the same product and issue in one batch."""
    import re

    text = title.casefold()
    brands = (
        "anthropic",
        "openai",
        "whatsapp",
        "google",
        "meta",
        "microsoft",
        "apple",
        "samsung",
        "instagram",
        "nvidia",
        "telegram",
        "chatgpt",
    )
    issues = {
        "privacy": (
            "privacy",
            "telemetry",
            "tracking",
            "data scandal",
            "data sharing",
            "location data",
            "chat data",
        ),
        "pricing": ("price", "pricing", "cost"),
        "outage": ("outage", "down", "disruption"),
        "breach": ("breach", "hack", "leak"),
    }
    for brand in brands:
        if re.search(r"\b" + brand + r"\b", text):
            for issue, signals in issues.items():
                if any(re.search(r"\b" + re.escape(signal) + r"\b", text) for signal in signals):
                    return brand, issue
    return None
