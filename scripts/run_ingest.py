import json
import logging
from pathlib import Path

from app.config import SOURCES
from app.pipeline import run_ingestion

CLUSTER_OUTPUTS = (Path("data/clusters.json"), Path("examples/clusters_sample.json"))
SNAPSHOT_OUTPUTS = (Path("data/snapshot.json"), Path("examples/snapshot_sample.json"))


def _write_json(paths: tuple[Path, ...], data: object) -> None:
    serialized = json.dumps(data, indent=2)
    for out_path in paths:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(serialized, encoding="utf-8")
        print(f"Wrote {out_path}")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    # Silence per-request httpx/httpcore INFO chatter so only our logs show.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    clusters, stats, source_counts = run_ingestion(SOURCES)

    print("Per-source counts:")
    for source, count in source_counts.items():
        print(f"  {source}: {count}")
    print(f"Stats: {stats.model_dump()}")

    multi_clusters = [c for c in clusters if len(c.items) >= 2]
    print(f"\nMulti-item clusters ({len(multi_clusters)}):")
    for cluster in multi_clusters:
        print(f"- [{cluster.cluster_id}] {cluster.primary_item.title}")
        for member in cluster.items:
            print(f"    * ({member.source_name}) {member.title}")

    cluster_payload = {
        "stats": stats.model_dump(mode="json"),
        "source_counts": source_counts,
        "clusters": [c.model_dump(mode="json") for c in clusters],
    }
    snapshot_payload = [
        item.model_dump(mode="json")
        for cluster in clusters
        for item in cluster.items
    ]
    _write_json(CLUSTER_OUTPUTS, cluster_payload)
    _write_json(SNAPSHOT_OUTPUTS, snapshot_payload)


if __name__ == "__main__":
    main()
