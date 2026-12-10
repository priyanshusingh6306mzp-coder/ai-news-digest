import argparse
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import sys

from app.config import LLM_API_KEY, LLM_BASE_URL, LLM_MODEL
from app.extraction_pipeline import extract_all
from app.llm.openai_compat import OpenAICompatClient
from app.models import RawItem
from app.prefilter import prefilter
from app.processing.dedup import cluster_items

SNAPSHOT_PATH = Path("data/snapshot.json")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run live LLM extraction on a small slice of snapshot.json.")
    parser.add_argument("--limit", type=int, default=1, help="Number of prefiltered clusters to extract (default: 1).")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    if not LLM_API_KEY:
        print("Error: LLM_API_KEY is not set in environment or .env.", file=sys.stderr)
        sys.exit(1)

    raw = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    clusters, _ = cluster_items([RawItem.model_validate(entry) for entry in raw])
    now = datetime.now(timezone.utc)
    kept, _ = prefilter(clusters, now=now)
    batch = kept[: max(0, args.limit)]

    print(f"Using model={LLM_MODEL} base_url={LLM_BASE_URL} on {len(batch)}/{len(kept)} kept clusters")
    client = OpenAICompatClient()
    stories, stats = extract_all(batch, client, now=now)

    print(f"\nExtracted stories ({len(stories)}):")
    for st in stories:
        label = getattr(st.item, "company", None) or getattr(st.item, "person", "")
        print(
            f"  - [{st.item.section}] {label} | needs_review={st.item.needs_review} "
            f"reasons={st.item.review_reasons}"
        )

    print(
        f"\nSummary: calls={stats.llm_calls} retries={stats.llm_retries} "
        f"irrelevant={stats.items_irrelevant} flagged={stats.items_flagged} "
        f"failures={stats.extraction_failures} budget_exhausted={stats.budget_exhausted}"
    )
    print(
        f"Tokens & cost: in={stats.llm_input_tokens} out={stats.llm_output_tokens} "
        f"latency={stats.llm_latency_seconds:.2f}s cost=${stats.estimated_cost_usd:.6f}"
    )


if __name__ == "__main__":
    main()
