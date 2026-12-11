from datetime import datetime, timezone
import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.api.main import create_app
from app.connectors.base import Connector
from app.llm.base import MockLLM
from app.models import RawItem
from app.storage.db import DigestStore

NOW = datetime(2026, 12, 11, 0, 0, tzinfo=timezone.utc)


class _StubConnector(Connector):
    def __init__(self, source_name: str, items: list[RawItem]) -> None:
        self.source_name = source_name
        self._items = items

    def fetch(self) -> list[RawItem]:
        return list(self._items)


def _client_with_fixture(tmp_path: Path, responses: list[str] | None = None) -> TestClient:
    store = DigestStore(tmp_path / "test_digest.db")
    item = RawItem(
        title="Oolka raises $45M Series B",
        url="https://example.com/oolka",
        source_name="StubFeed",
        clean_text="Oolka has raised $45M in a Series B funding round led by Bessemer Venture Partners to grow.",
        fetched_at=NOW,
        published_at=NOW,
    )
    llm = MockLLM(responses) if responses is not None else None
    app = create_app(store=store, connectors=[_StubConnector("StubFeed", [item])], llm_client=llm)
    return TestClient(app)


def test_empty_db_home_and_latest_api(tmp_path: Path) -> None:
    store = DigestStore(tmp_path / "empty.db")
    client = TestClient(create_app(store=store))

    home = client.get("/")
    assert home.status_code == 200
    assert "No digest edition yet" in home.text

    latest = client.get("/api/digest/latest")
    assert latest.status_code == 404


def test_post_runs_persists_and_is_returned_by_latest_and_list(tmp_path: Path) -> None:
    # Default MockLLM fallback (llm_client=None, live=False) creates a grounded spotlight item.
    client = _client_with_fixture(tmp_path)

    created = client.post("/api/runs")
    assert created.status_code == 200
    payload = created.json()
    assert payload["status"] == "completed"
    assert payload["stats"]["items_fetched"] == 1

    latest = client.get("/api/digest/latest")
    assert latest.status_code == 200
    assert latest.json()["run_id"] == payload["run_id"]

    runs = client.get("/api/runs")
    assert runs.status_code == 200
    assert len(runs.json()) == 1
    assert runs.json()[0]["run_id"] == payload["run_id"]


def test_home_renders_all_sections_empty_states_and_review_badge(tmp_path: Path) -> None:
    flagged_resp = json.dumps({
        "relevant": True,
        "reason": "Funding news.",
        "item": {
            "section": "fundraising",
            "company": "Oolka",
            "round": "Series B",
            "amount": "$999M",
            "investors": ["Bessemer Venture Partners"],
            "summary": "Oolka raised funding led by Bessemer.",
            "source_urls": ["https://example.com/oolka"],
            "evidence_span": "Oolka has raised $45M in a Series B funding round",
            "confidence": 0.9,
        },
    })
    client = _client_with_fixture(tmp_path, responses=[flagged_resp])
    assert client.post("/api/runs").status_code == 200

    html = client.get("/").text
    for heading in ("Fundraising", "Talent Moves", "Startups Hiring", "Company Spotlight"):
        assert heading in html
    assert "No qualifying items this edition" in html
    assert "Needs review:" in html
    assert "amount not found in source" in html
    assert "Oolka" in html


def _distinct_items(count: int) -> list[RawItem]:
    topics = [
        ("AlphaChip", "semiconductor lithography wafer packaging"),
        ("BetaMed", "cardiology wearable sensor clinical trial"),
        ("GammaFreight", "autonomous rail locomotive yard scheduling"),
        ("DeltaBio", "synthetic enzyme fermentation bioreactor scaleup"),
        ("EpsilonPay", "crossborder treasury settlement stablecoin rails"),
        ("ZetaRobotic", "warehouse humanoid pallet picking actuators"),
        ("EtaCloud", "serverless gpu kernel scheduling compiler"),
        ("ThetaGrid", "substation transformer load balancing storage"),
        ("IotaSec", "identity zero trust kernel eBPF firewall"),
        ("KappaAero", "electric vertical takeoff commuter airframe"),
        ("LambdaEdu", "vocational welder simulatorvr apprenticeship"),
        ("MuChem", "catalytic carbon capture membrane sorbent"),
    ]
    return [
        RawItem(
            title=f"{topics[i][0]} launches major enterprise platform",
            url=f"https://example.com/item/{i}", source_name="StubFeed",
            clean_text=f"{topics[i][0]} builds {topics[i][1]} systems for industrial customers globally. " * 3,
            fetched_at=NOW, published_at=NOW,
        )
        for i in range(count)
    ]


def test_generate_limit_zero_null_three_and_live_default(tmp_path: Path, monkeypatch) -> None:
    items = _distinct_items(12)
    store = DigestStore(tmp_path / "limits.db")
    mock_client = TestClient(create_app(store=store, connectors=[_StubConnector("StubFeed", items)], edition_dir=tmp_path))

    for body in ({"live": False, "limit": 0}, {"live": False, "limit": None}):
        resp = mock_client.post("/editions/generate", json=body)
        assert resp.status_code == 200 and resp.json()["stats"]["llm_calls"] == 12

    limited = mock_client.post("/editions/generate", json={"live": False, "limit": 3})
    assert limited.status_code == 200 and limited.json()["stats"]["llm_calls"] == 3

    monkeypatch.setattr("app.api.main.config.LLM_API_KEY", "test-key")
    irrel = json.dumps({"relevant": False, "reason": "Product update.", "item": None})
    for body in ({"live": True}, {"live": True, "limit": 0}):
        llm = MockLLM([irrel] * 12)
        live_client = TestClient(create_app(
            store=store, connectors=[_StubConnector("StubFeed", items)], llm_client=llm, edition_dir=tmp_path,
        ))
        resp = live_client.post("/editions/generate", json=body)
        assert resp.status_code == 200 and resp.json()["stats"]["llm_calls"] == 10 and len(llm.calls) == 10
