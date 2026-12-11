import logging
import re

from pydantic import BaseModel, ValidationError

from app.llm.base import LLMClient
from app.llm.cost import estimate_cost
from app.schemas import ExtractionResult

logger = logging.getLogger(__name__)

_FENCE_RE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```$", re.DOTALL | re.IGNORECASE)


class LLMUsage(BaseModel):
    calls: int = 0
    retries: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_seconds: float = 0.0
    estimated_cost_usd: float = 0.0
    provider_failed: bool = False


def _is_model_output_error(exc: Exception) -> bool:
    # Groq returns HTTP 400 containing "Failed to" when json_object output fails validation server-side.
    return getattr(exc, "status_code", None) == 400 and "Failed to" in str(exc)


def _strip_json_fence(text: str) -> str:
    stripped = text.strip()
    match = _FENCE_RE.match(stripped)
    return match.group(1).strip() if match else stripped


def run_extraction(
    client: LLMClient,
    system: str,
    user: str,
    allowed_urls: list[str],
) -> tuple[ExtractionResult | None, LLMUsage]:
    """Run structured extraction with one validation-error retry; never raise."""
    schema = ExtractionResult.model_json_schema()
    usage = LLMUsage()
    current_user = user

    for attempt in range(2):
        try:
            response = client.complete(system, current_user, schema)
        except Exception as exc:
            if _is_model_output_error(exc):
                usage.calls += 1
                if attempt > 0:
                    usage.retries += 1
                logger.warning("LLM rejected JSON output on attempt %d", attempt + 1)
                current_user = f"{user}\n\nYour previous answer was invalid: {exc}. Return corrected JSON only."
                continue
            logger.warning("LLM client call failed on attempt %d: %s", attempt + 1, type(exc).__name__)
            usage.provider_failed = True
            break

        usage.calls += 1
        if attempt > 0:
            usage.retries += 1
        usage.input_tokens += response.input_tokens
        usage.output_tokens += response.output_tokens
        usage.latency_seconds += response.latency_seconds

        try:
            cleaned = _strip_json_fence(response.text)
            result = ExtractionResult.model_validate_json(cleaned, context={"allowed_urls": allowed_urls})
            usage.estimated_cost_usd = estimate_cost(usage.input_tokens, usage.output_tokens)
            return result, usage
        except (ValidationError, ValueError) as exc:
            logger.warning("Extraction validation failed on attempt %d: %s", attempt + 1, exc)
            # Feed the exact validation error back so the model can self-correct once.
            current_user = f"{user}\n\nYour previous answer was invalid: {exc}. Return corrected JSON only."

    usage.estimated_cost_usd = estimate_cost(usage.input_tokens, usage.output_tokens)
    return None, usage
