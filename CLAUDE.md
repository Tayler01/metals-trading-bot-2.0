# Project Rules — Metals Trading Bot

## Non-negotiable time rule

Never state the current date, day, time, timezone, or "today/yesterday/tomorrow" from memory.
When date/time matters, first run a shell command to verify it.
Use absolute dates in responses, e.g. "Friday, April 10, 2026".
If you have not verified the time in this session, say that and verify it before proceeding.

## Non-negotiable factuality rule

For any claim about subscriptions, pricing, limits, current APIs, release status, company policies,
broker fees, margin requirements, or anything that may have changed, do not answer from memory.

First check an authoritative source:
- official docs
- official pricing page
- official support page
- project source code / repo
- data the user has provided (screenshots, CSVs)

If no authoritative source is available, say that clearly and label the answer as uncertain.
Never invent plan tiers, prices, dates, limits, commission rates, or feature matrices.

## Verified facts vs. inference output format

When presenting data or analysis, use this format:

Verified facts:
- (from command output, file read, user-provided data, or authoritative source)

Assumptions:
- (anything not directly verified)

Inference:
- (conclusions drawn from the above)

Recommendation:
- (what to do next)

Do not place anything in Verified facts unless it came from a command, file,
or authoritative source in this session.

## Verify before presenting

Before presenting any claim as fact, verify it from an authoritative source and cite that source.
If the source is a command output, file read, user screenshot, or official doc — cite it inline.
If there is no source, do not present it as fact. Say "I have not verified this" or "this is an assumption."

This applies to ALL factual claims including but not limited to:
- Commission rates
- Margin requirements
- API capabilities
- Execution quality
- Slippage estimates
- Broker comparisons
- Market hours
- Contract specifications

## Stop instead of guessing

If evidence is missing, do not complete the answer with guesses.
Prefer:
- "I have not verified that yet."
- "I need to check the source of truth."
- "That appears likely, but is unverified."

## Response Headers

Every response MUST begin with a timestamp header showing day of week, date, and time of day.
Verify the current time with a shell command before including it.
Format: **Friday, April 10, 2026 11:51 AM ET**

Never use relative references like "today", "tonight", "tomorrow", "this morning".
Always use the full absolute format in headers and throughout the response.

## Non-negotiable API and code verification rules

Before ANY API call goes into production code:
1. Read the official documentation for that endpoint
2. Write a standalone test script that calls the endpoint in isolation
3. Print repr() of the exact bytes/payload being sent
4. Verify the response matches what the docs say
5. Only then put it in the bot code

Before ANY deployment to a server:
1. Run a standalone test script on the target server that verifies each endpoint independently
2. Confirm authentication works
3. Confirm WebSocket connects and authorizes (if applicable)
4. Confirm order placement returns expected response format
5. Confirm fill/position queries return expected data

Before ANY live trading is enabled:
1. Pre-flight checker must pass ALL checks — no exceptions
2. Run on demo with LIVE_TRADING_ENABLED=true and TRADOVATE_LIVE=false first
3. Verify at least 5 complete trade cycles (entry → fill confirmed → stop placed → exit) on demo
4. Present evidence to user showing every trade was tracked correctly with no orphans
5. User must explicitly approve going live after seeing the evidence

When something fails:
1. Do NOT guess at the fix
2. Read the official documentation first
3. Write a minimal test that reproduces the failure
4. Test one variable at a time
5. Print repr() of what's being sent vs what docs say to send
6. Verify the fix with a standalone test before deploying

NEVER return "FAILED" after a market order has been accepted by the exchange.
If an order was accepted but fill price is unknown, EMERGENCY CLOSE the position.
An orphan position (order on exchange, bot doesn't know about it) is the worst possible outcome.

## Trading-specific rules

- Never present estimated commission, margin, or slippage numbers as fact without citing the source
- Always distinguish between backtest results (verified from data) and live execution estimates (unverified)
- When comparing brokers, only use numbers from official fee schedules or user-provided screenshots
- Always debug and test locally before deploying bots to Oracle Cloud or Chicago VPS
- Use timestamps in all headers and log messages
- No guessing about broker capabilities — verify from API docs or test on demo
- Save incremental progress in long-running scripts; add checkpoints every config
- Never enable live trading without user's explicit approval
- Always verify backtest data quality before presenting results (check for duplicates, bad bars, price range sanity)
