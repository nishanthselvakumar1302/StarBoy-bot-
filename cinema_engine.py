"""Kollywood desk. Other releases must pass the separate trend check."""

key = "KOLLYWOOD_VIRAL"
label = "Cinema"
limit, hours, budget = 10, 48, 64
feeds = ()
pages = (
    "https://www.pinkvilla.com/entertainment/south",
    "https://www.ottplay.com/news",
    "https://www.onlykollywood.com/",
    "https://www.cinemaexpress.com/tamil/features",
)
priority = (
    "first look",
    "trailer",
    "teaser",
    "box office",
    "release date",
    "ott",
    "first single",
    "titled",
    "shooting",
    "cast",
    "glimpse",
    "announces",
    "joins",
    "poster",
)


def accepts(item, core):
    return core.focus(item) == key


def prepare(items, trends, core):
    core.mark_breakouts(items, trends)


def order(items):
    exceptions = [x for x in items if x.get("breakout")]
    exceptions.sort(
        key=lambda x: (
            x["breakout"]["india_trends"],
            len(x["breakout"]["publishers"]),
            x["audience_score"],
        ),
        reverse=True,
    )
    return exceptions + [x for x in items if not x.get("breakout")]


# Only production and release speculation belongs in the cinema review queue.
UNCERTAIN = (
    "rumour",
    "rumor",
    "rumours",
    "rumors",
    "rumoured",
    "rumored",
    "reportedly",
    "unconfirmed",
    "speculation",
    "speculated",
    "in talks",
    "likely to",
    "may join",
    "could join",
    "on the cards",
    "not yet confirmed",
    "yet to be confirmed",
    "no official confirmation",
    "not officially confirmed",
    "might join",
    "buzz",
)
PROJECT = (
    "film",
    "movie",
    "cast",
    "casting",
    "joins",
    "join",
    "star in",
    "starrer",
    "sequel",
    "team up",
    "teams up",
    "collaboration",
    "director",
    "next",
    "project",
    "release",
    "trailer",
    "teaser",
    "shoot",
    "shooting",
    "ott",
    "streaming",
    "first look",
    "single",
    "soundtrack",
    "cameo",
    "role",
    "poster",
    "part 2",
    "debut",
    "glimpse",
    "production",
)
PRIVATE = (
    "dating",
    "wedding",
    "affair",
    "divorce",
    "relationship",
    "breakup",
    "break-up",
    "pregnant",
    "pregnancy",
    "marriage",
    "romance rumours",
    "engagement",
    "illness",
    "scandal",
    "harassment",
    "accused",
    "allegations",
    "arrest",
    "fraud",
    "death",
    "hospitalised",
)
DENIAL = (
    "denies",
    "dismisses",
    "debunks",
    "denied",
    "refutes",
    "false rumour",
    "false rumor",
    "quashes",
    "rubbishes",
    "rules out",
    "clarifies",
    "no truth",
)


def classify(item, core):
    """Classify a publisher's wording, independently of an AI editorial skip."""
    title = item["title"]
    lead = core.normalize_text(item.get("body") or "")[:260]
    if core.matches(title, PRIVATE):
        return "exclude"
    if core.matches(title, DENIAL):
        return "denial"
    signal = core.matches(title, UNCERTAIN) or (
        core.matches(title, PROJECT)
        and (
            "?" in title
            or core.matches(lead, UNCERTAIN + ("might be", "may be released", "could be released"))
        )
    )
    if not signal:
        return "news"
    if not core.matches(title, PROJECT) or core.matches(lead, PRIVATE + DENIAL):
        return "exclude"
    return "buzz"
