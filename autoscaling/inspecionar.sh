#!/usr/bin/env bash
set -u
contexto=${1:?Uso: bash autoscaling/inspecionar.sh CONTEXTO [NAMESPACE]}
namespace=${2:-atividade5}
erros=0
executar() {
    printf '\n$'; printf ' %q' "$@"; printf '\n'
    "$@" || erros=1
}
k=(kubectl --context "$contexto" --request-timeout=12s)
executar date -u --iso-8601=seconds
executar kubectl config current-context
executar "${k[@]}" version -o yaml
if [[ "$contexto" == minikube ]]; then
    executar minikube status --profile "$contexto"
    executar minikube addons list --profile "$contexto"
fi
executar "${k[@]}" get namespaces
executar "${k[@]}" get nodes -o wide
executar "${k[@]}" describe nodes
executar "${k[@]}" top nodes
executar "${k[@]}" -n "$namespace" get deploy,rs,pods,svc,endpointslices,pvc,pdb,hpa,resourcequota,limitrange -o wide
executar "${k[@]}" -n "$namespace" get deploy cpu-bound io-bound memory-bound -o 'custom-columns=APP:.metadata.name,REPLICAS:.spec.replicas,CPU_REQ:.spec.template.spec.containers[*].resources.requests.cpu,MEM_REQ:.spec.template.spec.containers[*].resources.requests.memory,CPU_LIMIT:.spec.template.spec.containers[*].resources.limits.cpu,MEM_LIMIT:.spec.template.spec.containers[*].resources.limits.memory'
executar "${k[@]}" get apiservice v1beta1.metrics.k8s.io
executar "${k[@]}" -n "$namespace" top pods --containers
executar "${k[@]}" -n kube-system get deploy -o 'custom-columns=NAME:.metadata.name,READY:.status.readyReplicas,IMAGES:.spec.template.spec.containers[*].image'
if "${k[@]}" get crd verticalpodautoscalers.autoscaling.k8s.io -o name; then
    executar "${k[@]}" -n "$namespace" get verticalpodautoscalers
    executar "${k[@]}" explain verticalpodautoscaler.spec.updatePolicy
fi
exit "$erros"
