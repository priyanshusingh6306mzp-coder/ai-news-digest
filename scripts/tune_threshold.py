import argparse
import json
import logging
from pathlib import Path

from app.config import SOURCES
from app.models import RawItem
from app.pipeline import run_ingestion
from app.processing.dedup import SIMILARITY_THRESHOLD, pairwise_score_parts, pairwise_scores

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


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect similarity scores around clustering threshold.")
    parser.add_argument("--live", action="store_true", help="Fetch live sources even if snapshot exists.")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    items = _load_items(live=args.live)
    scores = pairwise_scores(items)
    parts = pairwise_score_parts(items)

    below = [(score, i, j) for (i, j), score in scores.items() if score < SIMILARITY_THRESHOLD]
    at_or_above = [(score, i, j) for (i, j), score in scores.items() if score >= SIMILARITY_THRESHOLD]

    below.sort(key=lambda row: row[0], reverse=True)
    print(f"\nTop 15 highest-scoring pairs BELOW threshold ({SIMILARITY_THRESHOLD:.2f}):")
    for score, i, j in below[:15]:
        base, bonus = parts[(i, j)]
        print(
            f"  {score:.4f} (base={base:.4f}, bonus={bonus:.2f}) | "
            f"[{items[i].source_name}] {items[i].title}  <->  [{items[j].source_name}] {items[j].title}"
        )

    at_or_above.sort(key=lambda row: row[0])
    print(f"\nALL pairs AT OR ABOVE threshold ({SIMILARITY_THRESHOLD:.2f}) ({len(at_or_above)}):")
    for score, i, j in at_or_above:
        base, bonus = parts[(i, j)]
        print(
            f"  {score:.4f} (base={base:.4f}, bonus={bonus:.2f}) | "
            f"[{items[i].source_name}] {items[i].title}  <->  [{items[j].source_name}] {items[j].title}"
        )


if __name__ == "__main__":
    main()
