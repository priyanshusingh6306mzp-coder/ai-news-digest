from app.connectors.base import Connector
from app.connectors.html import HTMLConnector
from app.connectors.rss import RSSConnector

MAX_ITEMS_PER_SOURCE = 25
PREFILTER_MAX_AGE_HOURS = 168
PREFILTER_MIN_CHARS = 100

# Placeholder token prices (USD per 1M tokens) for cost estimation.
PRICE_PER_1M_INPUT_USD = 0.10
PRICE_PER_1M_OUTPUT_USD = 0.40

SOURCES: list[Connector] = [
    RSSConnector("TechCrunch Startups", "https://techcrunch.com/category/startups/feed/"),
    RSSConnector("Inc42", "https://inc42.com/feed/"),
    RSSConnector("YourStory", "https://yourstory.com/feed"),
    HTMLConnector(
        "YC Blog",
        "https://www.ycombinator.com/blog",
        max_articles=10,
        link_filter="/blog/",
        exclude=(
            "/blog/author/",
            "/blog/tag/",
            "/blog/content/",
            "/blog/jobs",
            "/blog/startup-school",
        ),
    ),
]
