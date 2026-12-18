from datetime import date

import pytest

from app.services.calendar_requests import ground_today_brief_heading, resolve_calendar_arguments


def test_today_uses_host_date_without_losing_filters():
    arguments = {"start": "2026-12-18T00:00:00Z", "end": "2026-12-18",
                 "countries": ["United States"], "minimum_importance": 2}
    resolved = resolve_calendar_arguments("Show today's news", arguments, date(2026, 12, 17))
    assert resolved == {**arguments, "start": "2026-12-17", "end": "2026-12-17"}
    assert arguments["end"] == "2026-12-18"


@pytest.mark.parametrize("message", [
    "Show tomorrow's news", "Show today and tomorrow", "Show this week's news including today",
    "Compare today with 2026-12-01", "Show events from today until Friday", "Show prior releases",
])
def test_mixed_or_explicit_windows_are_not_overridden(message):
    arguments = {"start": "2026-12-17", "end": "2026-12-18"}
    assert resolve_calendar_arguments(message, arguments, date(2026, 12, 17)) == arguments


def test_today_brief_heading_uses_host_date_and_preserves_evidence():
    result = ground_today_brief_heading(
        "Give a pre-session brief with today's news",
        "## XAU pre-session brief (Dec 18)\n\nSaved plan from Dec 18.", date(2026, 12, 17),
    )
    assert result.startswith("**Trading Agent: Pre-session brief — 2026-12-17**")
    assert "Saved plan from Dec 18." in result
    assert ground_today_brief_heading("Review last week's trades", "unchanged", None) == "unchanged"
