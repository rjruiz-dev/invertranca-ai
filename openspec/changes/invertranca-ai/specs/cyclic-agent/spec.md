# Cyclic Agent Specification

## Purpose

Orchestrate user requests through a LangGraph state machine that routes intent, asks for missing data, calls tools, validates evidence, and caps retries.

## Requirements

### Requirement: Intent Routing

The system MUST classify each user message into one of the intent categories: educative, portfolio, ticker, alert, thesis, or comparison.

#### Scenario: Route educative question

- GIVEN the message "¿Qué es una caución?"
- WHEN the router runs
- THEN the intent is classified as `educative`
- AND the graph transitions to the RAG retrieval node

#### Scenario: Route portfolio analysis

- GIVEN the message "Analizá mi portfolio"
- WHEN the router runs
- THEN the intent is classified as `portfolio`
- AND the graph requires an uploaded portfolio in state

### Requirement: Missing-Data Follow-Up

The system MUST ask the user for missing required data before calling tools.

#### Scenario: Missing ticker

- GIVEN the intent is `ticker`
- WHEN no ticker is present in state or message
- THEN the agent asks "¿Qué ticker querés analizar?"
- AND waits for user reply before proceeding

#### Scenario: Missing timeframe

- GIVEN the intent is `ticker` and a ticker exists
- WHEN no timeframe is specified
- THEN the agent SHOULD default to daily and ask for confirmation

### Requirement: Tool Orchestration

The system MUST invoke the correct MCP tools based on intent and available data.

#### Scenario: Call quote tool

- GIVEN the intent is `ticker` for META
- WHEN the graph reaches the tool node
- THEN it calls `get_quote(ticker="META")` and stores the result in state

### Requirement: Evidence Gate

The system MUST validate that generated answers cite evidence or explicitly state "no evidence".

#### Scenario: Pass evidence check

- GIVEN an answer with citations matching retrieved chunks
- WHEN the evidence validator runs
- THEN the graph transitions to the response node

#### Scenario: Fail evidence check

- GIVEN an answer without citations
- WHEN the evidence validator runs
- THEN the graph retries generation at most 2 times
- AND after 2 failures returns "No encontré evidencia en el material del curso para responder eso."

### Requirement: Retry Cap

The system MUST terminate after at most 2 retries in any cyclic loop.

#### Scenario: Retry limit reached

- GIVEN a tool call fails twice
- WHEN the retry cap is reached
- THEN the agent returns a graceful fallback message
- AND logs the failure for observability

### Requirement: Conversation History Cap

The system MUST keep only the last `MAX_HISTORY_MESSAGES` messages in the LLM prompt.

#### Scenario: Long conversation

- GIVEN a conversation with more than `MAX_HISTORY_MESSAGES` exchanges
- WHEN the prompt is built
- THEN only the most recent N messages are included, where N is env-configurable

## Risk Mitigation

| Risk | Mitigation |
|------|------------|
| Infinite loops | Hard retry cap of 2; evaluate node forces termination |
| Financial hallucinations | Evidence gate requires citations or "no evidence" statement |
| Tool-call failures | Retry with exponential backoff; fallback message after cap |
| Scope creep | Intent router rejects out-of-scope intents with explicit out-of-scope message |

## Token Control

- `MAX_HISTORY_MESSAGES` caps prompt history.
- Tool outputs are summarized before returning to LLM if they exceed `MAX_TOOL_OUTPUT_TOKENS`.
- Response length is guided by `MAX_RESPONSE_TOKENS`.

## Out of Scope

- Multi-turn planning beyond one follow-up question.
- Human-in-the-loop approval nodes.
- Dynamic tool discovery.

## Dependencies

- `rag-pipeline` for retrieval and citations.
- `mcp-financial-tools` for tool execution.
- `observability` for trace and audit logging.
