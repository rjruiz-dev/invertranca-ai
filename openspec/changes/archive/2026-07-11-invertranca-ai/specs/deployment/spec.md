# Deployment Specification

## Purpose

Package InverTranca AI for local development with Docker Compose and provide minimal Kubernetes manifests for demonstration.

## Requirements

### Requirement: Docker Compose Local Run

The system MUST run locally with `docker compose up`.

#### Scenario: Start all services

- GIVEN `docker compose up` is executed
- WHEN services start
- THEN FastAPI, Chainlit, ChromaDB, and SQLite volume are available
- AND `/health` returns ok

#### Scenario: Environment injection

- GIVEN a `.env` file with API keys
- WHEN containers start
- THEN environment variables are available to the application
- AND missing required variables log a clear error and exit

### Requirement: Container Images

The system MUST provide Dockerfiles for the agent/API service and optionally the MCP server.

#### Scenario: Build API image

- GIVEN the repository root
- WHEN `docker build -f deployment/docker/Dockerfile.api .` runs
- THEN the image builds successfully

### Requirement: Kubernetes Manifests

The system MUST provide Kubernetes manifests for namespace, deployment, service, and configmap.

#### Scenario: Apply K8s manifests

- GIVEN a Kubernetes cluster
- WHEN `kubectl apply -f deployment/kubernetes/` runs
- THEN the agent service is deployed
- AND documentation explains that secrets are not automated

### Requirement: Service Health

The system MUST expose `/health` from FastAPI for compose and K8s health checks.

#### Scenario: Compose health check

- GIVEN docker compose is running
- WHEN the FastAPI health check runs
- THEN it passes if ChromaDB and SQLite are reachable

### Requirement: Documentation

The system MUST include deployment instructions in `deployment/README.md`.

#### Scenario: Follow deploy docs

- GIVEN a fresh clone
- WHEN the user follows `deployment/README.md`
- THEN they can run `docker compose up` without additional reverse engineering

## Risk Mitigation

| Risk | Mitigation |
|------|------------|
| Evaluator machine complexity | Primary path is `docker compose up`; K8s is documented optional |
| Missing secrets | Clear `.env.example` and startup validation with explicit error messages |
| Service startup order | Compose `depends_on` with health checks |

## Token Control

- Container resource limits are configured in Compose and K8s to prevent runaway LLM costs.
- `MAX_TOKENS` and related env vars are documented in `.env.example`.

## Out of Scope

- Production TLS/ingress automation.
- Production secret management (Vault, Sealed Secrets).
- CI/CD pipelines.
- Multi-user auth or horizontal scaling beyond demo manifests.

## Dependencies

- All other capabilities must be containerizable.
- `observability` provides `/health` semantics.
