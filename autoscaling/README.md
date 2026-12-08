# Experimento de autoscaling da atividade 5.2

[Relatório do grupo 2](../docs/Atividade-5.2-Autoscaling-Relatorio.md) · [Demonstração](../docs/Atividade-5.2-Roteiro.md) · [Dados brutos](dados/README.md) · [Gráficos](graficos/README.md)

## 1. Inventário na VM

Use o acesso SSH já configurado para `ubuntu@10.5.9.224`. Na rede externa, use o listener SSH do load balancer documentado no README principal. Execute os passos abaixo a partir da raiz da cópia do repositório na VM, com Python 3.10+, Git, curl, kubectl e k6 no PATH. Use uma versão fixa do k6 nas rodadas e registre `k6 version`. A release de referência é a [v1.5.0](https://github.com/grafana/k6/releases/tag/v1.5.0).

```bash
CTX=$(kubectl config current-context)
mkdir -p -m 700 autoscaling/privado
set -o pipefail
bash autoscaling/inspecionar.sh "$CTX" | tee autoscaling/privado/inventario-antes.txt
```

No inventário, confira se é o Minikube do grupo, se há apenas um nó apto, se o PVC de IO está `Bound`, se cada Service aponta para seus pods e se os pods das três aplicações têm CPU e memória. Cruze imagens, réplicas, requests e limits com `k8s/`. Em `kubectl describe nodes`, use `Allocatable` e `Allocated resources` para conferir se cabem as réplicas máximas do HPA e os requests máximos do VPA. Considere o único nó, os workloads restantes e a margem de rollout. Contabilize os limits separadamente, pois o scheduler trabalha com requests. Registre os autoscalers, PDBs e quotas já existentes. Antes da primeira mutação nos workloads, o runner salva um snapshot privado da configuração real das três aplicações.

```bash
bash vm/instalar-autoscaling.sh "$CTX" | tee autoscaling/privado/componentes.txt
bash autoscaling/inspecionar.sh "$CTX" | tee autoscaling/privado/inventario-depois.txt
```

O instalador reaproveita o Metrics Server existente. No Minikube, habilita o addon se a API estiver ausente e registra a imagem observada. Em outro contexto, o manifesto v0.8.1 é previsto para Kubernetes 1.31+. Para o Kubernetes 1.37 descrito no README, a release prevista do VPA é 1.7.2. Registre a versão efetivamente instalada. A instalação oficial cria CRDs, papéis, webhook, certificado e os três componentes. Se um componente existente falhar, investigue o erro antes de rodar a carga. [Compatibilidade do Metrics Server](https://github.com/kubernetes-sigs/metrics-server#compatibility-matrix) · [Compatibilidade e instalação do VPA](https://github.com/kubernetes/autoscaler/blob/master/vertical-pod-autoscaler/docs/installation.md)

```bash
kubectl --context "$CTX" describe apiservice v1beta1.metrics.k8s.io
kubectl --context "$CTX" -n kube-system logs deploy/metrics-server --tail=60
kubectl --context "$CTX" -n kube-system logs deploy/vpa-recommender --tail=60
kubectl --context "$CTX" -n kube-system logs deploy/vpa-updater --tail=60
kubectl --context "$CTX" -n kube-system logs deploy/vpa-admission-controller --tail=60
kubectl --context "$CTX" -n atividade5 get --raw /apis/metrics.k8s.io/v1beta1/namespaces/atividade5/pods
```

## 2. Políticas e carga

| Aplicação | Operação fixa por requisição | Demanda da matriz em req/s | HPA min–max previstos | VPA contido → amplo, máximo de request por container |
|---|---|---|---|---|
| CPU-bound | `POST /benchmark`, SHA-256 de 8 MiB × 16 iterações | 1 / 2 / 4 | 2–4 | 350m / 128Mi → 700m / 192Mi |
| IO-bound | `POST /io`, escrita e leitura de 4 MiB com `fsync` | 2 / 8 / 20 | 1–3 | 150m / 128Mi → 350m / 192Mi |
| Memory-bound | `POST /memory-test`, 2 CSVs com 10 mil linhas cada e 5 mil IDs em comum | 1 / 3 / 4 | 1–2 | 175m / 320Mi → 350m / 640Mi |

Os dois HPAs mantêm os requests do Deployment, mínimo igual ao número inicial observado, mesmo máximo por aplicação e estabilização de 120 s na redução. O alvo de CPU em `hpa-50` é 50% do request. Em `hpa-75`, é 75%. Quando a métrica acompanha a demanda, o primeiro tende a aumentar réplicas mais cedo. CPU é a métrica candidata para as três aplicações. No piloto, observe se ela diferencia as demandas. Em IO, o disco pode saturar com CPU baixa. Em Memory-bound, consumo de RAM pode depender do tamanho dos CSVs e da concorrência. Se a métrica escolhida mudar após calibrar uma aplicação, mantenha a mesma métrica nas duas políticas e remensure as quatro políticas dessa aplicação sob o perfil final.

As duas VPAs mantêm fixas as réplicas iniciais, a mesma faixa mínima por aplicação e o modo `Recreate`. O teto mais amplo permite recomendações maiores para CPU e memória. A política controla requests e limits, preservando as proporções do template quando o admission controller atualiza os recursos. Confira os limits efetivos, especialmente memória, ao interpretar desempenho, falta de capacidade e OOM. O `minReplicas: 1` é específico ao VPA de cada rodada, permitindo tentativa de atualização com um pod. O updater pode evictar um pod quando a diferença justificar, sujeito às condições do cluster. Na criação do substituto, o webhook pode aplicar os recursos. Com uma réplica pode haver indisponibilidade. [Modos de atualização](https://kubernetes.io/docs/concepts/workloads/autoscaling/vertical-pod-autoscale/) · [API do VPA](https://github.com/kubernetes/autoscaler/blob/master/vertical-pod-autoscaler/docs/api.md)

Na IO-bound, os pods do mesmo nó podem usar o PVC `ReadWriteOnce`. No código da atividade 2, cada requisição usa um arquivo com UUID e tenta removê-lo no fim. Confirme o comportamento na imagem implantada. Os pods competem pelo mesmo disco. Registre o efeito desse compartilhamento, a ocupação do PVC e possíveis arquivos remanescentes após interrupções. [Comportamento de ReadWriteOnce no mesmo nó](https://kubernetes.io/docs/tasks/administer-cluster/change-pv-access-mode-readwriteoncepod/)

Os [perfis e valores das 12 combinações](../k8s/autoscaling/politicas.json) usam [template HPA](../k8s/autoscaling/hpa.json) e [template VPA](../k8s/autoscaling/vpa.json). Para ver um manifesto resolvido:

```bash
python3 autoscaling/experimento.py render cpu-bound hpa-50
python3 autoscaling/experimento.py render memory-bound vpa-amplo
```

Os 12 manifestos já resolvidos estão em YAML em [`k8s/autoscaling/manifestos/`](../k8s/autoscaling/manifestos/), um por aplicação e política, com o mesmo `spec` aplicado nas rodadas. Eles ficam fora do `kubectl apply -f k8s/`, que não entra em subpastas, e o runner aplica cada um com o nome da rodada. Para aplicar uma política manualmente, por exemplo:

```bash
kubectl --context "$CTX" apply -f k8s/autoscaling/manifestos/memory-bound-hpa-50.yaml
kubectl --context "$CTX" delete -f k8s/autoscaling/manifestos/memory-bound-hpa-50.yaml   # ao terminar
```

## 3. Piloto completo e calibração

Por padrão, o k6 roda na VM, fora do cluster e contra os NodePorts em loopback. Use o mesmo caminho de rede e a mesma versão do gerador em todos os casos comparados. O nó Minikube e o gerador compartilham a VM. Durante o piloto, confira CPU e memória do processo gerador com `pidstat -u -r -C k6 5` se disponível, ou `top`, e cheque a capacidade do nó. Cada iteração envia um POST a uma taxa programada independente da duração da resposta. Uma sonda inicial checa o contrato de cada API. [Executor de taxa constante do k6](https://grafana.com/docs/k6/latest/using-k6/scenarios/executors/constant-arrival-rate/)

Comece pelo CPU-bound. Percorra as três taxas candidatas sem autoscaler para observar utilização de CPU, latência, vazão e erros. Em seguida, execute pelo menos um HPA e um VPA até a coleta e gere os primeiros gráficos. As taxas do perfil já refletem a calibração de 7 de dezembro de 2026. Para ensaiar um valor diferente, use `--rps` em uma rodada com `--grupo piloto`.

```bash
for nivel in baixa media alta; do
    python3 autoscaling/experimento.py --contexto "$CTX" --grupo piloto --duracao 120 \
        rodar cpu-bound base "$nivel" || break
done

python3 autoscaling/experimento.py --contexto "$CTX" --grupo piloto rodar cpu-bound hpa-50 alta
python3 autoscaling/experimento.py --contexto "$CTX" --grupo piloto rodar cpu-bound vpa-amplo alta
python3 -m venv autoscaling/.venv
autoscaling/.venv/bin/python -m pip install -r autoscaling/requisitos-graficos.txt
autoscaling/.venv/bin/python autoscaling/analisar.py
```

Abra as séries do CPU-bound e `comparacao.csv`. Valide `hpa_ativo=True` e a utilização numérica em `serie-cluster.csv`. No VPA, confirme o `target` da recomendação e compare os requests do pod com os originais ao longo do tempo. Verifique a quantidade de iterações efetivamente iniciadas. A razão `entrega_pct` informa quanto da demanda programada foi enviado. Compare a capacidade de VUs e o uso de CPU do gerador quando houver lacunas. Se a aplicação levar tempo demais e ocupar todos os VUs, o problema pode ser simultaneamente da aplicação e do gerador. [Iterações descartadas](https://grafana.com/docs/k6/latest/using-k6/scenarios/concepts/dropped-iterations/)

Faça sondagens de carga também para IO e memória antes de congelar o perfil. Escolha baixa carga com folga, média perto da faixa de reação e alta suficiente para pressionar o serviço e mensurável pelo gerador. Se a carga alta causar fila ou erros, registre isso. Ajuste `rps`, payload ou métrica no arquivo de configuração e fixe os valores finais. Use `--rps` apenas em pilotos. Ajuste `--vus` e as janelas com base nas coletas. Para VPA, a recomendação, a decisão de atualizar e a admissão podem ocorrer em ciclos diferentes. A janela deve cobrir vários ciclos e ser a mesma nas políticas comparadas.

## 4. Cenário individual e matriz

Cada rodada inicia com réplicas e recursos do snapshot, pods novos, prontidão nos EndpointSlices, métricas dos pods e estabilização de 30 s. A política é ativada antes da carga. A matriz do grupo 2 usa 35 s de aquecimento, 180 s de medição, 45 s de observação, coleta a cada 15 s, 64 VUs, timeout HTTP de 10 s e semente 15. As janelas de aquecimento, medição e observação somam 2 h 36 min na bateria completa. Probes, coleta, estabilização e rollouts acrescentam tempo. Para reproduzir a execução, use uma sessão persistente na raiz de uma cópia da branch `atividade-5-autoscaling` na VM, com o k6 `v1.5.0` no `PATH`.

O [perfil versionado](../k8s/autoscaling/politicas.json) tem o mesmo conteúdo do perfil calibrado fornecido ao runner na execução histórica. O [plano registrado](dados/publicados/plano-matriz.json) conserva a ordem das rodadas e os valores efetivamente usados. O comando explicita o perfil e os parâmetros compartilhados da matriz.

```bash
CTX=$(kubectl config current-context)
matriz=(python3 autoscaling/experimento.py
    --config k8s/autoscaling/politicas.json --contexto "$CTX" --namespace atividade5
    --grupo matriz --gerador 'VM via loopback NodePort' --semente 15
    --estabilizacao 30 --aquecimento 35 --duracao 180 --observacao 45
    --amostra 15 --timeout 10 --vus 64)
"${matriz[@]}" bateria --listar
"${matriz[@]}" bateria

# Repetição de um caso com os mesmos parâmetros da matriz
"${matriz[@]}" rodar cpu-bound hpa-50 media --repeticao-de a5-cpu-bound-hpa-50-media-dfff2cda

# Linha de base: as 3 aplicações × 3 níveis sem autoscaler, cerca de 1 h
"${matriz[@]}" bateria --politicas base --listar
"${matriz[@]}" bateria --politicas base
```

A linha de base usa os mesmos parâmetros da matriz e roda sem nenhum autoscaler, o que mostra se uma política melhorou ou piorou o resultado em relação a não escalar. O `--politicas` restringe a bateria às políticas informadas, mantendo a ordem definida pela semente, e sem ele a bateria executa os mesmos 36 casos de antes. Nos painéis `*-comparacao.svg`, a base aparece em cinza como referência e, se o `perfil_comparacao` dela divergir do das políticas, o `analisar.py` avisa no terminal em vez de descartar o nível.

Os 45 s de observação ficam abaixo da estabilização de redução de réplicas do HPA, que é de 120 s. A matriz privilegia a observação de aumento de réplicas e de decisões do VPA. Os registros após o fim da carga ajudam a interpretar as respostas no intervalo coletado.

A bateria executa os 36 casos em uma ordem definida pela semente, uma aplicação e política por vez. No fim do caso, o runner remove a política e restabelece a quantidade original de réplicas com pods novos. A primeira rodada de cada workload suspende os autoscalers originais desse alvo até o fim da sessão. Um estado privado retém a configuração original. O `perfil_comparacao` registra a equivalência de rota, carga, janelas, parâmetros do gerador, métrica HPA e condições iniciais. Evite sessões paralelas no mesmo cluster. O lock é local à pasta de recuperação.

O VPA pode usar histórico de amostras do alvo entre rodadas, mesmo com pods e objeto VPA novos. A ordem registrada, o uso dos mesmos tempos e as repetições com ordens diferentes ajudam a identificar efeitos de histórico. Cache e estado de disco, coleta das métricas, processos do host e tráfego de outras pessoas também podem variar. Se houver falha técnica, o runner para a bateria e tenta restaurar. As rodadas já finalizadas continuam disponíveis. Para completar a matriz, consulte os planos e execute individualmente cada cenário faltante, com os mesmos parâmetros originais.

Se a sessão morrer sem passar pela restauração, volte à mesma cópia do repositório na VM e ao mesmo contexto e caminho de recuperação:

```bash
python3 autoscaling/experimento.py --contexto "$CTX" restaurar
bash autoscaling/inspecionar.sh "$CTX"
# Do lado externo, após o término dos experimentos:
./testar-acesso.sh
```

O runner verifica a especificação do template, recria os autoscalers originais e confere rollout, EndpointSlices e a saúde HTTP das três aplicações. Status, histórico e UIDs dos objetos recriados são gerados pelos controladores. Metrics Server e VPA instalados na preparação continuam disponíveis para a demonstração.

## 5. Reprocessamento e publicação

Para reprocessar a entrega em um clone, siga o [README principal](../README.md#atividade-52--hpa-e-vpa). Os dados versionados estão em `autoscaling/dados/publicados/` e os gráficos em `autoscaling/graficos/publicados/`. Para analisar uma nova execução na VM, `python3 autoscaling/analisar.py` usa `dados/runs/` e `graficos/gerados/`, com Matplotlib instalado no ambiente Python usado.

As pastas de execução são ignoradas porque os logs e snapshots originais podem conter detalhes privados. A seleção e as supressões dos arquivos publicados estão descritas no [guia de dados](dados/README.md).
