# Observability Specification

## Purpose

Instrument the system with LangSmith traces and a local audit log so every agent run, tool call, and failure is observable.

## Requirements

### Requirement: LangSmith Tracing

The system MUST send LangSmith traces for every LangChain/LangGraph invocation.

#### Scenario: Trace chat invocation

- GIVEN a user sends a message
- WHEN the agent graph runs
- THEN a LangSmith trace is created with run_id, project_name, and metadata

#### Scenario: Trace tool calls

- GIVEN an MCP tool is invoked
- WHEN it executes
- THEN the invocation appears as a nested span in the LangSmith trace

### Requirement: Local Audit Log

The system MUST write a local audit log of LangGraph node transitions.

#### Scenario: Log graph transitions

- GIVEN the graph transitions from `router` to `retrieve`
- WHEN the transition occurs
- THEN a JSON line is appended with node_name, timestamp, run_id, and state snapshot keys

#### Scenario: Audit log rotation

- GIVEN the audit log reaches `AUDIT_LOG_MAX_BYTES`
- WHEN rotation policy runs
- THEN the log is rotated and old files are retained up to `AUDIT_LOG_BACKUP_COUNT`

### Requirement: Metrics Definition

The system MUST define and expose key metrics: latency, error rate, hallucination flag rate, cost per run, and retrieval score.

#### Scenario: Emit latency metric

- GIVEN a chat request completes
- WHEN metrics are flushed
- THEN total request latency is recorded in seconds

#### Scenario: Emit hallucination flag

- GIVEN the evidence gate rejects an answer
- WHEN metrics are flushed
- THEN `hallucination_flag_count` is incremented

### Requirement: Cost Tracking

The system SHOULD estimate cost per run based on token usage and model.

#### Scenario: Track cost

- GIVEN an LLM call uses 500 tokens with Gemini
- WHEN the run ends
- THEN estimated cost is attached to the trace metadata

### Requirement: Health Endpoint

The system MUST expose a `/health` endpoint for deployment probes.

#### Scenario: Probe health

- GIVEN the service is running
- WHEN `/health` is called
- THEN it returns `{"status": "ok"}`

## Risk Mitigation

| Risk | Mitigation |
|------|------------|
| LangSmith quota exhaustion | Local audit log is the primary forensic source; LangSmith is best-effort |
| Sensitive data in traces | Exclude full portfolio values and PII from trace metadata |
| Audit log growth | Rotation policy and size limits |

## Token Control

- Trace payloads exclude large retrieved context; only chunk metadata is logged.
- Audit log state snapshots exclude full message history.

## Out of Scope

- Arize Phoenix integration.
- Real-time alerting dashboards.
- LLM-as-Judge evaluation harness.

## Dependencies

- All other capabilities produce traces and audit events.
- `deployment` exposes `/health` endpoint.
