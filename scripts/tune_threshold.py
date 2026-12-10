import argparse
import json
import logging
from pathlib import Path
import re

from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS

from app.config import SOURCES
from app.models import RawItem
from app.pipeline import run_ingestion
from app.processing.dedup import (
    SIMILARITY_THRESHOLD,
    _extract_entities,
    _extract_money,
    _item_text,
    pairwise_score_parts,
    pairwise_scores,
)

SNAPSHOT_PATH = Path("data/snapshot.json")


def _load_items(live: bool) -> list[RawItem]:
    if not live and SNAPSHOT_PATH.exists():
        raw = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
        items = [RawItem.model_validate(entry) for entry in raw]
        print(f"Loaded {len(items)} items from {SNAPSHOT_PATH}")
        return items
    clusters, stats, _ = run_ingestion(SOURCES)
    print(f"Fetched live: items={stats.items_fetched} clusters={stats.clusters} merged={stats.duplicates_merged}")
    return [item for cluster in clusters for item in cluster.items]


def _title_jaccard(title_a: str, title_b: str) -> float:
    tok_a = {w for w in re.findall(r"[a-z0-9]{2,}", title_a.lower()) if w not in ENGLISH_STOP_WORDS}
    tok_b = {w for w in re.findall(r"[a-z0-9]{2,}", title_b.lower()) if w not in ENGLISH_STOP_WORDS}
    return len(tok_a & tok_b) / len(tok_a | tok_b) if (tok_a and tok_b) else 0.0


def _bonus_reason(text_a: str, text_b: str, bonus: float) -> str:
    if bonus <= 0:
        return "none"
    reasons: list[str] = []
    m_a, m_b = _extract_money(text_a), _extract_money(text_b)
    matched_vals = sorted({f"{c1 or c2}{v1:,}" for c1, v1 in m_a for c2, v2 in m_b if v1 == v2 and (c1 == c2 or not c1 or not c2)})
    if matched_vals:
        reasons.append(f"amount: {', '.join(matched_vals)}")
    shared_ent = sorted(_extract_entities(text_a) & _extract_entities(text_b))
    if len(shared_ent) >= 2:
        reasons.append(f"entities: {', '.join(shared_ent)}")
    return " | ".join(reasons) if reasons else "none"


def _print_pairs(label: str, rows: list[tuple[float, float, float, float, int, int]], items: list[RawItem], parts_texts: list[str]) -> None:
    print(f"\n{label} ({len(rows)}):")
    for score, base, bonus, title_sim, i, j in rows:
        reason = _bonus_reason(parts_texts[i], parts_texts[j], bonus)
        print(
            f"  {score:.4f} (base={base:.4f}, bonus={bonus:.2f} [{reason}], title_sim={title_sim:.4f}) | "
            f"[{items[i].source_name}] {items[i].title}  <->  [{items[j].source_name}] {items[j].title}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect similarity scores around clustering threshold.")
    parser.add_argument("--live", action="store_true", help="Fetch live sources even if snapshot exists.")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    items = _load_items(live=args.live)
    scores, parts = pairwise_scores(items), pairwise_score_parts(items)
    texts = [_item_text(it) for it in items]

    candidates, merged = [], []
    for (i, j), score in scores.items():
        base, bonus = parts[(i, j)]
        title_sim = _title_jaccard(items[i].title, items[j].title)
        row = (score, base, bonus, title_sim, i, j)
        if base >= 0.2 or title_sim >= 0.3:
            candidates.append(row)
        if score >= SIMILARITY_THRESHOLD:
            merged.append(row)

    candidates.sort(key=lambda r: r[0], reverse=True)
    merged.sort(key=lambda r: r[0])
    _print_pairs("Pairs with base >= 0.20 OR title_sim >= 0.30 (sorted by final score)", candidates, items, texts)
    _print_pairs(f"ALL pairs AT OR ABOVE threshold ({SIMILARITY_THRESHOLD:.2f})", merged, items, texts)


if __name__ == "__main__":
    main()
