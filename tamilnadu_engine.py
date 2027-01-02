"""Local news includes Chennai and all Tamil Nadu districts."""

key = "TAMIL_NADU"
label = "Tamil Nadu"
limit, hours, budget = 6, 36, 56
feeds = ("https://indianexpress.com/section/cities/chennai/feed/",)
pages = (
    "https://www.thenewsminute.com/tamil-nadu",
    "https://www.deccanchronicle.com/southern-states/tamil-nadu",
    "https://www.indiatoday.in/india/tamil-nadu",
    "https://thesouthfirst.com/category/tamilnadu/",
    "https://www.dtnext.in/news/chennai",
    "https://www.dtnext.in/news/tamilnadu",
    "https://www.newindianexpress.com/states/tamil-nadu",
    "https://www.newindianexpress.com/cities/chennai",
)
priority = (
    "metro",
    "bus",
    "train",
    "rain",
    "warning",
    "power cut",
    "water supply",
    "traffic",
    "schools",
    "exam",
    "jobs",
    "fares",
    "deadline",
    "holiday",
    "scheme",
    "alert",
)


def accepts(item, core):
    if core.matches(
        item["title"],
        ("gold rate today", "gold prices", "silver price", "petrol price today", "today's horoscope"),
    ):
        return False
    if core.matches(item["title"], core.SPORT + ("wickets", "bcci", "world cup")):
        return False
    return core.focus(item) in (key, "CHENNAI_LIFE")
