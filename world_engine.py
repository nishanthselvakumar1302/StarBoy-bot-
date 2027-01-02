"""Significant global developments, space and science from international desks."""

key = "WORLD"
label = "World"
limit, hours, budget = 5, 30, 38
feeds = (
    "https://feeds.bbci.co.uk/news/world/rss.xml",
    "https://www.aljazeera.com/xml/rss/all.xml",
    "https://www.theguardian.com/world/rss",
    "https://www.nasa.gov/feed/",
    "https://www.thehindu.com/news/international/feeder/default.rss",
)
pages = ()
priority = (
    "india",
    "indian",
    "nasa",
    "space",
    "moon",
    "mars",
    "discovery",
    "scientists",
    "mission",
    "breakthrough",
    "climate",
    "ceasefire",
    "united nations",
    "global",
    "earthquake",
    "visa",
)
events = (
    "peace",
    "summit",
    "trade",
    "sanctions",
    "election",
    "treaty",
    "agreement",
    "talks",
    "un",
    "president",
    "prime minister",
    "war",
    "border",
    "parliament",
    "international",
    "tsunami",
    "satellite",
    "launch",
    "record",
    "astronaut",
    "planet",
    "research",
    "discovers",
    "storm",
    "volcano",
    "floods",
    "wildfire",
    "diplomacy",
    "tariffs",
    "refugees",
    "aid",
    "truce",
)


def accepts(item, core):
    if core.sports.has_sport(item["title"], core) or core.matches(
        item["url"], ("sports", "cricket", "sport")
    ):
        return False
    t = item["title"]
    if core.matches(t, core.SPORT + core.CINEMA + ("opinion", "in pictures", "live", "quiz", "podcast")):
        return False
    return (
        core.matches(t, priority + events + ("advisory", "policy", "cabinet", "supreme court"))
        and not core.matches(t, core.LOCAL + core.POLITICS)
        and not core.matches(
            t,
            (
                "vs",
                "derby",
                "kick-off",
                "kickoff",
                "fixtures",
                "trophy",
                "wicket",
                "gold prices",
                "school assembly",
                "bank holidays",
                "horoscope",
                "lottery",
            ),
        )
    )
