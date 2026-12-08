# Demonstração em sala · Grupo 2

Tempo de 5 a 7 minutos. Use a rodada HPA do Memory-bound a 4 req/s e a rodada VPA contida da mesma aplicação e demanda. Deixe o [relatório](Atividade-5.2-Autoscaling-Relatorio.md), a [tabela de resultados](../autoscaling/graficos/publicados/comparacao.csv) e os gráficos abertos.

## Antes da aula

**No computador da apresentação**, abra o relatório, o roteiro e os SVGs em `autoscaling/graficos/publicados/` de um clone da branch `atividade-5-autoscaling`. Os links também funcionam no GitHub.

**Na VM**, entre na raiz do seu clone. Na instalação original, o checkout da execução ficava em `/home/ubuntu/atividade-5.1-0RUVrs/work`. Se você clonou em outro diretório, use a raiz dessa cópia. Confira os endpoints e o k6 `v1.5.0`. Use um terminal persistente para iniciar a rodada HPA antes da fala. O preparo recria pods e espera por métricas. Na rodada gravada, a escala ficou visível cerca de 28 s após começar a carga.

```bash
cd "$(git rev-parse --show-toplevel)"
export PATH="$PWD/autoscaling/privado/bin:$PATH"
CTX=$(kubectl config current-context)
k6 version
kubectl --context "$CTX" -n atividade5 get deploy,endpointslices
python3 autoscaling/experimento.py --contexto "$CTX" --grupo piloto \
    --aquecimento 35 --duracao 180 --observacao 45 rodar memory-bound hpa-50 alta --rps 4
```

## HPA no Memory-bound · 2 min

Em outro terminal na VM, acompanhe a utilização e as réplicas. Se a janela ao vivo passar, use a série gravada da rodada `eea94733`.

```bash
CTX=$(kubectl config current-context)
kubectl --context "$CTX" -n atividade5 get hpa -l experimento=atividade5-grupo2 -w
```

Na VM, use também `kubectl --context "$CTX" -n atividade5 get deployment memory-bound` para conferir réplicas prontas. Consulte os eventos com `kubectl --context "$CTX" -n atividade5 get events --field-selector reason=SuccessfulRescale`. Em outro terminal, defina `CTX=$(kubectl config current-context)` antes das consultas.

O alvo era 50% do request de 250 mCPU por pod. Mostre o evento `SuccessfulRescale`, o salto de 1 para 2 réplicas desejadas e a segunda réplica pronta na amostra de 43 s. A rodada entregou 4,01 req/s de vazão útil, p95 de 481 ms e 0% de erros na janela de medição. [Série HPA do Memory-bound a 4 req/s](../autoscaling/graficos/publicados/a5-memory-bound-hpa-50-alta-eea94733-serie.svg)

## VPA no Memory-bound · 2 min

No computador da apresentação, abra a série gravada da rodada `0e5945d8`, também a 4 req/s. A primeira recomendação apareceu na amostra de 58 s e o primeiro pod com requests ajustados na amostra de 103 s. Mostre o evento `EvictedByVPA`, a troca do UID e a redução de 250 para 175 mCPU e de 512 para 250 MiB de requests. Os limits acompanharam a mudança, de 1.000 para 700 mCPU e de 2.048 para 1.000 MiB. O Deployment manteve uma réplica desejada. A vazão útil caiu a 0,37 req/s, com p95 de 10.018 ms e 90,85% de erros. [Série VPA com recriação](../autoscaling/graficos/publicados/a5-memory-bound-vpa-contido-alta-0e5945d8-serie.svg) · [Série por pod](../autoscaling/graficos/publicados/serie-pods.csv) · [Eventos](../autoscaling/graficos/publicados/eventos.csv)

## Comparação e encerramento · 2 a 3 min

Use a mesma demanda dentro de cada painel.

- **CPU-bound.** Em 4 req/s, aponte o p95 de 683 a 947 ms dos HPAs e de 7.294 a 8.027 ms das VPAs. Os HPAs chegaram a 4 réplicas. [Painel de CPU-bound](../autoscaling/graficos/publicados/cpu-bound-comparacao.svg)
- **IO-bound.** Em 20 req/s, mostre o p95 de 43 a 45 ms dos HPAs e de 48 ms das VPAs. O p95 das VPAs esconde um apagão (indisponibilidade) de cerca de 10 s na recriação do pod, que atingiu menos de 5% das requisições. A 2 e 8 req/s, o VPA contido deu pouca CPU ao pod novo, o que alongou a indisponibilidade e a fez aparecer no p95. O PVC era compartilhado pelas réplicas no nó único. [Painel de IO-bound](../autoscaling/graficos/publicados/io-bound-comparacao.svg)
- **Memory-bound.** Em 4 req/s, compare p95 de 387 a 481 ms e 0% de erros nos HPAs com os timeouts e as falhas de prontidão nas rodadas VPA. Os HPAs operaram no teto de 2 réplicas. O VPA contido reduziu o limit de CPU para 700 mCPU, abaixo do uso da aplicação. [Painel de Memory-bound](../autoscaling/graficos/publicados/memory-bound-comparacao.svg)

Deixe a rodada ao vivo concluir a restauração. Na VM, mostre os Deployments com 2/2, 1/1 e 1/1 réplicas e os endpoints prontos. No computador da apresentação, abra os resultados dos três POSTs históricos pelo load balancer. [Evidência da restauração](../autoscaling/dados/publicados/verificacao-final.json) · [Teste externo](../autoscaling/dados/publicados/teste-externo-final.json)

Se a sessão for interrompida e ficar com recuperação pendente, execute a subordem `restaurar` na mesma cópia da VM, conforme o [guia](../autoscaling/README.md).

```bash
kubectl --context "$CTX" -n atividade5 get deploy,svc,endpointslices
```
