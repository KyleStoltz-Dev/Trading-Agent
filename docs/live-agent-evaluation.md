# Everyday assistant evaluation

This is separate from algorithm research and backtesting. It checks whether a real
local model uses existing application tools and persisted evidence appropriately.

## Scope

`tests/test_live_agent_workflows.py` is opt-in. It uses the real Ollama adapter,
TradingAgent, policy hooks, deterministic calculator, and PostgreSQL services.
News and journal records are synthetic. News refresh is deliberately unavailable;
broker credentials are absent. No orders can be placed. Chart pixels are generated
test fixtures, not a user's chart or a test of discretionary pattern recognition.

The save and image cases simulate confirmation only inside the isolated test.
Production confirmation and policy checks remain unchanged. A new request with no
conversation history tests retrieval from persistence rather than model recall.

Cases cover:

- Today's calendar using retained evidence during a feed outage.
- General trade review with a saved plan and an empty broker ledger.
- A pre-session brief grounded in saved plans and available economic events.
- Hypothetical sizing through the deterministic calculator.
- A quote request when no broker is connected.
- Saving a plan and finding it in a subsequent request.
- Real image analysis and evidence persistence for an unlabeled synthetic chart.

## Running

Use a dedicated disposable PostgreSQL database: host `127.0.0.1`, port `55447`,
database `trading_agent_test`. Never point this at a user's database. The fixture
checks the target before requesting database fixtures. Local `qwen3.5:9b` must
already be installed and Ollama running.

```sh
RUN_LIVE_AGENT_TESTS=1 DATABASE_URL=postgresql+psycopg://trading@127.0.0.1:55447/trading_agent_test MODEL_PROVIDER=ollama DATABASE_AUTO_MIGRATE=false python -m pytest -q -s tests/test_live_agent_workflows.py
```

Run these separately from the ordinary regression suite: database migrations in
other tests can wait on the live evaluation's transaction. Normal test runs skip
these cases and do not invoke a real model.

## Interpreting results

Inspect both tool traces and final answers. A tool-selection assertion is not proof
that every sentence is accurate. In particular, check missing actual releases,
synthetic versus executed trades, percentages, and whether the answer asks for
information already available. Local models can vary between runs.

This does not verify live broker/feed availability, terminal clipboard behavior,
dashboard/voice parity, process restart, cancellation, or strategy profitability.

## December 17, 2026 findings

Real `qwen3.5:9b` runs reproduced date-format retry loops, journal records being
overlooked after an empty broker ledger, malformed optional save fields, incorrect
numeric narration after a correct calculator result, and slow image generation.
The fixes clarify existing tool contracts, resolve today-only requests on the host,
preserve unknown positions as unknown, and render simple sizing from calculator facts.
US/USA calendar aliases now match United States/USD. Image generation has a bounded
budget and one bounded retry for malformed output. No algorithm code was changed.

News, journal retrieval, sizing, missing-broker handling, save/retrieve, image
persistence, and the pre-session brief each passed their current real-model checks
after fixes in separate runs. This is not
a claim of one uninterrupted seven-case pass or repeatable semantic perfection.

**Pre-session narration is not production-qualified.** Even with correct evidence, the local
model sometimes labels planned units as broker-reported, calls a missing past actual
value unreleased, or uses a plan's UTC date in its heading. The live brief test rejects
the first two errors; the host now dates the heading. The latest brief passed these
gates but still described a same-day saved plan as "yesterday evening". A prior image
run also invented borders; a later stricter image
run passed. Repeated factuality evaluation remains necessary before claiming readiness.

The ordinary regression suite passed 998 tests with the seven opt-in model cases
skipped and one existing Starlette deprecation warning. Quality/security lint passed.
