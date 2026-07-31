# Deploying InverTranca AI

This directory contains everything needed to run InverTranca AI locally with
Docker Compose and deploy it to Kubernetes for demonstration.

## Quick start — Docker Compose

You need Docker Desktop (or Docker Engine + Docker Compose v2) with WSL2 support.

```bash
# 1. Clone the repo and enter the project root
cd invertranca-ai

# 2. Copy and fill in your API keys
cp .env.example .env
# Edit .env — fill in at least OPENAI_API_KEY (OpenCode Go)

# 3. Start all services
docker compose up -d

# 4. Wait ~20 seconds, then check health
curl http://localhost:8000/health
# Expected: {"status":"ok","checks":{"sqlite":"ok","chromadb":"ok",...}}

# 5. Open the UI
# http://localhost:8501
```

### What each service does

| Service    | Port  | Purpose |
|------------|-------|---------|
| `api`      | 8000  | FastAPI backend: agent, tools, RAG, health checks |
| `ui`       | 8501  | Chainlit chat interface |
| `chromadb` | 8002  | Vector database for PDF search |
| `phoenix`  | 6006  | Arize Phoenix UI (in-process in the `api` container when `PHOENIX_ENABLED=true`) |

### Useful commands

```bash
# View logs
docker compose logs -f api

# Stop everything
docker compose down

# Rebuild after code changes
docker compose build --no-cache api
docker compose up -d

# Stop and remove volumes (resets database and vector store)
docker compose down -v
```

### Resource limits

Each service has CPU and memory limits configured to prevent runaway costs:

| Service    | CPU Limit | Memory Limit |
|------------|-----------|--------------|
| api        | 1.0       | 1 GB         |
| ui         | 0.5       | 512 MB       |
| chromadb   | 0.5       | 512 MB       |

---

## Kubernetes (educational / demo)

The manifests in `kubernetes/` are minimal and designed for a local cluster
(Kind, Minikube, or Docker Desktop with Kubernetes enabled). They are NOT
production-ready — TLS, ingress, and secrets management are out of scope.

### Prerequisites

- A running Kubernetes cluster (`kubectl cluster-info` succeeds)
- `kubectl` configured to point to your cluster

### Deploying

```bash
cd despliegue/kubernetes

# Create your secret file first — it is never versioned
cp secret.example.yaml secret.yaml
# Edit secret.yaml with your real API keys

# Validate the manifests against the cluster without applying anything
./deploy.sh --dry-run

# Deploy everything, in order, waiting for each dependency
./deploy.sh
```

`deploy.sh` applies the manifests in dependency order and waits for ChromaDB
to answer before starting the API — out of order, the API crash-loops until
someone restarts it by hand. It refuses to run if `secret.yaml` is missing,
which otherwise produces pods that start without credentials and fail in a
way the logs do not make obvious.

### Scaling

```bash
./scale.sh --status     # current replicas and HPA state
./scale.sh api 3        # scale the API to 3 replicas
./scale.sh --reset      # back to 1 replica each
```

Only `api` and `ui` scale: they are stateless. ChromaDB and Phoenix each
write to their own volume, and several replicas over one PVC corrupt the
data — the script rejects those instead of letting you break them.

`hpa-api.yaml` and `hpa-ui.yaml` add autoscaling on CPU and memory for the
same two components.
It needs `metrics-server` in the cluster; without it the HPA sits at
`<unknown>/70%` and never scales. Check with `kubectl top nodes`.

<details>
<summary>Manual steps, if you prefer to apply them one by one</summary>

