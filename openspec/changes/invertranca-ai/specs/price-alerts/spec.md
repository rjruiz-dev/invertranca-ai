# Price Alerts Specification

## Purpose

Allow users to create price alerts, store them in SQLite, evaluate them on demand, and display their status in a sidebar.

## Requirements

### Requirement: Alert Creation

The system MUST create an alert with ticker, condition, target price, and status.

#### Scenario: Create a price alert

- GIVEN the message "Avisame si SPY supera los 500"
- WHEN the agent parses the intent
- THEN it calls `create_alert(ticker="SPY", condition=">", target=500)`
- AND confirms "Alerta creada: SPY > 500"

#### Scenario: Reject invalid condition

- GIVEN the message "Avisame si SPY salta 500"
- WHEN parsing runs
- THEN the system asks "¿Querés que te avise cuando SPY sea mayor o menor a 500?"

### Requirement: Alert Storage

The system MUST persist alerts in SQLite with fields: id, ticker, condition, target, status, created_at.

#### Scenario: Store alert

- GIVEN a valid alert creation request
- WHEN the tool executes
- THEN the alert is inserted into `alerts` table with status `active`

### Requirement: On-Demand Evaluation

The system MUST evaluate all active alerts when explicitly requested.

#### Scenario: Evaluate alerts

- GIVEN the message "revisá mis alertas"
- WHEN evaluation runs
- THEN each active alert is checked against the latest cached quote
- AND triggered alerts are returned with current price

### Requirement: Triggered Alert Handling

The system MUST mark triggered alerts and include them in the response.

#### Scenario: Alert triggers

- GIVEN an active alert SPY > 500 and current price 505
- WHEN evaluation runs
- THEN the alert is marked `triggered`
- AND the response shows "SPY superó 500: precio actual 505"

### Requirement: Sidebar Display

The system MUST display active alerts in the Chainlit sidebar.

#### Scenario: Sidebar lists alerts

- GIVEN the user opens the sidebar
- WHEN the alerts panel loads
- THEN it shows all active alerts with ticker, condition, target, and creation date

## Risk Mitigation

| Risk | Mitigation |
|------|------------|
| yfinance rate limits during eval | Use cached quotes; evaluate on demand only; no scheduler |
| Stale prices | Show last-update timestamp next to each alert status |
| Alert spam | Single evaluation per user request; no automated notifications |

## Token Control

- Alert list payload is bounded to active alerts only.
- Evaluation results are summarized to `MAX_ALERT_SUMMARY_TOKENS`.

## Out of Scope

- Automated scheduler or background worker.
- Push notifications or email.
- Alert history beyond triggered status.

## Dependencies

- `mcp-financial-tools` for `create_alert` and quote lookup.
- `cyclic-agent` for intent parsing and follow-up.
