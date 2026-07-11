# Exploration: InverTranca AI

## One-paragraph summary

InverTranca AI is an educational, agentic analysis assistant for Argentine retail investors. It answers questions about investment instruments using the private course PDFs as the single source of truth, and optionally analyses a user portfolio (e.g. the Bullmarket Excel with 269 operations) and U.S.-listed CEDEAR tickers via market data tools. It does not execute orders, does not promise returns, and always returns traceable sources and dates. The goal of the 30-day MVP is to demonstrate all seven required layers of the AI Engineering course deliverable — retrieval, ranking, orchestration, cyclic agent, MCP adapters, observability, deployment — while remaining small enough to finish, test, and present.

---

## 1. What problem does InverTranca AI solve, and for whom?

### Target user

- **Primary persona**: Argentine retail investor with a Bullmarket/IOL account who is taking (or has taken) the InverTranca / AI Engineering investment course.
- **Skill level**: Intermediate — understands tickers, CEDEARs, bonds, cauciones, but struggles to connect theory, portfolio data, and current market context.
- **Context**: The user already has a real Excel export from Bullmarket with 269 operations. They want to ask questions in Spanish and get answers grounded in the course material, not generic internet advice.

### Jobs-to-be-done

| # | Job | Why it matters |
|---|-----|----------------|
| 1 | Explain an instrument or concept using only the course PDFs. | Avoids hallucinated or off-brand explanations. |
| 2 | Compare two instruments (e.g. ON vs. bono soberano). | Helps the user learn trade-offs with structured criteria. |
| 3 | Detect concentration and risk in a portfolio upload. | Connects theory to the user's real positions. |
| 4 | Analyse a CEDEAR ticker technically and generate scenarios. | Supports decision review without giving buy/sell signals. |
| 5 | Show which sources and dates were used for every answer. | Builds trust and satisfies the "traceable analysis" requirement. |

### What makes it different from a generic finance chatbot

- The RAG corpus is **private and controlled**: only the course PDFs.
- The portfolio layer is **personal**: it reads the user's own Excel/CSV.
- Market data is **explicitly labelled**: yfinance is only for U.S. underlyings of CEDEARs; Argentine prices are not the focus of the MVP.
- All conclusions are framed as **hypotheses and educational scenarios**, not recommendations.

---

## 2. Core functionalities for a 30-day MVP

The MVP must cover the seven required layers without over-scoping. The table below maps each required layer to a concrete, verifiable feature.

| Required layer | MVP feature | Acceptance shorthand |
|---|---|---|
| **1. Retrieval** | PDF ingestion + ChromaDB semantic search over course PDFs. | A question about "caución" returns chunks from the PDFs with source and page metadata. |
| **2. Ranking** | Cross-encoder re-ranking on retrieval candidates before generation. | The top-3 reranked chunks are shown to the user and used in the prompt. |
| **3. Orchestration** | LangChain chain that composes retrieval → ranking → prompt → LLM → response. | The chain runs end-to-end from a single input and returns answer + sources. |
| **4. Cyclic agent** | LangGraph state graph with intent router, missing-data check, tool execution, evidence validator, and retry limit. | The agent asks follow-up questions when data is missing and retries at most twice before answering or escalating. |
| **5. MCP adapters** | One in-process MCP server exposing tools: `get_quote`, `calculate_indicators`, `get_portfolio`, `calculate_portfolio_allocation`, `analyze_concentration`. | Each tool validates input, applies RBAC (single-user demo), and returns structured JSON. |
| **6. Observability** | LangSmith tracing on every chain/agent invocation plus local audit log of graph transitions. | Every run is visible in LangSmith; audit log contains node name, timestamp, and run id. |
| **7. Deployment** | Docker + docker-compose for local run; a minimal Kubernetes manifest set for the agent service. | `docker compose up` works; `kubectl apply -f k8s/` is provided and documented. |

### Must-have capabilities (Level 1)

1. Upload and index PDFs.
2. Chat with citations.
3. Intent router (educative / portfolio / ticker / macro).
4. Follow-up questions for missing data.
5. Evidence validation (answer must cite sources or say "no evidence").

