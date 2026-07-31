#!/usr/bin/env bash
#
# Despliega InverTranca AI en Kubernetes, en orden y esperando a que cada
# dependencia esté lista.
#
# Automatiza los nueve pasos manuales del README. El orden no es estético:
# el namespace tiene que existir antes que nada, la configuración antes que
# los pods que la leen, y ChromaDB tiene que estar respondiendo antes de que
# arranque la API — si no, la API entra en CrashLoopBackOff y hay que
# reiniciarla a mano.
#
# Uso:
#   ./deploy.sh                 despliega todo
#   ./deploy.sh --dry-run       valida los manifiestos contra el clúster sin aplicar
#   ./deploy.sh --wait 120      cambia el tiempo de espera por servicio (default: 90s)
#
set -euo pipefail

NAMESPACE="invertranca-ai"
MANIFEST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WAIT_TIMEOUT=90
DRY_RUN=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --dry-run) DRY_RUN="--dry-run=server"; shift ;;
        --wait)    WAIT_TIMEOUT="${2:?--wait necesita un número de segundos}"; shift 2 ;;
        -h|--help) sed -n '2,16p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "Opción desconocida: $1 (probá --help)" >&2; exit 1 ;;
    esac
done

info()  { printf '\n\033[1;34m▶ %s\033[0m\n' "$*"; }
ok()    { printf '  \033[0;32m✓\033[0m %s\n' "$*"; }
fail()  { printf '\n\033[0;31m✗ %s\033[0m\n' "$*" >&2; exit 1; }

apply() { kubectl apply -f "$MANIFEST_DIR/$1" $DRY_RUN >/dev/null && ok "$1"; }

# ── comprobaciones previas ────────────────────────────────────────────────
command -v kubectl >/dev/null || fail "kubectl no está instalado."
kubectl cluster-info >/dev/null 2>&1 || fail "No hay un clúster alcanzable. Revisá 'kubectl config current-context'."

ok "Clúster: $(kubectl config current-context)"
[[ -n "$DRY_RUN" ]] && printf '  \033[0;33m(modo dry-run: no se aplica nada)\033[0m\n'

# El secreto real nunca se versiona: sin él los pods arrancan sin claves y
# fallan de una forma que no se entiende hasta leer los logs.
if [[ -z "$DRY_RUN" && ! -f "$MANIFEST_DIR/secret.yaml" ]]; then
    fail "Falta secret.yaml.
  Crealo a partir del ejemplo y completá tus claves:
    cp $MANIFEST_DIR/secret.example.yaml $MANIFEST_DIR/secret.yaml
  (secret.yaml está en .gitignore y no debe commitearse)"
fi

# ── 1. namespace y configuración ──────────────────────────────────────────
info "Namespace y configuración"
apply namespace.yaml
apply configmap.yaml
[[ -z "$DRY_RUN" ]] && apply secret.yaml || true

# ── 2. almacenamiento ─────────────────────────────────────────────────────
info "Volúmenes persistentes"
apply pvc-data.yaml
apply pvc-storage.yaml
apply pvc-chroma.yaml

# ── 3. dependencias antes que consumidores ────────────────────────────────
info "ChromaDB (la API depende de él)"
apply chromadb-deployment.yaml
apply chromadb-service.yaml

if [[ -z "$DRY_RUN" ]]; then
    printf '  esperando a que ChromaDB esté listo …\n'
    kubectl -n "$NAMESPACE" wait --for=condition=ready pod \
        -l app=invertranca-chromadb --timeout="${WAIT_TIMEOUT}s" >/dev/null \
        || fail "ChromaDB no quedó listo en ${WAIT_TIMEOUT}s.
  Mirá qué pasó:  kubectl -n $NAMESPACE describe pod -l app=invertranca-chromadb"
    ok "ChromaDB respondiendo"
fi

info "Arize Phoenix (recolector de trazas)"
apply phoenix-deployment.yaml
apply phoenix-service.yaml

info "API"
apply api-deployment.yaml
apply api-service.yaml

if [[ -z "$DRY_RUN" ]]; then
    printf '  esperando a que la API esté lista …\n'
    kubectl -n "$NAMESPACE" wait --for=condition=ready pod \
        -l app=invertranca-api --timeout="${WAIT_TIMEOUT}s" >/dev/null \
        || fail "La API no quedó lista en ${WAIT_TIMEOUT}s.
  Mirá qué pasó:  kubectl -n $NAMESPACE logs -l app=invertranca-api --tail=50"
    ok "API respondiendo"
fi

info "Interfaz"
apply ui-deployment.yaml
apply ui-service.yaml

info "Escalado automático"
apply hpa-api.yaml
apply hpa-ui.yaml

# ── resumen ───────────────────────────────────────────────────────────────
if [[ -n "$DRY_RUN" ]]; then
    printf '\n\033[0;32mManifiestos válidos.\033[0m Ejecutá sin --dry-run para desplegar.\n'
    exit 0
fi

info "Estado"
kubectl -n "$NAMESPACE" get pods

cat <<EOF

Para abrir la aplicación:
  kubectl -n $NAMESPACE port-forward svc/invertranca-ui 8501:8501
  kubectl -n $NAMESPACE port-forward svc/invertranca-api 8000:8000
  kubectl -n $NAMESPACE port-forward svc/invertranca-phoenix 6006:6006

Para escalar a mano:      ./scale.sh api 3
Para bajar todo:          kubectl delete namespace $NAMESPACE
EOF
