# Technical Scenarios Specification

## Purpose

Generate bullish, base, and bearish scenarios for CEDEAR tickers using technical indicators, with a draft-mode fallback before PDFs are ingested.

## Requirements

### Requirement: Supported Universe

The system MUST support scenario generation for a defined CEDEAR universe (e.g., GGAL, META, KO, TSLA).

#### Scenario: Request supported ticker

- GIVEN the message "Analizá META en diario"
- WHEN the agent routes to ticker analysis
- THEN META is recognized as supported

#### Scenario: Reject unsupported ticker

- GIVEN the message "Analizá XYZ"
- WHEN validation runs
- THEN the system responds "No tengo datos para XYZ. Tickers disponibles: ..."

### Requirement: Indicator Calculation

The system MUST calculate EMA 20/50/200, RSI 14, MACD, ATR, and volume for the requested timeframe.

#### Scenario: Daily indicators

- GIVEN ticker META and timeframe daily
- WHEN indicators are calculated
- THEN values are returned with their dates

### Requirement: Scenario Generation

The system MUST produce bullish, base, and bearish scenarios with levels, invalidation, and risk notes.

#### Scenario: Generate META scenarios

- GIVEN indicator values for META
- WHEN the scenario generator runs
- THEN it returns three scenarios with key levels and invalidation conditions
- AND each scenario is labelled as educational hypothesis, not recommendation

### Requirement: Methodology Fallback

The system MUST use a built-in methodology fallback when course PDFs are not yet ingested.

#### Scenario: Pre-ingestion analysis

- GIVEN no PDFs are indexed
- WHEN a ticker analysis is requested
- THEN the system generates scenarios using built-in indicator definitions
- AND labels the output "borrador / no verificado con material del curso"

### Requirement: Course PDF Integration

The system SHOULD enrich scenarios with course methodology when PDFs are available.

#### Scenario: Post-ingestion analysis

- GIVEN PDFs are indexed
- WHEN a ticker analysis is requested
- THEN the system retrieves methodology chunks from the RAG pipeline
- AND incorporates them into the scenario explanation

## Risk Mitigation

| Risk | Mitigation |
|------|------------|
| Financial hallucinations | Label all scenarios as hypotheses; include invalidation levels; evidence gate in cyclic agent |
| yfinance gaps | Validate returned bars; reject if insufficient data (minimum 200 daily bars) |
| Draft misinterpretation | Always show "borrador / no verificado" label pre-ingestion |

## Token Control

- Indicator payload is summarized to `MAX_INDICATOR_TOKENS` before LLM generation.
- Scenario outputs are capped at `MAX_RESPONSE_TOKENS`.

## Out of Scope

- Automated backtesting of scenarios.
- Real-time Argentine CEDEAR prices (yfinance U.S. underlyings only).
- Options or derivatives analysis.

## Dependencies

- `mcp-financial-tools` for `calculate_indicators` and `get_quote`.
- `rag-pipeline` for methodology retrieval.
- `cyclic-agent` for evidence validation and labelling.