### Differentiating capabilities (Level 2)

1. Portfolio upload (Excel/CSV) and concentration analysis.
2. Ticker analysis for a small universe of CEDEARs (e.g. GGAL, META, KO, TSLA).
3. Technical indicators: EMA 20/50/200, RSI 14, MACD, ATR, volume.
4. Simple price alerts stored in SQLite.
5. MCP server with at least five financial tools.

### Explicitly NOT in the MVP

- Multi-user auth or role-based access beyond a single demo user.
- Real-time Argentine market prices (use yfinance for U.S. underlyings only).
- Order execution of any kind.
- Advanced backtesting (only a simple rule demonstration if time permits).
- A custom Angular frontend — use Chainlit to protect schedule.

---

## 3. User flows and main interactions

### Flow A: Educative Q&A

```text
User: "¿Qué es una caución y para qué se utiliza?"
Agent: route(educative)
      → retrieve from PDFs
      → rerank
      → generate answer with citations
      → validate evidence
      → respond with sources
```

### Flow B: Portfolio analysis

```text
User uploads Bullmarket Excel
Agent: parse Excel → validate schema
      → route(portfolio)
      → tool: get_portfolio
      → tool: calculate_portfolio_allocation
      → tool: analyze_concentration
      → generate risk report
      → respond with tables + educational context
```

### Flow C: Ticker analysis

```text
User: "Analizá META en diario y generá escenarios"
Agent: route(ticker)
      → ask for timeframe if missing
      → tool: get_daily_prices(META)
      → tool: calculate_indicators(META, daily)
      → retrieve methodological context from PDFs
      → generate bullish/base/bearish scenarios
      → respond with levels, invalidation, risk notes
```

### Flow D: Create alert

```text
User: "Avisame si SPY supera los 500"
Agent: route(alert)
      → validate ticker and condition
      → store alert in SQLite
      → confirm creation and show condition
```

### Navigation concept

A Chainlit-based UI with a sidebar and a main chat:

- **Home / Chat**: main conversation, quick actions.
- **Portfolio**: upload panel + current positions + concentration cards.
- **Analyse asset**: ticker selector + timeframe + scenario output.
- **Alerts**: list of active alerts.
- **Sources**: browse indexed PDFs and last update date.

---

## 4. UI/UX recommendation: Chainlit

### Options evaluated

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **Chainlit** | Purpose-built for LLM apps; chat + file upload + sidebar out of the box; async native; fast to polish; integrates with LangChain/LangGraph callbacks. | Less layout control than a custom SPA; chart support via `cl.plotly` or simple HTML. | **Recommended** |
| **Streamlit** | Very fast to prototype; rich widgets; wide adoption in the course. | Rerun model complicates chat state and streaming; LangGraph streaming less natural than Chainlit. | Good fallback |
| **Gradio** | Extremely simple chat UI. | Too limited for multi-tab flows (portfolio, alerts, sources). | Reject |
| **Angular + FastAPI** | Full control and matches the original InverTranca stack. | Requires building a full SPA; exceeds 30-day budget and competes with AI layers. | Reject for MVP |
| **FastAPI-only / CLI** | Demonstrates API cleanly. | No visual demo; hurts presentation. | Reject for MVP |

### Why Chainlit wins for this project

1. **Time to polish**: the course demo can look professional in days, not weeks.
2. **Chat-first mental model**: every flow (portfolio, ticker, alerts) starts as a conversation, which is the right UX for an assistant.
3. **Native LangGraph support**: Chainlit exposes streaming, steps, and callbacks that show the agent reasoning — a strong differentiator for the evaluator.
4. **File upload**: portfolio Excel upload is a built-in element.
5. **Leaves FastAPI for API layer**: FastAPI can host the chain/agent as a backend service, and Chainlit consumes it, satisfying both API and UI requirements without building a frontend framework.

### Recommended UI stack

