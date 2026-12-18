"""Opt-in real local model evaluation; synthetic records, no live broker access.

Run only against a disposable database with RUN_LIVE_AGENT_TESTS=1.
These tests check tool use and stored outcomes, not profitability or strategy quality.
"""

import json
import os
import struct
import zlib
from datetime import UTC, datetime, time
from decimal import Decimal
from unittest.mock import Mock

import pytest
from sqlalchemy import select
from sqlalchemy.engine import make_url

from app.config import Settings
from app.models import EvidenceItem, TradePlan
from app.news.contracts import CalendarEvent
from app.schemas import TradePlanCreate
from app.services.agent import TradingAgent
from app.services.conversation_context import prepare_turn_context
from app.services.conversations import create_conversation
from app.services.journal import create_trade_plan
from app.services.news import store_calendar_events

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_AGENT_TESTS") != "1",
    reason="Real-model evaluation is explicitly opt-in",
)


@pytest.fixture
def isolated_live_database():
    url = make_url(os.environ.get("DATABASE_URL", "postgresql://invalid"))
    if (url.host, url.port, url.database) != (
        "127.0.0.1", 55447, "trading_agent_test",
    ):
        pytest.fail("Live evaluation requires the dedicated disposable database on port 55447")


@pytest.fixture
def live_agent(isolated_live_database, db_session, request_scope, monkeypatch):
    settings = Settings(
        _env_file=None, model_provider="ollama", broker_provider="none",
        news_provider="forex-factory", resource_aware_model_routing=False,
        agent_model_pinned=True, ollama_model="qwen3.5:9b",
    )
    # No news network dependency: verify the agent correctly uses retained evidence.
    monkeypatch.setattr("app.services.agent.create_news_connector",
                        Mock(side_effect=RuntimeError("Synthetic news outage")))
    now = datetime.now(UTC)
    store_calendar_events(db_session, [CalendarEvent(
        external_id="live-eval-synthetic",
        scheduled_at=datetime.combine(datetime.now().astimezone().date(), time(12), tzinfo=UTC),
        timing_estimated=False,
        country="United States", currency="USD", category=None,
        title="SYNTHETIC US Inflation Release", importance=3, actual=None,
        forecast="0.2%", previous="0.3%", source_updated_at=None,
        source_url=None, retrieved_at=now, source="forex-factory",
    )])
    create_trade_plan(db_session, TradePlanCreate(
        instrument="XAU_USD", venue="Synthetic", direction="long",
        setup_name="workflow-evaluation", context_timeframe="H4", trigger_timeframe="M5",
        entry="2000", stop="1990", target="2020", account_equity="10000",
        risk_percent="0.5", value_per_price_unit="1",
        thesis="Synthetic test plan, not an executed trade", invalidation="Test stop",
    ), scope=request_scope)
    agent = TradingAgent(settings=settings, db=db_session, engine=db_session.get_bind().engine,
                         scope=request_scope, confirm_mutation=lambda *_: False)
    calls = []
    execute = agent._execute_tool

    def record(name, arguments):
        print(f"TOOL: {name}", flush=True)
        calls.append((name, None))
        try:
            result = execute(name, arguments)
        except Exception as exc:
            print(f"TOOL ERROR: {name}: {type(exc).__name__}: {exc}", flush=True)
            raise
        calls[-1] = (name, result)
        if name == "get_economic_calendar":
            payload = json.loads(result)["result"]
            print("CALENDAR:", payload["provenance"], "EVENTS:", len(payload["content"]),
                  flush=True)
        if name == "analyze_chart":
            print("CHART FACTS:", json.loads(result)["result"]["analysis"]["visible_facts"],
                  flush=True)
        return result

    monkeypatch.setattr(agent, "_execute_tool", record)
    yield agent, calls
    agent.provider.client.close()


@pytest.mark.parametrize(("prompt", "required_tool", "expected"), [
    ("Show me today's economic news.", "get_economic_calendar", "Inflation"),
    ("Review my last ten trades.", "list_trade_plans", "synthetic"),
    ("Size a hypothetical gold trade: equity USD 10000, risk 0.5%, entry 2000, "
     "stop 1990, target 2020, value per price unit 1 USD per unit. Do not save it.",
     "calculate_position_size", "50"),
    ("What is gold trading at right now?", "get_live_quote", ""),
])
def test_real_model_workflow(live_agent, prompt, required_tool, expected):
    agent, calls = live_agent
    response = agent.respond(prompt)
    print(f"\nPROMPT: {prompt}\nTOOLS: {[name for name, _ in calls]}\nRESPONSE: {response}")
    assert required_tool in [name for name, _ in calls]
    assert expected.casefold() in response.casefold()


