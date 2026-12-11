from collections import Counter
from datetime import datetime, timedelta, timezone
import json
import sys
from pathlib import Path

from app.llm.cost import estimate_cost
from app.llm.prompts import SYSTEM_PROMPT, build_user_message
from app.models import RawItem
from app.prefilter import prefilter
from app.processing.dedup import cluster_items

LIVE_SNAPSHOT = Path("data/snapshot.json")
USING_SAMPLE = not LIVE_SNAPSHOT.exists()  # fresh clone: use the committed sample
SNAPSHOT_PATH = Path("examples/snapshot_sample.json") if USING_SAMPLE else LIVE_SNAPSHOT
FIXED_OUTPUT_TOKENS_PER_CALL = 400


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # piped output on Windows defaults to cp1252
    raw = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    raw = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    items = [RawItem.model_validate(entry) for entry in raw]
    clusters, _ = cluster_items(items)

    if USING_SAMPLE:
        # Pin "now" to the sample's newest item so the 7-day prefilter is reproducible.
        dates = [i.published_at for i in items if i.published_at]
        now = max(dates) + timedelta(hours=1) if dates else datetime.now(timezone.utc)
        print(f"Using committed sample ({SNAPSHOT_PATH}); 'now' pinned to {now.isoformat()}")
    else:
        now = datetime.now(timezone.utc)
        print(f"Using live snapshot ({SNAPSHOT_PATH})")

    kept, dropped = prefilter(clusters, now=now)

    print(f"Clusters total: {len(clusters)}")
    print(f"Clusters kept: {len(kept)}")
    print(f"Clusters dropped: {len(dropped)}")
    for cluster, reason in dropped:
        primary = cluster.primary_item
        text_len = len(f"{primary.title} {primary.clean_text}".strip())
        age_str = (
            f"{(now - cluster.published_at).total_seconds() / 3600:.1f}h"
            if cluster.published_at
            else "no date"
        )
        print(
            f"  - DROPPED [{cluster.cluster_id}] reason={reason} "
            f"chars={text_len} age={age_str} | {primary.title}"
        )

    print("\nKept clusters token/cost estimate:")
    total_input_tokens = 0
    first_user_msg = ""
    for idx, cluster in enumerate(kept):
        user_msg = build_user_message(cluster)
        if idx == 0:
            first_user_msg = user_msg
        user_chars = len(user_msg)
        est_in = (len(SYSTEM_PROMPT) + user_chars) // 4
        total_input_tokens += est_in
        print(
            f"  [{cluster.cluster_id}] chars={user_chars} "
            f"(msg_tok={user_chars // 4}, total_in_tok={est_in}) | {cluster.primary_item.title}"
        )

    reason_counts = Counter(reason for _, reason in dropped)
    total_output_tokens = len(kept) * FIXED_OUTPUT_TOKENS_PER_CALL
    est_cost = estimate_cost(total_input_tokens, total_output_tokens)
    print(f"\nDrop counts by reason: {dict(reason_counts)}")
    print(
        f"Estimated totals: calls={len(kept)}, input_tokens={total_input_tokens}, "
        f"output_tokens={total_output_tokens}, cost=${est_cost:.6f} (estimate)"
    )
    print(f"SYSTEM_PROMPT length: {len(SYSTEM_PROMPT)} chars")

    if first_user_msg:
        print("\n--- Example user message (first kept cluster) ---")
        print(first_user_msg)


if __name__ == "__main__":
    main()