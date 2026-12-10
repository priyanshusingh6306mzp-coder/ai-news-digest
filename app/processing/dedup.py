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
    "k": 1_000, "thousand": 1_000, "m": 1_000_000, "mn": 1_000_000, "million": 1_000_000,
    "b": 1_000_000_000, "bn": 1_000_000_000, "billion": 1_000_000_000,
    "lakh": 100_000, "lakhs": 100_000, "cr": 10_000_000, "crore": 10_000_000, "crores": 10_000_000,
}
_CURRENCIES = {"rs": "₹", "rs.": "₹", "inr": "₹", "usd": "$"}
_ENTITY_RE = re.compile(r"\b[A-Z][a-zA-Z0-9]+\b")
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
        if ra != rb:
            self.parent[rb] = ra


def is_roundup(item: RawItem) -> bool:
    """Flag multi-topic digest/roundup headlines by substring match (can over-flag e.g. 'Daily active users')."""
    lowered = item.title.lower()
    return any(marker in lowered for marker in _ROUNDUP_MARKERS)


def _item_text(item: RawItem) -> str:
    return f"{item.title} {item.clean_text[:1000]}".strip()


def _extract_money(text: str) -> set[tuple[str, int]]:
    mentions: set[tuple[str, int]] = set()
    for match in _MONEY_RE.finditer(text):
        if match.group(2) is not None:
            raw_curr = (match.group(1) or "").lower()
            amount = float(match.group(2).replace(",", "")) * _SCALE[match.group(3).lower()]
        else:
            raw_curr, amount = match.group(4).lower(), float(match.group(5).replace(",", ""))
        mentions.add((_CURRENCIES.get(raw_curr, raw_curr), int(round(amount))))
    return mentions

def _shares_money(a: set[tuple[str, int]], b: set[tuple[str, int]]) -> bool:
    # Allow unprefixed amounts (e.g. "10 million") to match "$10M", but not "$" vs "₹".
    return any(v1 == v2 and (c1 == c2 or not c1 or not c2) for c1, v1 in a for c2, v2 in b)

def _extract_entities(text: str) -> set[str]:
    return {w for w in _ENTITY_RE.findall(text) if w.lower() not in ENGLISH_STOP_WORDS}


def _pair_bonus(money_a: set[tuple[str, int]], money_b: set[tuple[str, int]], ent_a: set[str], ent_b: set[str]) -> float:
    return SIGNAL_BONUS if (_shares_money(money_a, money_b) or len(ent_a & ent_b) >= 2) else 0.0


def pairwise_score_parts(items: list[RawItem]) -> dict[tuple[int, int], tuple[float, float]]:
    """Return {(i, j): (base_tfidf, bonus)} across the full batch for all i < j."""
    if len(items) < 2:
        return {}
    texts = [_item_text(it) for it in items]
    try:
        sims = cosine_similarity(TfidfVectorizer(stop_words="english").fit_transform(texts)).tolist()
    except ValueError:
        sims = [[0.0] * len(items) for _ in items]

    roundups = [is_roundup(it) for it in items]
    money_sets, entity_sets = [_extract_money(t) for t in texts], [_extract_entities(t) for t in texts]
    parts: dict[tuple[int, int], tuple[float, float]] = {}
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            parts[(i, j)] = (0.0, 0.0) if (roundups[i] or roundups[j]) else (
                float(sims[i][j]), _pair_bonus(money_sets[i], money_sets[j], entity_sets[i], entity_sets[j])
            )
    return parts


def pairwise_scores(items: list[RawItem]) -> dict[tuple[int, int], float]:
    """Compute capped batch similarity scores for all item index pairs (i < j)."""
    return {pair: min(1.0, base + bonus) for pair, (base, bonus) in pairwise_score_parts(items).items()}


def pair_score(a: RawItem, b: RawItem, corpus: list[RawItem] | None = None) -> float:
    """Score two items using either the full corpus TF-IDF fit or a 2-item fit."""
    if corpus is None:
        return pairwise_scores([a, b])[(0, 1)]
    if is_roundup(a) or is_roundup(b):
        return 0.0
    text_a, text_b = _item_text(a), _item_text(b)
    try:
        mat = TfidfVectorizer(stop_words="english").fit([_item_text(it) for it in corpus]).transform([text_a, text_b])
        base = float(cosine_similarity(mat[0:1], mat[1:2])[0][0])
    except ValueError:
        base = 0.0
    bonus = _pair_bonus(_extract_money(text_a), _extract_money(text_b), _extract_entities(text_a), _extract_entities(text_b))
    return min(1.0, base + bonus)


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

    clusters: list[StoryCluster] = []
    for members in components.values():
        primary = max(members, key=lambda it: (len(it.clean_text), it.title, it.url))
        clusters.append(StoryCluster(
            cluster_id=hashlib.sha1(normalize_url(primary.url).encode("utf-8")).hexdigest()[:10],
            primary_item=primary, items=members,
            source_urls=list(dict.fromkeys(normalize_url(it.url) for it in members)),
            published_at=min((it.published_at for it in members if it.published_at is not None), default=None),
        ))

    clusters.sort(key=lambda c: (c.published_at is None, -c.published_at.timestamp() if c.published_at else 0.0, c.cluster_id))
    return clusters, RunStats(items_fetched=len(items), clusters=len(clusters), duplicates_merged=len(items) - len(clusters))
