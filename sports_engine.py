"""Indian sport first, followed by major international competitions."""

key = "SPORTS"
label = "Sports"
limit, hours, budget = 5, 30, 34
feeds = (
    "https://www.espncricinfo.com/rss/content/story/feeds/0.xml",
    "https://www.thehindu.com/sport/feeder/default.rss",
    "https://indianexpress.com/section/sports/feed/",
    "https://feeds.bbci.co.uk/sport/rss.xml",
)
pages = ()
priority = (
    "csk",
    "dhoni",
    "chennai super kings",
    "tamil nadu",
    "india",
    "indian",
    "ipl",
    "bcci",
    "rohit sharma",
    "kohli",
    "bumrah",
    "tnpl",
    "gukesh",
    "praggnanandhaa",
)
events = (
    "cricket",
    "odi",
    "t20",
    "world cup",
    "champions league",
    "grand slam",
    "premier league",
    "olympics",
    "world record",
    "fifa",
    "ashes",
    "ballon d'or",
    "formula 1",
    "australian open",
    "wimbledon",
    "us open",
    "final",
    "semifinal",
    "title",
    "championship",
    "gold medal",
)


def accepts(item, core):
    title = item["title"]
    if core.matches(
        title,
        (
            "betting",
            "odds",
            "transfer gossip",
            "how to watch",
            "fantasy",
            "live streaming",
            "live blog",
            "possible xi",
            "predicted xi",
            "highlights video",
        ),
    ):
        return False
    if core.matches(
        title, ("head-to-head", "should have", "why not", "livestreaming", "watch live", "opinion")
    ):
        return False
    return has_sport(title, core) or (
        core.matches(item.get("url", ""), ("sports", "sport", "cricket"))
        and core.matches(title, priority + events + ("squad", "wins", "beats", "defeats", "qualifies"))
    )


def has_sport(title, core):
    return core.matches(
        title,
        core.SPORT
        + tuple(
            x for x in events if x not in ("final", "semifinal", "title", "championship", "world record")
        )
        + (
            "odi",
            "odis",
            "t20i",
            "test match",
            "test series",
            "bcci",
            "csk",
            "icc",
            "hockey",
            "kabaddi",
            "wicket",
            "wickets",
            "batter",
            "batting",
            "bowler",
            "century",
            "runs",
            "innings",
            "cricketer",
            "goalkeeper",
            "goal",
            "goals",
            "chennai super kings",
            "vijay hazare",
            "ranji trophy",
            "border-gavaskar",
            "medallist",
            "grandmaster",
            "athletics",
            "formula one",
            "gold medal",
            "gukesh",
            "praggnanandhaa",
            "kohli",
            "dhoni",
            "bumrah",
            "rohit sharma",
        ),
    )
