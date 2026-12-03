"""Product journey, not strategy research: real DB/policy with scripted external AI.

These tests prove application wiring, not model judgement or live feed health.
"""

import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import select

from app.config import Settings
from app.models import TradePlan
from app.news.contracts import CalendarEvent
from app.policy import PolicyEngine, PolicyViolation
from app.schemas import ChartAnalysis, ChartObservedMetadata
from app.services.agent import TradingAgent
from app.services.conversations import create_conversation
from app.services.evidence import record_chart_analysis
from app.services.news import store_calendar_events
from app.services.trade_context import collect_and_close_broker_trade_context, stored_trade_context


def test_news_size_confirm_save_chart_restart_review(
    db_session, request_scope, monkeypatch, tmp_path,
):
    now = datetime.now(UTC)
    settings = Settings(
        model_provider="ollama", news_provider="forex-factory", broker_provider="none",
        resource_aware_model_routing=False,
    )
    policy = PolicyEngine.load()
    class SyntheticBroker:
        name = "synthetic"
        closed = False

        async def account(self):
            return SimpleNamespace(
                currency="USD", balance=Decimal("10000"), equity=Decimal("10000"),
                margin_used=Decimal("0"), margin_available=Decimal("10000"),
                market_time=now, retrieved_at=now, source="synthetic",
            )

        async def positions(self):
            return ()

        async def latest_quote(self, instrument):
            raise TimeoutError("synthetic quote outage")

        async def candles(self, instrument, timeframe, *, count):
            raise TimeoutError("synthetic candle outage")

        async def aclose(self):
            self.closed = True

    broker = SyntheticBroker()
    snapshot = asyncio.run(collect_and_close_broker_trade_context(
        broker, instrument="XAU_USD", timeframes=("H4", "M5"), candle_count=20,
    ))
    assert broker.closed
    assert snapshot["account"]["equity"] == Decimal("10000")
    assert snapshot["quote"] is None
    assert {item["read"] for item in snapshot["missing"]} == {
        "quote", "candles:H4", "candles:M5",
    }
    conversation = create_conversation(db_session, title="Synthetic journey", scope=request_scope)
    store_calendar_events(db_session, [CalendarEvent(
        external_id="synthetic-journey", scheduled_at=now, timing_estimated=False,
        country="United States", currency="USD", category=None,
        title="SYNTHETIC TEST EVENT", importance=3, actual=None, forecast=None,
        previous=None, source_updated_at=None, source_url=None, retrieved_at=now,
        source="forex-factory",
    )])
    # Exercise retained-news fallback without any live feed/network dependency.
    monkeypatch.setattr(
        "app.services.agent.create_news_connector",
        Mock(side_effect=RuntimeError("synthetic provider outage")),
    )
    plan_args = dict(
        instrument="XAU_USD", venue="Synthetic", direction="long", setup_name="workflow-test",
        context_timeframe="H4", trigger_timeframe="M5", entry="2000", stop="1990",
        target="2020", account_equity="10000", risk_percent="0.5", value_per_price_unit="1",
        thesis="Synthetic workflow fixture, not a trading recommendation",
        invalidation="Synthetic stop", observations=["Synthetic example"], interpretations=[],
    )
    stage = "prepare"

    class ScriptedProvider:
        name = "ollama"
        model = "test-model"

        def complete(self, *, execute_tool, **kwargs):
            if stage == "prepare":
                news = json.loads(execute_tool("get_economic_calendar", {
                    "start": now.date().isoformat(), "end": now.date().isoformat(),
                    "countries": ["United States"], "minimum_importance": 2,
                }))
                assert "SYNTHETIC TEST EVENT" in json.dumps(news)
                risk = json.loads(execute_tool("calculate_position_size", {
                    key: plan_args[key] for key in (
                        "account_equity", "risk_percent", "entry", "stop", "target",
                        "value_per_price_unit",
                    )
                }))["result"]
                assert Decimal(risk["risk_amount"]) == Decimal("50")
                assert Decimal(risk["quantity"]) == Decimal("5")
                with pytest.raises(PolicyViolation, match="declined"):
                    execute_tool("create_trade_plan", plan_args)
                return "Synthetic plan ready for confirmation; no order submitted."
            if stage == "save":
                execute_tool("create_trade_plan", plan_args)
                return "Saved synthetic plan."
            plans = json.loads(execute_tool("list_trade_plans", {"limit": 10}))
            content = plans["result"]["content"]
            assert len(content) == 1
            assert content[0]["thesis"] == plan_args["thesis"]
            assert Decimal(content[0]["quantity"]) == Decimal("5")
            return "One saved synthetic plan, not an executed broker trade."

    provider = ScriptedProvider()
    confirmation = Mock(return_value=False)
    def new_agent():
        return TradingAgent(
            settings=settings, db=db_session, engine=db_session.get_bind(),
            policy=policy, scope=request_scope, provider=provider,
            confirm_mutation=confirmation,
        )
    agent = new_agent()
    agent.respond("Show today's news and size a hypothetical plan",
                  conversation_session_id=conversation.id)
    assert db_session.scalar(select(TradePlan).where(
        TradePlan.account_id == request_scope.account_id,
    )) is None
    confirmation.assert_called_once()
    confirmation.return_value = True
    stage = "save"
    agent.respond("Save the exact synthetic plan", conversation_session_id=conversation.id)
    plan = db_session.scalar(select(TradePlan).where(
        TradePlan.account_id == request_scope.account_id,
    ))
    analysis = ChartAnalysis(
        observed_metadata={key: None for key in ChartObservedMetadata.model_fields},
        visible_facts=["Synthetic chart fixture"],
        unreadable_or_missing=[], context_hypotheses=["Test hypothesis only"],
        trigger_hypotheses=[], playbook_checks=[], risk_questions=[], management_questions=[],
        disclaimer="Synthetic fixture",
    )
    evidence, _ = record_chart_analysis(
        db_session, scope=request_scope, image_bytes=b"synthetic-image-fixture",
        content_type="image/png", evidence_directory=tmp_path, analysis=analysis,
        provider=SimpleNamespace(name="scripted", model="test"), policy_hash=policy.content_hash,
        prompt="Synthetic chart", source="synthetic-test", market_time=now,
        instrument="XAU_USD", venue="Synthetic", timeframe="H4", trade_plan_id=plan.id,
        evidence_stage="before_entry",
    )
    db_session.expire_all()  # Reload persisted records, not in-memory model history.
    context = stored_trade_context(db_session, scope=request_scope, instrument="gold")
    assert context["active_plan"]["reference"] == plan.reference
    assert any(row["reference"] == f"evidence:{evidence.id}" for row in context["linked_charts"])
    stage = "review"
    reviewed = new_agent().respond("List my plans", conversation_session_id=conversation.id)
    assert "not an executed broker trade" in reviewed

