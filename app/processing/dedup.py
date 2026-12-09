from collections import defaultdict
import hashlib
import re

from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from app.models import RawItem, RunStats, StoryCluster
from app.processing.urls import normalize_url

SIMILARITY_THRESHOLD = 0.55
SIGNAL_BONUS = 0.15

_MONEY_RE = re.compile(
    r"(?i)(?:([$€£₹]|rs\.?|inr|usd)\s*)?(\d+(?:,\d{3})*(?:\.\d+)?)\s*"
    r"(k|thousand|m|mn|million|b|bn|billion|cr|crore|crores|lakh|lakhs)\b"
    r"|([$€£₹])\s*(\d+(?:,\d{3})*(?:\.\d+)?)\b"
)
_SCALE = {
    "k": 1_000, "thousand": 1_000,
    "m": 1_000_000, "mn": 1_000_000, "million": 1_000_000,
    "b": 1_000_000_000, "bn": 1_000_000_000, "billion": 1_000_000_000,
    "lakh": 100_000, "lakhs": 100_000,
    "cr": 10_000_000, "crore": 10_000_000, "crores": 10_000_000,
}
_CURRENCIES = {"rs": "₹", "rs.": "₹", "inr": "₹", "usd": "$"}
_ENTITY_RE = re.compile(r"\b[A-Z][a-zA-Z0-9]+\b")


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
        if ra != rb:
            self.parent[rb] = ra


def _extract_money(text: str) -> set[tuple[str, int]]:
    mentions: set[tuple[str, int]] = set()
    for match in _MONEY_RE.finditer(text):
        if match.group(2) is not None:
            raw_curr = (match.group(1) or "").lower()
            amount = float(match.group(2).replace(",", "")) * _SCALE[match.group(3).lower()]
        else:
            raw_curr = match.group(4).lower()
            amount = float(match.group(5).replace(",", ""))
        curr = _CURRENCIES.get(raw_curr, raw_curr)
        mentions.add((curr, int(round(amount))))
    return mentions


def _shares_money(a: set[tuple[str, int]], b: set[tuple[str, int]]) -> bool:
    # Allow unprefixed amounts (e.g. "10 million") to match "$10M", but not "$" vs "₹".
    return any(v1 == v2 and (c1 == c2 or not c1 or not c2) for c1, v1 in a for c2, v2 in b)


def _extract_entities(text: str) -> set[str]:
    return {w for w in _ENTITY_RE.findall(text) if w.lower() not in ENGLISH_STOP_WORDS}


def _compute_similarities(texts: list[str]) -> list[list[float]]:
    try:
        matrix = TfidfVectorizer(stop_words="english").fit_transform(texts)
        return cosine_similarity(matrix).tolist()
    except ValueError:
        # Fallback when all texts are empty or contain only stop words.
        return [[0.0] * len(texts) for _ in texts]


def _score_pair(
    base_sim: float, money_a: set[tuple[str, int]], money_b: set[tuple[str, int]],
    entities_a: set[str], entities_b: set[str],
) -> float:
    if _shares_money(money_a, money_b) or len(entities_a & entities_b) >= 2:
        return min(1.0, base_sim + SIGNAL_BONUS)
    return base_sim


def pair_score(a: RawItem, b: RawItem) -> float:
    """Return the final similarity score between two RawItems (TF-IDF + signal bonus)."""
    texts = [f"{r.title} {r.clean_text[:1000]}".strip() for r in (a, b)]
    base_sim = _compute_similarities(texts)[0][1]
    return _score_pair(
        base_sim, _extract_money(texts[0]), _extract_money(texts[1]),
        _extract_entities(texts[0]), _extract_entities(texts[1]),
    )


def cluster_items(
    items: list[RawItem], threshold: float = SIMILARITY_THRESHOLD
) -> tuple[list[StoryCluster], RunStats]:
    """Merge URL duplicates and cluster related stories via TF-IDF + entity/amount signals."""
    if not items:
        return [], RunStats()

    url_groups: dict[str, list[RawItem]] = defaultdict(list)
    for item in items:
        url_groups[normalize_url(item.url)].append(item)

    # Sort URLs so TF-IDF vocabulary and union-find remain independent of input order.
    sorted_urls = sorted(url_groups)
    reps = [max(url_groups[u], key=lambda it: (len(it.clean_text), it.title, it.url)) for u in sorted_urls]

    uf = _UnionFind(len(reps))
    if len(reps) > 1:
        texts = [f"{r.title} {r.clean_text[:1000]}".strip() for r in reps]
        sims = _compute_similarities(texts)
        money_sets = [_extract_money(t) for t in texts]
        entity_sets = [_extract_entities(t) for t in texts]

        for i in range(len(reps)):
            for j in range(i + 1, len(reps)):
                score = _score_pair(sims[i][j], money_sets[i], money_sets[j], entity_sets[i], entity_sets[j])
                if score >= threshold:
                    uf.union(i, j)

    url_to_root = {u: uf.find(idx) for idx, u in enumerate(sorted_urls)}
    components: dict[int, list[RawItem]] = defaultdict(list)
    for item in items:
        components[url_to_root[normalize_url(item.url)]].append(item)

    clusters: list[StoryCluster] = []
    for members in components.values():
        primary = max(members, key=lambda it: (len(it.clean_text), it.title, it.url))
        source_urls = list(dict.fromkeys(normalize_url(it.url) for it in members))
        published_at = min((it.published_at for it in members if it.published_at is not None), default=None)
        cluster_id = hashlib.sha1(normalize_url(primary.url).encode("utf-8")).hexdigest()[:10]
        clusters.append(StoryCluster(
            cluster_id=cluster_id, primary_item=primary, items=members,
            source_urls=source_urls, published_at=published_at,
        ))

    # Newest first, with undated clusters placed last and cluster_id as tie-breaker.
    clusters.sort(
        key=lambda c: (c.published_at is None, -c.published_at.timestamp() if c.published_at else 0.0, c.cluster_id)
    )
    stats = RunStats(items_fetched=len(items), clusters=len(clusters), duplicates_merged=len(items) - len(clusters))
    return clusters, stats
