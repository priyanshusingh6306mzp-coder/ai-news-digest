import os
from pathlib import Path

from app.connectors.base import Connector
from app.connectors.html import HTMLConnector
from app.connectors.rss import RSSConnector


def _load_dotenv(path: Path = Path(".env")) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


_load_dotenv()

MAX_ITEMS_PER_SOURCE = 25
PREFILTER_MAX_AGE_HOURS = 168
PREFILTER_MIN_CHARS = 100
CONSECUTIVE_FAILURE_LIMIT = 5
LIVE_API_DEFAULT_LIMIT = 10
SPOTLIGHT_MIN_SOURCES = 2
DB_PATH = Path(os.getenv("DB_PATH", "data/digest.db"))

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "groq")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-20b")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_TPM_LIMIT = int(os.getenv("LLM_TPM_LIMIT", "8000"))
LLM_MAX_TOKENS_PER_RUN = int(os.getenv("LLM_MAX_TOKENS_PER_RUN", "100000"))

# Estimated pricing for openai/gpt-oss-20b (Groq); adjust for other models.
PRICE_PER_1M_INPUT_USD = 0.17
PRICE_PER_1M_OUTPUT_USD = 0.36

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
