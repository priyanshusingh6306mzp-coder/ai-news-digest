from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from app.llm.cost import estimate_cost
from app.llm.prompts import SYSTEM_PROMPT, build_user_message
from app.models import RawItem, StoryCluster
from app.prefilter import prefilter
from app.processing.dedup import cluster_items

SNAPSHOT_PATH = Path("data/snapshot.json")
FIXED_OUTPUT_TOKENS_PER_CALL = 400


def _drop_reason(cluster: StoryCluster, now: datetime, max_age_hours: int = 72, min_chars: int = 200) -> str:
    reasons: list[str] = []
    if len(cluster.primary_item.clean_text.strip()) < min_chars:
        reasons.append(f"too short (<{min_chars} chars)")
    if cluster.published_at is not None and cluster.published_at < now - timedelta(hours=max_age_hours):
        reasons.append(f"too old (>{max_age_hours}h)")
    return ", ".join(reasons) or "filtered"


def main() -> None:
    raw = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    items = [RawItem.model_validate(entry) for entry in raw]
    clusters, _ = cluster_items(items)

    now = datetime.now(timezone.utc)
    kept, dropped_count = prefilter(clusters, now=now)
    kept_ids = {c.cluster_id for c in kept}

    print(f"Clusters total: {len(clusters)}")
    print(f"Clusters kept: {len(kept)}")
    print(f"Clusters dropped: {dropped_count}")
    for cluster in clusters:
        if cluster.cluster_id not in kept_ids:
            print(f"  - DROPPED [{cluster.cluster_id}] {cluster.primary_item.title} ({_drop_reason(cluster, now)})")

    print("\nKept clusters token/cost estimate:")
    total_input_tokens = 0
    first_user_msg = ""
    for idx, cluster in enumerate(kept):
        user_msg = build_user_message(cluster)
        if idx == 0:
            first_user_msg = user_msg
        user_chars = len(user_msg)
        # Include system prompt + user message for total request token estimate.
        est_in = (len(SYSTEM_PROMPT) + user_chars) // 4
        total_input_tokens += est_in
        print(f"  [{cluster.cluster_id}] chars={user_chars} (msg_tok={user_chars // 4}, total_in_tok={est_in}) | {cluster.primary_item.title}")

    total_output_tokens = len(kept) * FIXED_OUTPUT_TOKENS_PER_CALL
    est_cost = estimate_cost(total_input_tokens, total_output_tokens)
    print(f"\nEstimated totals: calls={len(kept)}, input_tokens={total_input_tokens}, output_tokens={total_output_tokens}, cost=${est_cost:.6f}")
    print(f"SYSTEM_PROMPT length: {len(SYSTEM_PROMPT)} chars")

    if first_user_msg:
        print("\n--- Example user message (first kept cluster) ---")
        print(first_user_msg)


if __name__ == "__main__":
    main()
