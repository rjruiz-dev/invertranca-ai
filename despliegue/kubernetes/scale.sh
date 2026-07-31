#!/usr/bin/env bash
#
# Escala los componentes de InverTranca AI.
#
# Uso:
#   ./scale.sh api 3            lleva la API a 3 réplicas
#   ./scale.sh ui 2             lleva la interfaz a 2 réplicas
#   ./scale.sh --status         muestra las réplicas actuales y el estado del HPA
#   ./scale.sh --reset          vuelve todo a 1 réplica
#
# Sobre qué se puede escalar y qué no:
#
#   api  → sí. Es stateless: el estado de conversación vive en SQLite y el
#          conocimiento en ChromaDB, así que varias réplicas atienden en
#          paralelo sin pisarse.
#   ui   → sí, con la misma lógica.
#   chromadb / phoenix → NO. Ambos escriben en un volumen propio; varias
#          réplicas sobre el mismo PVC corrompen los datos. Escalarlos
#          requiere el modo distribuido de cada uno, fuera del alcance de
#          este MVP. El script lo rechaza en vez de dejarte romperlo.
#
set -euo pipefail

NAMESPACE="invertranca-ai"
SCALABLE=("api" "ui")
STATEFUL=("chromadb" "phoenix")

info() { printf '\n\033[1;34m▶ %s\033[0m\n' "$*"; }
ok()   { printf '  \033[0;32m✓\033[0m %s\n' "$*"; }
fail() { printf '\n\033[0;31m✗ %s\033[0m\n' "$*" >&2; exit 1; }

# La ayuda se resuelve antes de tocar el clúster: pedir uno para explicar
# cómo se usa el script no tiene sentido.
case "${1:-}" in
    -h|--help|"") sed -n '2,22p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
esac

command -v kubectl >/dev/null || fail "kubectl no está instalado."
kubectl cluster-info >/dev/null 2>&1 || fail "No hay un clúster alcanzable."

show_status() {
    info "Réplicas"
    kubectl -n "$NAMESPACE" get deployments \
        -o custom-columns=COMPONENTE:.metadata.name,DESEADAS:.spec.replicas,LISTAS:.status.readyReplicas

    info "Escalado automático"
    if kubectl -n "$NAMESPACE" get hpa >/dev/null 2>&1; then
        kubectl -n "$NAMESPACE" get hpa
    else
        printf '  (sin HPA configurado)\n'
    fi
}

case "${1:-}" in
    --status|-s) show_status; exit 0 ;;
    --reset)
        info "Volviendo a 1 réplica"
        for c in "${SCALABLE[@]}"; do
            kubectl -n "$NAMESPACE" scale deployment "invertranca-$c" --replicas=1 >/dev/null
            ok "invertranca-$c → 1"
        done
        exit 0 ;;
esac

COMPONENT="$1"
REPLICAS="${2:?Falta el número de réplicas. Ejemplo: ./scale.sh api 3}"

for s in "${STATEFUL[@]}"; do
    if [[ "$COMPONENT" == "$s" ]]; then
        fail "'$s' no se puede escalar horizontalmente: escribe en un volumen propio
  y varias réplicas sobre el mismo PVC corromperían los datos.
  Componentes escalables: ${SCALABLE[*]}"
    fi
done

if [[ ! " ${SCALABLE[*]} " =~ " ${COMPONENT} " ]]; then
    fail "Componente desconocido: '$COMPONENT'. Escalables: ${SCALABLE[*]}"
fi

[[ "$REPLICAS" =~ ^[0-9]+$ ]] || fail "Las réplicas deben ser un número entero, no '$REPLICAS'."

info "Escalando invertranca-$COMPONENT a $REPLICAS réplica(s)"
kubectl -n "$NAMESPACE" scale deployment "invertranca-$COMPONENT" --replicas="$REPLICAS" >/dev/null

kubectl -n "$NAMESPACE" rollout status deployment "invertranca-$COMPONENT" --timeout=120s \
    || fail "El despliegue no terminó de escalar.
  Mirá qué pasó:  kubectl -n $NAMESPACE describe deployment invertranca-$COMPONENT"

ok "invertranca-$COMPONENT → $REPLICAS"
show_status