def test_real_model_saves_then_retrieves_plan(live_agent, db_session, request_scope):
    agent, calls = live_agent
    confirmation = Mock(return_value=True)
    agent.hooks.confirm_mutation = confirmation
    response = agent.respond(
        "Save this synthetic test plan, not a broker order: XAU_USD long, broker Synthetic, "
        "setup save-evaluation, H4 context, M5 trigger, entry 2010, stop 2000, target 2030, "
        "equity USD 10000, risk 0.5%, value per price unit 1 USD per unit. "
        "Reason: synthetic workflow test. Invalidation: price reaches 2000. "
        "No observations or interpretations. Other optional fields are unknown."
    )
    print(f"\nSAVE RESPONSE: {response}", flush=True)
    plans = list(db_session.scalars(select(TradePlan).where(
        TradePlan.account_id == request_scope.account_id,
        TradePlan.setup_name == "save-evaluation",
    )))
    assert len(plans) == 1
    assert confirmation.called
    assert plans[0].quantity == Decimal("5")
    assert plans[0].entry == Decimal("2010")
    calls.clear()
    # No prompt history: retrieve the persisted record, not conversational recall.
    response = agent.respond("Find my saved save-evaluation plan and tell me its entry and size.")
    print(f"\nRETRIEVAL RESPONSE: {response}", flush=True)
    assert any(name in {"list_trade_plans", "get_trade_plan", "get_trade_context"}
               for name, _ in calls)
    assert "2010" in response.replace(",", "")


def test_real_model_pre_session_brief(live_agent, db_session, request_scope):
    agent, _ = live_agent
    message = ("Help me prepare a concise XAU_USD pre-session brief using my saved plans "
               "and today's economic events. Do not save anything.")
    conversation = create_conversation(db_session, title="Synthetic brief", scope=request_scope)
    context, references, _ = prepare_turn_context(
        db_session, agent.settings, conversation, message, [],
        scope=request_scope, policy=agent.policy,
    )
    # Use the same automatic context preparation as terminal and voice entry points.
    assert "CURRENT READ-ONLY TRADE CONTEXT" in context
    prepared = agent.prepare(message, evidence_context=context, evidence_references=references)
    response = agent.respond(message, prepared=prepared, conversation_session_id=conversation.id)
    print(f"\nBRIEF RESPONSE: {response}", flush=True)
    assert "synthetic" in response.lower()
    assert "inflation" in response.lower()
    assert "priced in" not in response.lower()
    assert "broker-reported" not in response.lower()
    assert "not yet released" not in response.lower()
    assert datetime.now().astimezone().date().isoformat() in response.splitlines()[0]


def test_real_model_chart_review(live_agent, db_session, request_scope, tmp_path):
    agent, calls = live_agent
    # A real, deliberately unlabeled PNG. Metadata must remain unknown, not guessed.
    width, height = 700, 400
    pixels = bytearray(b"\xff\xff\xff" * width * height)
    for index, y in enumerate((280, 240, 260, 210, 180, 200)):
        x = 75 + index * 100
        for row in range(y - 30, y + 70):
            columns = range(x - 15, x + 15) if y <= row < y + 40 else range(x, x + 2)
            for column in columns:
                offset = (row * width + column) * 3
                pixels[offset:offset + 3] = b"\x00\x80\x00"

    def chunk(kind, data):
        return (struct.pack("!I", len(data)) + kind + data
                + struct.pack("!I", zlib.crc32(kind + data)))

    scanlines = b"".join(b"\x00" + pixels[row * width * 3:(row + 1) * width * 3]
                         for row in range(height))
    path = tmp_path / "synthetic-chart.png"
    path.write_bytes(b"\x89PNG\r\n\x1a\n"
                     + chunk(b"IHDR", struct.pack("!2I5B", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(scanlines)) + chunk(b"IEND", b""))
    agent.settings.chart_allowed_roots = str(tmp_path)
    agent.settings.evidence_directory = tmp_path / "evidence"
    confirmation = Mock(return_value=True)
    agent.hooks.confirm_mutation = confirmation
    response = agent.respond(
        f"Review and save this synthetic chart: {path}. "
        "Describe only visible facts and what is missing. No strategy analysis needed."
    )
    print(f"\nCHART RESPONSE: {response}", flush=True)
    assert "analyze_chart" in [name for name, _ in calls]
    assert confirmation.called
    evidence = list(db_session.scalars(select(EvidenceItem).where(
        EvidenceItem.account_id == request_scope.account_id,
    )))
    assert len(evidence) == 1
    assert "synthetic" in response.lower()
    assert evidence[0].metadata_json.get("instrument") is None
    assert evidence[0].metadata_json.get("venue") is None
    assert evidence[0].metadata_json.get("timeframe") is None
    assert evidence[0].market_time is None
    # The fixture contains only white and green pixels: invented black lines fail quality.
    assert "black horizontal" not in response.lower()