```bash
cd despliegue/kubernetes

# 1. Create the namespace
kubectl apply -f namespace.yaml

# 2. Apply the ConfigMap (non-secret env vars)
kubectl apply -f configmap.yaml

# 3. Create your actual secret file
cp secret.example.yaml secret.yaml
# Edit secret.yaml — replace placeholder values with real API keys
# DO NOT commit secret.yaml to version control

# 4. Apply the secret
kubectl apply -f secret.yaml

# 5. Create the PersistentVolumeClaims
kubectl apply -f pvc-data.yaml
kubectl apply -f pvc-storage.yaml
kubectl apply -f pvc-chroma.yaml

# 6. Deploy ChromaDB
kubectl apply -f chromadb-deployment.yaml
kubectl apply -f chromadb-service.yaml

# 7. Wait for ChromaDB to be ready
kubectl -n invertranca-ai wait --for=condition=ready pod -l app=invertranca-chromadb --timeout=60s

# 8. Deploy the API
kubectl apply -f api-deployment.yaml
kubectl apply -f api-service.yaml

# 9. Deploy the UI
kubectl apply -f ui-deployment.yaml
kubectl apply -f ui-service.yaml

# 10. Check all pods
kubectl -n invertranca-ai get pods
```

Phoenix is deployed the same way (`phoenix-deployment.yaml`,
`phoenix-service.yaml`, `pvc-phoenix.yaml`), and `hpa.yaml` last.

</details>

### Accessing services

For local clusters, use port-forwarding:

```bash
# Forward the UI
kubectl -n invertranca-ai port-forward svc/invertranca-ui 8501:8501
# Open http://localhost:8501

# Forward the API (for direct curl calls)
kubectl -n invertranca-ai port-forward svc/invertranca-api 8000:8000
# curl http://localhost:8000/health
```

### Persistent volumes

The deployment manifests reference three PersistentVolumeClaims that must exist
before the API and ChromaDB pods start. The manifests are provided in
`pvcs.yaml` and are applied as part of step 5 above:

- `invertranca-data-pvc` (5Gi) — SQLite database and PDFs
- `invertranca-storage-pvc` (5Gi) — audit logs and uploaded files
- `invertranca-chroma-pvc` (10Gi) — ChromaDB vector data

For a local Kind cluster, ensure a default storage class is available (for
example, the Rancher local-path provisioner). For Docker Desktop Kubernetes, the
built-in hostPath provisioner satisfies the claims automatically.

---

## Environment variables reference

All variables are documented in `.env.example`. The critical ones for deployment:

| Variable | Required | Purpose |
|----------|----------|---------|
| `OPENAI_API_KEY` | Yes | OpenCode Go API key for LLM |
| `GEMINI_API_KEY` | Yes* | Gemini API key for embeddings |
| `HF_TOKEN` | No | HuggingFace token (embedding fallback) |
| `LANGSMITH_API_KEY` | No | LangSmith API key for traces |
| `PHOENIX_ENABLED` | No | `true` to start the Arize Phoenix collector/UI inside the API container |
| `PHOENIX_PORT` | No | Port for the Phoenix UI; default `6006` |

\* Required unless you set `HF_TOKEN` and the system uses HuggingFace embeddings.

---

## Troubleshooting

### "chromadb service is unhealthy"

The API depends on ChromaDB being ready. Wait longer — the first ChromaDB start
can take 30+ seconds to pull the image and initialize.

### "/health returns degraded"

Check which component failed:
```bash
curl http://localhost:8000/health | python3 -m json.tool
```
The `checks` object tells you whether `sqlite`, `chromadb`, `langsmith`, or
`arize` is the problem.

### "No module named X" on container start

Rebuild the image:
```bash
docker compose build --no-cache api
```

### Port conflicts

If ports 8000/8501/8002/6006 are in use, set alternatives in `.env`:
```bash
API_PORT=9000
CHAINLIT_PORT=9501
CHROMA_PORT=9002
PHOENIX_PORT=6007
```

---

## Serverless deployment (Google Cloud Run)

For a fully serverless option, see [`serverless/cloud-run/`](serverless/cloud-run/).
It includes manifests to deploy the API and UI on Google Cloud Run, using an
externally hosted ChromaDB instance.

```bash
cd despliegue/serverless/cloud-run
# Follow the README.md for build, secret, and deploy steps.
```
