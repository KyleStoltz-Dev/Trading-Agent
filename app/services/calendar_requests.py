"""Resolve unambiguous today-only requests using the host clock, not model dates."""

import re
from datetime import date
from typing import Any


def resolve_calendar_arguments(
    message: str, arguments: dict[str, Any], local_date: date | None,
) -> dict[str, Any]:
    if local_date is None or not re.search(r"\btoday\b", message, re.IGNORECASE):
        return arguments
    # Mixed or explicitly dated windows remain the caller's responsibility.
    if re.search(
        r"\d{4}-\d{2}-\d{2}|\b(tomorrow|yesterday|week|month|year|next|last|prior|"
        r"previous|since|until|between|through|from|range)\b",
        message, re.IGNORECASE,
    ):
        return arguments
    return {**arguments, "start": local_date.isoformat(), "end": local_date.isoformat()}


def ground_today_brief_heading(message: str, response: str, local_date: date | None) -> str:
    """Date a today-only brief from the host, not an unrelated saved-plan reference."""
    if not re.search(r"\b(?:pre[- ]session|pre[- ]market|premarket)\b.*\bbrief\b",
                     message, re.IGNORECASE):
        return response
    arguments: dict[str, Any] = {}
    resolved = resolve_calendar_arguments(message, arguments, local_date)
    if resolved is arguments:
        return response
    lines = response.strip().splitlines()
    if lines and "brief" in lines[0].casefold():
        lines = lines[1:]
    body = "\n".join(lines).lstrip()
    return f"**Trading Agent: Pre-session brief — {resolved['start']}**\n\n{body}"
