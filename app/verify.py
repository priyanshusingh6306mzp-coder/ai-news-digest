import re

from app.models import StoryCluster
from app.processing.dedup import extract_money, shares_money
from app.processing.urls import normalize_url
from app.schemas import FundraisingItem, HiringItem, StoryItem, TalentMoveItem

_CHAR_TRANSLATION = str.maketrans({
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2013": "-",
    "\u2014": "-",
})


def _normalize_text(text: str) -> str:
    # Map curly quotes/apostrophes and en/em dashes before collapsing whitespace.
    translated = text.translate(_CHAR_TRANSLATION).lower()
    return " ".join(translated.split())


def _name_in_text(name: str, norm_text: str) -> bool:
    cleaned = re.sub(r"(?:'s|')$", "", _normalize_text(name)).strip()
    if not cleaned:
        return False
    return bool(re.search(rf"\b{re.escape(cleaned)}(?:'s)?\b", norm_text))


def verify_item(item: StoryItem, cluster: StoryCluster) -> StoryItem:
    """Flag ungrounded fields on an extracted StoryItem without mutating values."""
    cluster_text = "\n".join(part for m in cluster.items for part in (m.title, m.clean_text) if part)
    norm_cluster = _normalize_text(cluster_text)
    allowed_urls = {normalize_url(u) for u in cluster.source_urls}
    new_reasons: list[str] = []

    if any(normalize_url(u) not in allowed_urls for u in item.source_urls):
        new_reasons.append("source URL not in cluster")

    if _normalize_text(item.evidence_span) not in norm_cluster:
        new_reasons.append("evidence not found in source")

    if isinstance(item, FundraisingItem):
        if item.amount:
            item_amounts = extract_money(item.amount)
            if not item_amounts:
                new_reasons.append("amount unparseable")
            elif not shares_money(item_amounts, extract_money(cluster_text)):
                new_reasons.append("amount not found in source")
        for investor in item.investors:
            if not _name_in_text(investor, norm_cluster):
                new_reasons.append(f"investor not found: {investor}")

    if isinstance(item, TalentMoveItem):
        if not _name_in_text(item.person, norm_cluster):
            new_reasons.append("person not found")
    elif not _name_in_text(item.company, norm_cluster):
        new_reasons.append("company not found")

    if isinstance(item, HiringItem) and item.apply_or_source_url:
        norm_apply = normalize_url(item.apply_or_source_url)
        raw_apply = _normalize_text(item.apply_or_source_url)
        if norm_apply not in allowed_urls and raw_apply not in norm_cluster and norm_apply.lower() not in norm_cluster:
            new_reasons.append("apply URL not in source")

    merged_reasons = list(dict.fromkeys([*item.review_reasons, *new_reasons]))
    needs_review = item.needs_review or bool(new_reasons)
    return item.model_copy(update={"needs_review": needs_review, "review_reasons": merged_reasons})


def verify_items(items: list[StoryItem], clusters_by_id: dict[str, StoryCluster]) -> list[StoryItem]:
    """Verify a batch of StoryItems by matching each item's source_urls to a cluster."""
    by_url = {
        normalize_url(url): cluster
        for cluster in clusters_by_id.values()
        for url in cluster.source_urls
    }
    verified: list[StoryItem] = []
    for item in items:
        cluster = next((by_url[normalize_url(u)] for u in item.source_urls if normalize_url(u) in by_url), None)
        if cluster is None:
            reasons = list(dict.fromkeys([*item.review_reasons, "cluster not found"]))
            verified.append(item.model_copy(update={"needs_review": True, "review_reasons": reasons}))
        else:
            verified.append(verify_item(item, cluster))
    return verified
