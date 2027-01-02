"""Kollywood desk. Other releases must pass the separate trend check."""
key = "KOLLYWOOD_VIRAL"
label = "Cinema"
limit, hours, budget = 10, 48, 64
feeds = ()
pages = ("https://www.onlykollywood.com/", "https://www.cinemaexpress.com/tamil/features")
priority = ("first look", "trailer", "teaser", "box office", "release date", "ott", "first single",
            "titled", "shooting", "cast", "glimpse", "announces", "joins", "poster")


def accepts(item, core):
    return core.focus(item) == key


def prepare(items, trends, core):
    core.mark_breakouts(items, trends)


def order(items):
    exceptions = [x for x in items if x.get("breakout")]
    exceptions.sort(key=lambda x: (x["breakout"]["india_trends"],
                                   len(x["breakout"]["publishers"]), x["audience_score"]), reverse=True)
    return exceptions + [x for x in items if not x.get("breakout")]