- **Frontend / UX**: Chainlit (`chainlit`)
- **Backend API**: FastAPI (`fastapi` + `uvicorn`) exposing `/chat`, `/portfolio`, `/ticker`, `/alerts` endpoints.
- **Agent orchestration**: LangGraph inside FastAPI, called by Chainlit via HTTP or shared package.
- **Charts**: Plotly via `cl.plotly` or lightweight Markdown tables for the MVP.

---

## 5. What can be reused from InverTranca (Laravel + Angular)

The original InverTranca repo (`/home/rjr/laboratorio/proyectos/InverTranca`) is a separate project and should not be integrated. However, it provides valuable reusable assets:

| Asset | How to reuse in InverTranca AI |
|---|---|
| **Data schema concepts** | The five core entities (`brokers`, `instrumentos`, `operaciones`, `tipos_cambio`, `indices_ipc`) map directly to SQLite tables in the Python repo. |
| **Decimal precision rule** | Replicate with Python `Decimal` or SQLite `DECIMAL` affinity; never use float for money. |
| **Excel field mapping** | The `fecha_liquidacion`, `comprobante_tipo`, `numero_comprobante` fields discovered in Fase 1 should be parsed in the portfolio importer. |
| **Domain glossary** | Instrument types (CEDEAR, bono, ON, caución, FCI) and Argentine market terms are documented in the skills and can seed system prompts. |
| **Sample data** | The 10-operation seeder in Laravel can be replicated as a Python fixture or seed CSV. |
| **Bullmarket Excel** | Use the real `Cuenta Corriente PESOS 18-04-26.xlsx` (269 operations) as the canonical portfolio upload test case. |

### What NOT to reuse

- No PHP/Laravel code migration.
- No Angular components or styling.
- No MySQL dependency in the Python repo (use SQLite for the MVP).
- No shared runtime or Docker network.

---

## 6. What is explicitly out of scope for 30 days?

To protect the schedule and the seven-layer demonstration, exclude the following:

| # | Out-of-scope item | Reason |
|---|---|---|
| 1 | Order execution (buy/sell) | Regulatory and safety risk; not educational. |
| 2 | Real-time Argentine price feeds | No free, reliable API for all instruments; yfinance covers U.S. underlyings only. |
| 3 | Multi-user authentication | Time-consuming; single-user demo is enough for the course. |
| 4 | Custom Angular frontend | Would consume >50% of the budget. Chainlit replaces it. |
| 5 | Full backtesting engine | A simple rule check is acceptable; `backtesting.py` integration is optional. |
| 6 | Automated alert execution | Alerts are stored and displayed; no scheduler triggers actions. |
| 7 | Production-grade RBAC | Single role; RBAC is shown only inside MCP tool contracts as a pedagogical pattern. |
| 8 | Arize Phoenix integration | LangSmith alone covers observability for the MVP. |
| 9 | Kubernetes production secrets / ingress | Provide manifests; TLS/secret management is documented but not automated. |
| 10 | LLM-as-Judge evaluation harness | Nice-to-have; can be added if time remains after the seven layers work. |

---

## 7. Main risks and tradeoffs

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| **LLM cost / quota** (Gemini free tier limits) | Medium | High | Provide Hugging Face fallback; cache embeddings; keep responses short. |
| **yfinance rate limits or data gaps** | Medium | Medium | Cache daily prices in SQLite; validate ticker before analysis; graceful fallback message. |
| **PDF quality / chunking hurts retrieval** | High | High | Use `RecursiveCharacterTextSplitter`; test with real course PDFs; add reranker. |
| **Portfolio Excel format changes** | Medium | High | Build a small schema validator that reports missing columns; accept CSV fallback. |
| **LangGraph loops or tool-call failures** | Medium | High | Cap retries at 2; add `evaluate` node that forces termination; log every transition. |
| **Scope creep toward a full trading platform** | High | High | Write the out-of-scope list in the proposal and reference it in every phase. |
| **Deployment complexity on evaluator machine** | Medium | Medium | Provide `docker compose up` as the primary path; K8s as documented optional path. |
| **Spanish financial terminology ambiguity** | Medium | Medium | Add a domain glossary system prompt; validate instrument names against known tickers. |

