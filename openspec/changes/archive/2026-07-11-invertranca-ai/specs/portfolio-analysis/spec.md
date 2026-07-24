# Portfolio Analysis Specification

## Purpose

Allow users to upload a Bullmarket Excel or CSV portfolio export, parse it into SQLite, calculate allocation and concentration, and silently omit unsupported instruments.

## Requirements

### Requirement: File Upload

The system MUST accept `.xlsx` and `.csv` portfolio files.

#### Scenario: Upload Bullmarket Excel

- GIVEN a Bullmarket Excel export
- WHEN the user uploads it via Chainlit or API
- THEN the file is accepted and a parsing job starts

#### Scenario: Reject unsupported file type

- GIVEN a `.pdf` file
- WHEN the user uploads it as a portfolio
- THEN the system returns "Solo acepto archivos Excel o CSV."

### Requirement: Schema Validation

The system MUST validate that the file contains required columns and report missing ones.

#### Scenario: Missing required column

- GIVEN a CSV without the `Especie` column
- WHEN validation runs
- THEN the system returns a structured error listing missing columns

#### Scenario: Accept CSV fallback

- GIVEN a CSV with the required columns
- WHEN parsing runs
- THEN the CSV is accepted and normalized to the SQLite schema

### Requirement: Instrument Normalization

The system MUST map uploaded rows to a canonical SQLite schema using `Decimal` for monetary values.

#### Scenario: Parse 269 operations

- GIVEN the canonical Bullmarket Excel with 269 operations
- WHEN the importer runs
- THEN all rows are inserted into `operaciones` with `Decimal` quantities and amounts

### Requirement: Unsupported Instrument Omission

The system MUST silently omit instruments not in the supported instrument dictionary and report the count.

#### Scenario: Omit unsupported instruments

- GIVEN a portfolio containing CEDEARs, bonds, and an unknown ADR
- WHEN allocation is calculated
- THEN the unknown ADR is excluded from allocation
- AND the response includes "1 instrumento omitido"

### Requirement: Allocation

The system MUST calculate percentage allocation by ticker and asset class.

#### Scenario: Allocation by asset class

- GIVEN a parsed portfolio
- WHEN `calculate_portfolio_allocation()` runs
- THEN it returns percentages for equities, bonds, cash, and other categories

### Requirement: Concentration

The system MUST detect concentration risk and flag positions above a threshold.

#### Scenario: High concentration

- GIVEN a portfolio where META represents 35% of value
- WHEN concentration analysis runs
- THEN the system flags META as concentrated
- AND suggests reviewing diversification in educational terms

## Risk Mitigation

| Risk | Mitigation |
|------|------------|
| Excel format changes | Schema validator with explicit missing-column error; CSV fallback |
| Float precision for money | Use Python `Decimal`; SQLite `DECIMAL` affinity |
| Unsupported instruments | Silent omission with count; never crash on unknown rows |

## Token Control

- Portfolio summaries sent to LLM are capped at `MAX_PORTfolio_SUMMARY_TOKENS`.
- Allocation tables are truncated to top-N positions before generation.

## Out of Scope

- Multi-currency consolidation.
- Realized P&L calculation.
- Historical portfolio snapshots.

## Dependencies

- `mcp-financial-tools` exposes portfolio queries to the agent.
- `rag-pipeline` provides educational context for allocation/concentration concepts.
