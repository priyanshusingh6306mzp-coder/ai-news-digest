from collections import defaultdict
import hashlib
import re

from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from app.models import RawItem, RunStats, StoryCluster
from app.processing.urls import normalize_url

SIMILARITY_THRESHOLD = 0.55
SIGNAL_BONUS = 0.15
TITLE_SIM_MIN = 0.30
TITLE_BASE_MIN = 0.30
TITLE_BONUS = 0.25

_MONEY_RE = re.compile(
    r"(?i)(?:([$€£₹]|rs\.?|inr|usd)\s*)?(\d+(?:,\d{3})*(?:\.\d+)?)\s*"
    r"(k|thousand|m|mn|million|b|bn|billion|cr|crore|crores|lakh|lakhs)\b"
    r"|([$€£₹])\s*(\d+(?:,\d{3})*(?:\.\d+)?)\b"
)
_SCALE = {
    "k": 1_000, "thousand": 1_000, "m": 1_000_000, "mn": 1_000_000, "million": 1_000_000,
    "b": 1_000_000_000, "bn": 1_000_000_000, "billion": 1_000_000_000,
    "lakh": 100_000, "lakhs": 100_000, "cr": 10_000_000, "crore": 10_000_000, "crores": 10_000_000,
}
_CURRENCIES = {"rs": "₹", "rs.": "₹", "inr": "₹", "usd": "$"}
_ROUNDUP_MARKERS = ("roundup", "round-up", "daily", "weekly", "newsletter", "& more", "news and updates", "top stories", ";")

class _UnionFind:
    def __init__(self, size: int) -> None:
        self.parent = list(range(size))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        self.parent[rb] = ra

def is_roundup(item: RawItem) -> bool:
    """Flag multi-topic digest/roundup headlines by substring match (can over-flag e.g. 'Daily active users' or ';')."""
    lowered = item.title.lower()
    return any(marker in lowered for marker in _ROUNDUP_MARKERS)

def title_similarity(title_a: str, title_b: str) -> float:
    """Jaccard similarity of lowercase title words after removing English stop words."""
    tok_a = {w for w in re.findall(r"[a-z0-9]{2,}", title_a.lower()) if w not in ENGLISH_STOP_WORDS}
    tok_b = {w for w in re.findall(r"[a-z0-9]{2,}", title_b.lower()) if w not in ENGLISH_STOP_WORDS}
    return len(tok_a & tok_b) / len(tok_a | tok_b) if (tok_a and tok_b) else 0.0

def _item_text(item: RawItem) -> str:
    return f"{item.title} {item.clean_text[:1000]}".strip()

def extract_money(text: str) -> set[tuple[str, int]]:
    mentions: set[tuple[str, int]] = set()
    for match in _MONEY_RE.finditer(text):
        if match.group(2) is not None:
            raw_curr = (match.group(1) or "").lower()
            amount = float(match.group(2).replace(",", "")) * _SCALE[match.group(3).lower()]
        else:
            raw_curr, amount = match.group(4).lower(), float(match.group(5).replace(",", ""))
        mentions.add((_CURRENCIES.get(raw_curr, raw_curr), int(round(amount))))
    return mentions

def shares_money(a: set[tuple[str, int]], b: set[tuple[str, int]]) -> bool:
    # Allow unprefixed amounts (e.g. "10 million") to match "$10M", but not "$" vs "₹".
    return any(v1 == v2 and (c1 == c2 or not c1 or not c2) for c1, v1 in a for c2, v2 in b)

def _bonus_parts(base: float, title_sim: float, money_a: set[tuple[str, int]], money_b: set[tuple[str, int]]) -> dict[str, float]:
    return {
        "amount": SIGNAL_BONUS if shares_money(money_a, money_b) else 0.0,
        "title": TITLE_BONUS if (title_sim >= TITLE_SIM_MIN and base >= TITLE_BASE_MIN) else 0.0,
    }


def pairwise_score_parts(items: list[RawItem]) -> dict[tuple[int, int], tuple[float, dict[str, float]]]:
    """Return {(i, j): (base_tfidf, {'amount': ..., 'title': ...})} across the full batch."""
    if len(items) < 2:
        return {}
    texts = [_item_text(it) for it in items]
    try:
        sims = cosine_similarity(TfidfVectorizer(stop_words="english").fit_transform(texts)).tolist()
    except ValueError:
        sims = [[0.0] * len(items) for _ in items]

    roundups = [is_roundup(it) for it in items]
    money_sets = [extract_money(t) for t in texts]
    parts: dict[tuple[int, int], tuple[float, dict[str, float]]] = {}
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            # Block same-outlet text merges so templated IPO/bulk-deal posts never cluster together.
            if roundups[i] or roundups[j] or items[i].source_name == items[j].source_name:
                parts[(i, j)] = (0.0, {"amount": 0.0, "title": 0.0})
            else:
                base = float(sims[i][j])
                parts[(i, j)] = (base, _bonus_parts(base, title_similarity(items[i].title, items[j].title), money_sets[i], money_sets[j]))
    return parts


def pairwise_scores(items: list[RawItem]) -> dict[tuple[int, int], float]:
    """Compute capped batch similarity scores for all item index pairs (i < j)."""
    return {pair: min(1.0, base + sum(bonuses.values())) for pair, (base, bonuses) in pairwise_score_parts(items).items()}

def pair_score(a: RawItem, b: RawItem, corpus: list[RawItem] | None = None) -> float:
    """Score two items using either the full corpus TF-IDF fit or a 2-item fit."""
    if corpus is None:
        return pairwise_scores([a, b])[(0, 1)]
    if is_roundup(a) or is_roundup(b) or a.source_name == b.source_name:
        return 0.0
    text_a, text_b = _item_text(a), _item_text(b)
    try:
        mat = TfidfVectorizer(stop_words="english").fit([_item_text(it) for it in corpus]).transform([text_a, text_b])
        base = float(cosine_similarity(mat[0:1], mat[1:2])[0][0])
    except ValueError:
        base = 0.0
    bonuses = _bonus_parts(base, title_similarity(a.title, b.title), extract_money(text_a), extract_money(text_b))
    return min(1.0, base + sum(bonuses.values()))

def cluster_items(items: list[RawItem], threshold: float = SIMILARITY_THRESHOLD) -> tuple[list[StoryCluster], RunStats]:
    """Merge URL duplicates and cluster related stories via batch pairwise_scores."""
    if not items:
        return [], RunStats()

    uf = _UnionFind(len(items))
    first_by_url: dict[str, int] = {}
    for idx, item in enumerate(items):
        uf.union(first_by_url.setdefault(normalize_url(item.url), idx), idx)
    for (i, j), score in pairwise_scores(items).items():
        if score >= threshold:
            uf.union(i, j)
    components: dict[int, list[RawItem]] = defaultdict(list)
    for idx, item in enumerate(items):
        components[uf.find(idx)].append(item)
    clusters = [
        StoryCluster(
            cluster_id=hashlib.sha1(normalize_url(p.url).encode("utf-8")).hexdigest()[:10],
            primary_item=p, items=members,
            source_urls=list(dict.fromkeys(normalize_url(it.url) for it in members)),
            published_at=min((it.published_at for it in members if it.published_at is not None), default=None),
        )
        for members in components.values()
        for p in [max(members, key=lambda it: (len(it.clean_text), it.title, it.url))]
    ]

    clusters.sort(key=lambda c: (c.published_at is None, -c.published_at.timestamp() if c.published_at else 0.0, c.cluster_id))
    return clusters, RunStats(items_fetched=len(items), clusters=len(clusters), duplicates_merged=len(items) - len(clusters))
