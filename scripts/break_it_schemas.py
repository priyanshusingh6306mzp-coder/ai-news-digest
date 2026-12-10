"""Break-it checks for the extraction schemas. Prints PASS or FAIL per case."""
from pydantic import ValidationError

from app.llm.base import LLMClient, LLMResponse
from app.llm.extract import run_extraction
from app.schemas import ExtractionResult

ALLOWED = ["https://example.com/a"]


def payload(**over):
    item = {
        "section": "fundraising",
        "company": "Acme",
        "round": "Series A",
        "amount": "$10M",
        "investors": ["Sequoia"],
        "summary": "Acme raised $10M in a Series A round.",
        "source_urls": ALLOWED[:],
        "evidence_span": "Acme raised $10M in a Series A round led by Sequoia",
        "confidence": 0.9,
    }
    item.update(over)
    return {"relevant": True, "reason": "funding news", "item": item}


def rejected(data, allowed=ALLOWED):
    try:
        ExtractionResult.model_validate(data, context={"allowed_urls": allowed})
        return False
    except (ValidationError, ValueError):
        return True


def report(name, ok):
    print(("PASS  " if ok else "FAIL  ") + name)


class BoomLLM(LLMClient):
    def complete(self, system, user, json_schema):
        raise RuntimeError("provider exploded")


report("baseline valid payload is accepted", not rejected(payload()))
report("confidence=7 is rejected", rejected(payload(confidence=7)))
report("empty evidence_span is rejected", rejected(payload(evidence_span="")))
report("very short evidence_span ('Acme') is rejected", rejected(payload(evidence_span="Acme")))
report("source_url outside allowed_urls is rejected",
       rejected(payload(source_urls=["https://evil.example/fake"])))

try:
    result, usage = run_extraction(BoomLLM(), "system", "user", ALLOWED)
    report("provider exception returns (None, usage) without raising", result is None)
except Exception as exc:  # noqa: BLE001
    report(f"provider exception returns (None, usage) without raising (raised {exc!r})", False)

extra_rejected = rejected(payload(unexpected_field="x"))
report("extra fields are rejected (strict)", extra_rejected)