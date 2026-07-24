# MCP Financial Tools Specification

## Purpose

Expose a single in-process MCP server with financial tools for quotes, indicators, portfolio queries, concentration, alerts, thesis, and comparison operations.

## Requirements

### Requirement: Tool Registry

The system MUST expose at least the following tools: `get_quote`, `calculate_indicators`, `get_portfolio`, `calculate_portfolio_allocation`, `analyze_concentration`, `create_alert`, `create_thesis`, `compare_instruments`.

#### Scenario: List tools

- GIVEN a connected MCP client
- WHEN it requests the tool list
- THEN all eight tools are returned with names, descriptions, and JSON schemas

### Requirement: Input Validation

The system MUST validate every tool argument and reject malformed calls with a structured error.

#### Scenario: Invalid ticker

- GIVEN a call to `get_quote` with empty ticker
- WHEN validation runs
- THEN the tool returns `{"ok": false, "error": "ticker is required"}`

### Requirement: Quote Tool

The system MUST return the latest available price for a U.S. underlying ticker.

#### Scenario: Get META quote

- GIVEN `get_quote(ticker="META")`
- WHEN the tool executes
- THEN it returns price, currency, and last-update timestamp
- AND it reads from cache first if available and fresh

### Requirement: Indicator Tool

The system MUST calculate EMA 20/50/200, RSI 14, MACD, ATR, and volume for a ticker and timeframe.

#### Scenario: Daily indicators

- GIVEN `calculate_indicators(ticker="META", timeframe="1d")`
- WHEN the tool executes
- THEN it returns indicator values and the calculation date

### Requirement: Portfolio Tools

The system MUST read uploaded portfolio data, calculate allocation, and analyze concentration.

#### Scenario: Portfolio allocation

- GIVEN an uploaded Bullmarket Excel parsed into SQLite
- WHEN `calculate_portfolio_allocation()` is called
- THEN it returns percentage allocation by ticker and asset class

#### Scenario: Concentration analysis

- GIVEN portfolio data
- WHEN `analyze_concentration()` is called
- THEN it returns top-5 concentrations and a flag if any single position exceeds 20%

### Requirement: Alert Tool

The system MUST create a price alert with condition and target price.

#### Scenario: Create alert

- GIVEN `create_alert(ticker="SPY", condition=">", target=500)`
- WHEN the tool executes
- THEN the alert is stored in SQLite and a confirmation is returned

### Requirement: Thesis Tool

The system MUST create an investment thesis record.

#### Scenario: Create thesis

- GIVEN `create_thesis(ticker="META", prediction="bullish", target_price=500, rationale="...")`
- WHEN the tool executes
- THEN the thesis is stored with status `open`

### Requirement: Comparison Tool

The system MUST compare two instruments using available data.

#### Scenario: Compare instruments

- GIVEN `compare_instruments(ticker_a="GGAL", ticker_b="BBAR")`
- WHEN the tool executes
- THEN it returns a structured side-by-side comparison

### Requirement: RBAC Contract

The system SHOULD demonstrate RBAC by requiring a `user_id` parameter and validating single-user demo scope.

#### Scenario: Single-user validation

- GIVEN any tool call
- WHEN the `user_id` is missing or not "demo"
- THEN the tool returns `{"ok": false, "error": "unauthorized user_id"}`

## Risk Mitigation

| Risk | Mitigation |
|------|------------|
| yfinance rate limits | SQLite cache with configurable TTL; fallback to stale cached data |
| Invalid market data | Validate price non-null and within reasonable bounds before returning |
| Tool misuse | Strict JSON schemas; input validation; RBAC demo guard |

## Token Control

- Tool outputs are bounded: quote returns ≤ 200 tokens, indicator payload ≤ 500 tokens.
- Large portfolio outputs are paginated or summarized.

## Out of Scope

- Real-time Argentine price feeds.
- Order execution.
- Production multi-user RBAC (demo scope only).

## Dependencies

- `portfolio-analysis` for uploaded portfolio state.
- `price-alerts` and `investment-thesis` for persistence schemas.
- `observability` for tool invocation traces.
