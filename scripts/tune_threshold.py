import argparse
import json
import logging
from pathlib import Path

from app.config import SOURCES
from app.models import RawItem
from app.pipeline import run_ingestion
from app.processing.dedup import (
    SIMILARITY_THRESHOLD,
    _extract_money,
    _item_text,
    pairwise_score_parts,
    pairwise_scores,
    title_similarity,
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


def _format_bonus(text_a: str, text_b: str, bonuses: dict[str, float]) -> str:
    amt, title_b = bonuses["amount"], bonuses["title"]
    amt_detail = ""
    if amt > 0:
        m_a, m_b = _extract_money(text_a), _extract_money(text_b)
        matched = sorted({f"{c1 or c2}{v1:,}" for c1, v1 in m_a for c2, v2 in m_b if v1 == v2 and (c1 == c2 or not c1 or not c2)})
        amt_detail = f" [{', '.join(matched)}]" if matched else ""
    return f"amount={amt:.2f}{amt_detail}, title={title_b:.2f}"


def _print_pairs(
    label: str,
    rows: list[tuple[float, float, dict[str, float], float, int, int]],
    items: list[RawItem],
    texts: list[str],
) -> None:
    print(f"\n{label} ({len(rows)}):")
    for score, base, bonuses, t_sim, i, j in rows:
        bonus_str = _format_bonus(texts[i], texts[j], bonuses)
        print(
            f"  {score:.4f} (base={base:.4f}, {bonus_str}, title_sim={t_sim:.4f}) | "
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
        base, bonuses = parts[(i, j)]
        t_sim = title_similarity(items[i].title, items[j].title)
        row = (score, base, bonuses, t_sim, i, j)
        if base >= 0.2 or t_sim >= 0.3:
            candidates.append(row)
        if score >= SIMILARITY_THRESHOLD:
            merged.append(row)

    candidates.sort(key=lambda r: r[0], reverse=True)
    merged.sort(key=lambda r: r[0])
    _print_pairs("Pairs with base >= 0.20 OR title_sim >= 0.30 (sorted by final score)", candidates, items, texts)
    _print_pairs(f"ALL pairs AT OR ABOVE threshold ({SIMILARITY_THRESHOLD:.2f})", merged, items, texts)


if __name__ == "__main__":
    main()
