from datetime import datetime, timezone
import json
from pathlib import Path

import pytest

from app.models import RawItem
from app.processing.dedup import cluster_items

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "real_pairs.json"
FETCHED = datetime(2026, 12, 10, 5, 30, tzinfo=timezone.utc)


def _load_fixture() -> dict[str, RawItem]:
    raw = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    return {
        key: RawItem(
            title=entry["title"],
            url=entry["url"],
            source_name=entry["source"],
            clean_text=entry["clean_text"],
            fetched_at=FETCHED,
        )
        for key, entry in raw.items()
    }


def _cluster_for(key_a: str, key_b: str) -> int:
    data = _load_fixture()
    fillers = [item for k, item in data.items() if k.startswith("filler_")]
    clusters, _ = cluster_items([data[key_a], data[key_b], *fillers])
    # Return cluster count for the pair (1 if merged, 2 if kept separate).
    pair_urls = {data[key_a].url, data[key_b].url}
    matching = [c for c in clusters if any(it.url in pair_urls for it in c.items)]
    return len(matching)


@pytest.mark.parametrize("key_a,key_b", [
    ("oolka_inc42", "oolka_ys"),
    ("curium_inc42", "curium_ys"),
    ("phonepe_inc42", "phonepe_ys"),
])
def test_real_positive_pairs_merge(key_a: str, key_b: str) -> None:
    assert _cluster_for(key_a, key_b) == 1


@pytest.mark.xfail(strict=False, reason="needs title-similarity signal")
def test_real_swiggy_instamart_pair_merges() -> None:
    assert _cluster_for("swiggy_inc42", "swiggy_ys") == 1


@pytest.mark.parametrize("key_a,key_b", [
    ("swara_ys", "phonepe_ys"),
    ("accel_inc42", "elevation_inc42"),
])
def test_real_negative_pairs_stay_separate(key_a: str, key_b: str) -> None:
    assert _cluster_for(key_a, key_b) == 2
