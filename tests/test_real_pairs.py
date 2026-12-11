from datetime import datetime, timezone
import json
from pathlib import Path

import pytest

from app.models import RawItem
from app.processing.dedup import cluster_items

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "real_pairs.json"
DEC11_FIXTURE_PATH = Path(__file__).parent / "fixtures" / "real_pairs_dec11.json"
FETCHED = datetime(2026, 12, 10, 5, 30, tzinfo=timezone.utc)


def _load_fixture(path: Path = FIXTURE_PATH) -> dict[str, RawItem]:
    raw = json.loads(path.read_text(encoding="utf-8"))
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


def _matching_clusters(keys: list[str], path: Path = FIXTURE_PATH) -> list:
    data = _load_fixture(path)
    fillers = [item for k, item in data.items() if k.startswith("filler_")]
    target_items = [data[k] for k in keys]
    clusters, _ = cluster_items([*target_items, *fillers])
    target_urls = {it.url for it in target_items}
    return [c for c in clusters if any(it.url in target_urls for it in c.items)]


@pytest.mark.parametrize("key_a,key_b", [
    ("oolka_inc42", "oolka_ys"),
    ("curium_inc42", "curium_ys"),
    ("phonepe_inc42", "phonepe_ys"),
    ("swiggy_inc42", "swiggy_ys"),
])
def test_real_positive_pairs_merge(key_a: str, key_b: str) -> None:
    assert len(_matching_clusters([key_a, key_b])) == 1


@pytest.mark.parametrize("key_a,key_b", [
    ("swara_ys", "phonepe_ys"),
    ("accel_inc42", "elevation_inc42"),
    ("spicejet_ys", "swiggy_ys"),
    ("yc_10x_andrew", "yc_10x_david"),
])
def test_real_negative_pairs_stay_separate(key_a: str, key_b: str) -> None:
    assert len(_matching_clusters([key_a, key_b])) == 2


@pytest.mark.parametrize("key_a,key_b", [
    ("zfunds_inc42", "zfunds_ys"),
    ("navi_drhp_inc42", "navi_drhp_ys"),
    ("tbx_inc42", "tbx_ys"),
    ("ninjacart_inc42", "ninjacart_ys"),
])
def test_dec11_cross_outlet_pairs_merge(key_a: str, key_b: str) -> None:
    matched = _matching_clusters([key_a, key_b], DEC11_FIXTURE_PATH)
    assert len(matched) == 1
    assert len(matched[0].source_urls) == 2


def test_dec11_same_outlet_ipo_and_bulk_deals_stay_separate() -> None:
    ipo_keys = ["ipo_atomberg", "ipo_fibe", "ipo_prism", "ipo_incred"]
    assert len(_matching_clusters(ipo_keys, DEC11_FIXTURE_PATH)) == 4
    assert len(_matching_clusters(["meesho_bulk", "groww_bulk"], DEC11_FIXTURE_PATH)) == 2
