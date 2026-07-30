# Serverless deployment — Google Cloud Run

This directory contains manifests to deploy InverTranca AI on **Google Cloud
Run**. Cloud Run is a serverless container platform: you provide the Docker
image and Google handles scaling, HTTPS, and request routing.

> **Scope**: educational / demo. The manifests assume an externally hosted
> ChromaDB instance because Cloud Run does not provide persistent local volumes.

---

## Architecture

```
┌─────────────────┐      HTTPS       ┌─────────────────┐      HTTPS       ┌──────────────┐
│   Cloud Run UI  │ ───────────────▶ │  Cloud Run API  │ ───────────────▶ │ Hosted       │
│  (Chainlit)     │                   │   (FastAPI)     │                   │  ChromaDB    │
└─────────────────┘                   └─────────────────┘                   └──────────────┘
```

- **API service** (`api-service.yaml`): runs `api/main.py` on port `8000`.
- **UI service** (`ui-service.yaml`): runs Chainlit on port `8501` and talks to
  the API service.
- **ChromaDB**: must be hosted externally (Chroma Cloud, a managed vector DB, or
  a small GCE/Cloud SQL companion). Cloud Run containers are ephemeral and cannot
  persist vector data locally.

---

## Prerequisites

- A Google Cloud project with billing enabled.
- `gcloud` CLI installed and authenticated.
- Cloud Run API enabled:
  ```bash
  gcloud services enable run.googleapis.com
  ```
- Container images built and pushed to Google Container Registry or Artifact
  Registry:
  ```bash
  export PROJECT_ID=$(gcloud config get-value project)
  export REGION=us-central1

  # API image
  docker build -f despliegue/docker/Dockerfile.api -t gcr.io/$PROJECT_ID/invertranca-api:latest .
  docker push gcr.io/$PROJECT_ID/invertranca-api:latest

  # UI image
  docker build -f despliegue/docker/Dockerfile.ui -t gcr.io/$PROJECT_ID/invertranca-ui:latest .
  docker push gcr.io/$PROJECT_ID/invertranca-ui:latest
  ```
- A hosted ChromaDB endpoint set in `CHROMA_HOST`.
- Secrets created in Google Secret Manager:
  - `openai-api-key`
  - `langsmith-api-key`

---

## Deploy

1. **Update placeholders** in the manifests:
   - Replace `PROJECT_ID` in the image URLs.
   - Replace `YOUR_CHROMA_HOST` in `api-service.yaml`.
   - Replace `invertranca-api-PROJECT_HASH-REGION.a.run.app` in `ui-service.yaml`
     with the actual API service URL after the first deploy.

2. **Deploy the API**:
   ```bash
   gcloud run services replace api-service.yaml --region=$REGION
   ```

3. **Deploy the UI**:
   ```bash
   gcloud run services replace ui-service.yaml --region=$REGION
   ```

4. **Grant access to yourself** (not to the world):
   ```bash
   gcloud run services add-iam-policy-binding invertranca-ui \
     --member="user:YOUR_EMAIL" --role="roles/run.invoker" --region=$REGION
   ```

   Then reach it with an identity token:
   ```bash
   curl -H "Authorization: Bearer $(gcloud auth print-identity-token)" \
     "$(gcloud run services describe invertranca-ui --region=$REGION --format='value(status.url)')"
   ```

   > ### ⚠️ Do not bind `allUsers` on this service
   >
   > **No endpoint in this API authenticates** — there is no API key, no token
   > check, no IAM at the application layer (see "Sin autenticación
   > multi-usuario" in `docs/entrega.md`). A public invoker binding therefore
   > exposes, to anyone who finds the URL:
   >
   > | Endpoint | What it gives away |
   > |---|---|
   > | `POST /chat` | **Your LLM budget.** Every request is billed to your key. |
   > | `POST /portfolio/upload` | Replaces the demo user's portfolio — the app is single-user. |
   > | `GET /library/topics` | The folder and file structure of the ingested course material. |
   > | `GET /metrics` | Internal latency, token and cost figures. |
   >
   > If you accept that for a throwaway demo, the binding is
   > `--member="allUsers" --role="roles/run.invoker"` and the ingress
   > annotation in both manifests must change back to `all`. Prefer a short
   > `gcloud run services proxy` session, or put real authentication in front
   > of the API first.

5. **Open the UI**:
   ```bash
   gcloud run services describe invertranca-ui --region=$REGION --format='value(status.url)'
   ```

---

## Important notes

- **No persistent storage**: Cloud Run is stateless. Use Chroma Cloud, a managed
  vector database, or a separate persistent ChromaDB deployment for production.
- **Cold starts**: the API image includes ML dependencies, so the first request
  after a scale-to-zero event may take several seconds.
- **Timeouts**: set to 5 minutes. Adjust `run.googleapis.com/timeout` if your
  agent invocations need more time.
- **Cost**: Cloud Run bills per request and CPU time. For a low-traffic demo this
  is usually cheaper than a continuously running Kubernetes cluster.

---

## Compared to Kubernetes

| Concern | Kubernetes | Cloud Run |
|---|---|---|
| Operational complexity | Higher | Lower |
| Persistent storage | PVCs supported | Not supported |
| Scaling | Manual / HPA | Automatic to zero |
| Cost at low traffic | Pay for nodes | Pay per request |
| Best for | Stateful / regulated workloads | Demos, MVPs, variable traffic |
