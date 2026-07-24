# Investment Thesis Specification

## Purpose

Allow users to create, close, and compare predicted versus actual outcomes of investment theses.

## Requirements

### Requirement: Thesis Creation

The system MUST create a thesis with ticker, prediction direction, target price, rationale, and status `open`.

#### Scenario: Create thesis

- GIVEN the message "Creo una tesis: META va a subir a 600 en 3 meses por crecimiento de ads"
- WHEN the agent parses the intent
- THEN it calls `create_thesis(ticker="META", prediction="bullish", target_price=600, rationale="...")`
- AND confirms the thesis with an ID

#### Scenario: Reject thesis without ticker

- GIVEN the message "Creo una tesis"
- WHEN parsing runs
- THEN the agent asks "¿Para qué ticker querés crear la tesis?"

### Requirement: Thesis Storage

The system MUST persist theses in SQLite with fields: id, ticker, prediction, target_price, rationale, status, created_at, closed_at, actual_price.

#### Scenario: Store thesis

- GIVEN a valid thesis creation request
- WHEN the tool executes
- THEN the thesis is inserted with status `open`

### Requirement: Thesis Closure

The system MUST allow closing a thesis with an actual price and outcome.

#### Scenario: Close thesis

- GIVEN an open thesis for META
- WHEN the user says "Cerrar tesis 1 con precio actual 580"
- THEN the thesis status changes to `closed`
- AND `actual_price` is recorded

### Requirement: Outcome Comparison

The system MUST compare predicted and actual outcomes when a thesis is closed.

#### Scenario: Compare outcome

- GIVEN a closed thesis with target 600, prediction bullish, and actual 580
- WHEN comparison runs
- THEN the system reports "Predicción: alcista a 600. Precio real: 580. Resultado: no alcanzó el objetivo."
- AND frames it as educational reflection, not financial advice

### Requirement: List Open Theses

The system SHOULD list open theses when requested.

#### Scenario: List theses

- GIVEN the message "Mostrá mis tesis abiertas"
- WHEN the tool executes
- THEN it returns all theses with status `open`

## Risk Mitigation

| Risk | Mitigation |
|------|------------|
| Misinterpreted as advice | Every comparison includes educational disclaimer and "no es recomendación" label |
| Data entry errors | Validate actual_price is numeric and positive |
| Overwriting closed theses | Reject closure of already-closed thesis with error |

## Token Control

- Thesis list summaries are capped to `MAX_THESIS_SUMMARY_TOKENS`.
- Rationale is truncated to `MAX_RATIONALE_TOKENS` if too long.

## Out of Scope

- Performance metrics or annualized returns.
- Automated thesis closure.
- Multi-user thesis isolation (demo scope).

## Dependencies

- `mcp-financial-tools` for `create_thesis` and quote lookup.
- `cyclic-agent` for intent parsing.
