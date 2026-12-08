"""Conservatively bound one sealed three-route pilot at public native batch tariffs."""

from decimal import Decimal

import requests

from ...scanner_router import MAX_OUTPUT_TOKENS, PILOT_ROUTES, PROVIDERS


def _rate(row: dict, name: str) -> Decimal:
    """Read a nonnegative tariff, defaulting optional billing components to zero."""
    value = Decimal(str(row.get(name, 0)))
    if not value.is_finite() or value < 0:
        raise ValueError("Invalid batch tariff")
    return value


def bound_pilot(items_per_route: int, *, get=requests.get) -> Decimal:
    """Price every item at its full native context and output caps, with a 20% fee margin."""
    if not 1 <= items_per_route <= 40:
        raise ValueError("Unrecognized pilot size")
    total = Decimal(0)
    for model in PILOT_ROUTES:
        response = get(f"https://openrouter.ai/api/v1/models/{model}:batch/endpoints", timeout=15, allow_redirects=False)
        if response.status_code != 200:
            raise ValueError("Batch tariff unavailable")
        quotes = []
        for endpoint in response.json()["data"]["endpoints"]:
            if endpoint["provider_name"] != PROVIDERS[model]:
                continue
            context, prices = endpoint["context_length"], endpoint["pricing"]
            if type(context) is not int or context <= 0:
                raise ValueError("Unknown context cap")
            for tier in [{}, *prices.get("overrides", [])]:
                rates = prices | tier
                if not (_rate(rates, "prompt") > 0 and _rate(rates, "completion") > 0):
                    raise ValueError("Missing text tariff")
                input_rate = _rate(rates, "prompt") + _rate(rates, "input_cache_read") + max(
                    _rate(rates, "input_cache_write"), _rate(rates, "input_cache_write_1h")
                )
                output_rate = _rate(rates, "completion") + _rate(rates, "internal_reasoning")
                quotes.append(context * input_rate + MAX_OUTPUT_TOKENS * output_rate + _rate(rates, "request"))
        if not quotes:
            raise ValueError("No matching native batch tariff")
        total += items_per_route * max(quotes)
    return total * Decimal("1.20")