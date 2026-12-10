from app.config import PRICE_PER_1M_INPUT_USD, PRICE_PER_1M_OUTPUT_USD


def estimate_cost(input_tokens: int, output_tokens: int) -> float:
    """Estimate USD API cost from token counts using configured per-1M rates."""
    return (
        (input_tokens / 1_000_000) * PRICE_PER_1M_INPUT_USD
        + (output_tokens / 1_000_000) * PRICE_PER_1M_OUTPUT_USD
    )