### Key tradeoffs

1. **Chainlit vs. Angular**: trade full layout control for delivery speed and built-in LLM UX.
2. **SQLite vs. PostgreSQL**: trade production robustness for simplicity and portability in a course demo.
3. **yfinance only vs. multi-source market data**: trade completeness for reliability and legal safety.
4. **Single-user vs. multi-user**: trade realism for scope control; RBAC is still demonstrated inside MCP tools.

---

## 8. Scope alternatives

### Alternative A — Minimal (defensive)

| Dimension | Content |
|---|---|
| **What** | PDF Q&A with citations + basic LangGraph router + 2 MCP tools (`get_quote`, `get_portfolio`) + Docker. |
| **Covers layers** | Retrieval, ranking, orchestration, agent, MCP, observability (audit log), deployment (docker-compose only). |
| **Pros** | Highest chance of finishing in 30 days; solid presentation; low risk. |
| **Cons** | Less differentiated; portfolio analysis is shallow; no K8s. |
| **Effort** | Low |
| **When to choose** | If the user has limited time or the course evaluator values completeness over flash. |

### Alternative B — Recommended (balanced)

| Dimension | Content |
|---|---|
| **What** | PDF Q&A + portfolio upload/concentration analysis + CEDEAR ticker analysis with indicators + 5 MCP tools + LangSmith + docker-compose + K8s manifests. |
| **Covers layers** | All seven layers with meaningful depth. |
| **Pros** | Demonstrates every required topic with a coherent product story; uses real Bullmarket data; visually compelling with Chainlit. |
| **Cons** | Requires disciplined scope control; still no Angular or order execution. |
| **Effort** | Medium |
| **When to choose** | Default choice for the 30-day final deliverable. |

### Alternative C — Ambitious (stretch)

| Dimension | Content |
|---|---|
| **What** | Everything in Recommended plus: simple backtesting rule demo, price alert scheduler, multi-format portfolio parser, LLM-as-Judge eval harness, Arize dashboard, CI/CD GitHub Actions. |
| **Covers layers** | All seven layers plus extras. |
| **Pros** | Strong portfolio piece; shows engineering maturity. |
| **Cons** | High risk of not finishing; extra features may distract from the required seven layers. |
| **Effort** | High |
| **When to choose** | Only if the user can dedicate full time and is willing to cut features during the project. |

---

## Recommendation

Adopt **Alternative B — Recommended** as the target scope. Use **Chainlit** for the UI, **FastAPI** for the API, and a **hybrid starting code base** that takes:

- the StateGraph and persistence from `modular-rag-vectorial`;
- the MCP server pattern and Streamlit/audit ideas from `ciudad-analitica` (adapted to Chainlit);
- the re-ranking concept from `VECTORIAL_PDFS` / `ciudad-analitica`;
- the data schema and domain terms from InverTranca Fase 1.

The next SDD phase should be **sdd-propose**, where the scope, problem statement, rollback plan, and delivery milestones are formalised.

---

## Sources consulted

- `/home/rjr/laboratorio/cursos/ai-engineering/semana-07-repositorio-produccion/instrucciones-entregable.md`
- `/home/rjr/laboratorio/cursos/ai-engineering/semana-07-repositorio-produccion/estructura-propuesta.md`
- `/home/rjr/laboratorio/cursos/ai-engineering/semana-07-repositorio-produccion/InverRAG_Copilot_Conversacion.md`
- `/home/rjr/laboratorio/proyectos/InverTranca/README.md`
- `/home/rjr/laboratorio/proyectos/InverTranca/docs/fase-0-informe.md`
- `/home/rjr/laboratorio/proyectos/InverTranca/docs/fase-1-informe.md`
- `/home/rjr/laboratorio/cursos/ai-engineering/semana-03-langgraph/ejercicios-practica/modular-rag-vectorial/`
- `/home/rjr/laboratorio/cursos/ai-engineering/semana-04-ecosistema-mcp/ejercicios-practica/ciudad-analitica/`
- `/home/rjr/laboratorio/proyectos/invertranca-ai/openspec/config.yaml`
