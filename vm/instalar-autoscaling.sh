#!/usr/bin/env bash
# Executar após o inventário. Reaproveita os componentes existentes.
set -euo pipefail
contexto=${1:?Uso: bash vm/instalar-autoscaling.sh CONTEXTO [NAMESPACE]}
namespace=${2:-atividade5}
k=(kubectl --context "$contexto" --request-timeout=25s)
versao=$("${k[@]}" version -o json | python3 -c 'import json,sys; print(json.load(sys.stdin)["serverVersion"]["gitVersion"])')
printf 'Contexto %s, Kubernetes %s\n' "$contexto" "$versao"
"${k[@]}" -n "$namespace" get deployment cpu-bound io-bound memory-bound
if ! "${k[@]}" get apiservice v1beta1.metrics.k8s.io -o name; then
    if [[ "$contexto" == minikube ]]; then
        minikube addons enable metrics-server --profile "$contexto"
    else
        case "$versao" in
            v1.3[1-9].*) "${k[@]}" apply -f https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.8.1/components.yaml ;;
            *) printf 'Escolha a versão compatível do Metrics Server para %s\n' "$versao" >&2; exit 1 ;;
        esac
    fi
fi
"${k[@]}" wait --request-timeout=0 --for=condition=Available apiservice/v1beta1.metrics.k8s.io --timeout=120s
for ((i=0; i<12; i++)); do
    if dados=$("${k[@]}" get --raw "/apis/metrics.k8s.io/v1beta1/namespaces/$namespace/pods") &&
        python3 -c 'import json,sys; apps={c["name"] for pod in json.load(sys.stdin)["items"] for c in pod["containers"] if {"cpu","memory"} <= c["usage"].keys()}; sys.exit(not {"cpu-bound","io-bound","memory-bound"} <= apps)' <<< "$dados"; then
        break
    fi
    if (( i == 11 )); then
        printf 'Metrics Server ainda não produz CPU e memória das três aplicações\n' >&2
        exit 1
    fi
    sleep 10
done

componentes=(vpa-recommender vpa-updater vpa-admission-controller)
if ! "${k[@]}" get crd verticalpodautoscalers.autoscaling.k8s.io -o name ||
    ! "${k[@]}" -n kube-system get deployment "${componentes[@]}" -o name ||
    ! "${k[@]}" -n kube-system get service vpa-webhook -o name ||
    ! "${k[@]}" -n kube-system get secret vpa-tls-certs -o name; then
    case "$versao" in
        v1.3[5-7].*) release=vertical-pod-autoscaler-1.7.2 ;;
        v1.38.*) release=vertical-pod-autoscaler-1.8.1 ;;
        v1.34.*) release=vertical-pod-autoscaler-1.6.0 ;;
        *) printf 'Escolha a release de VPA compatível com %s\n' "$versao" >&2; exit 1 ;;
    esac
    printf 'Instalando ou recompondo componentes upstream do VPA (%s)\n' "$release"
    origem=$(mktemp -d)
    trap 'rm -rf -- "$origem"' EXIT
    git clone --single-branch --depth 1 --branch "$release" https://github.com/kubernetes/autoscaler.git "$origem"
    (
        # A ferramenta upstream invoca kubectl sem --context.
        cd "$origem/vertical-pod-autoscaler"
        real_kubectl=$(command -v kubectl)
        export VPA_KUBECTL_BIN="$real_kubectl" VPA_KUBECTL_CONTEXT="$contexto"
        mkdir "$origem/bin"
        printf '%s\n' '#!/usr/bin/env bash' 'exec "$VPA_KUBECTL_BIN" --context "$VPA_KUBECTL_CONTEXT" "$@"' > "$origem/bin/kubectl"
        chmod +x "$origem/bin/kubectl"
        export PATH="$origem/bin:$PATH"
        ./hack/vpa-up.sh
    )
fi
"${k[@]}" wait --request-timeout=0 --for=condition=Established crd/verticalpodautoscalers.autoscaling.k8s.io --timeout=90s
"${k[@]}" explain verticalpodautoscaler.spec.updatePolicy.minReplicas
for componente in "${componentes[@]}"; do
    "${k[@]}" -n kube-system rollout status "deploy/$componente" --request-timeout=0 --timeout=180s
done
"${k[@]}" -n kube-system get service vpa-webhook
"${k[@]}" -n kube-system get endpointslices -l kubernetes.io/service-name=vpa-webhook
"${k[@]}" -n kube-system get deployment metrics-server "${componentes[@]}" -o 'custom-columns=COMPONENTE:.metadata.name,IMAGEM:.spec.template.spec.containers[*].image'
"${k[@]}" -n "$namespace" top pods --containers
