# Atividade 5.2 · Comparação de HPA e VPA

Grupo 2 · Arthur Gabriel Santos Albuquerque, Hildon Regis Navarro Neto e Victor Vili Xavier Luna.

## Inventário e configuração original

O SSH direto confirmou a VM `grupo-2-ahv-k8s-vm`. O inventário de 7 de dezembro de 2026 foi coletado no contexto `minikube`, com Kubernetes `v1.37.0`, containerd `2.3.4` e um único nó `Ready`. Antes de instalar o VPA, foram salvos os objetos originais e o estado observado do cluster. Os snapshots de restauração das sessões ficam na área privada da VM. O [plano publicado](../autoscaling/dados/publicados/plano-matriz.json) registra as versões, a capacidade anunciada do nó e a configuração inicial dos Deployments.

| Deployment | Service/NodePort | Réplicas prontas | CPU request / limit | Memória request / limit |
|---|---|---:|---|---|
| `cpu-bound` | `cpu-bound:30001` | 2/2 | 500m / 1 | 128Mi / 512Mi |
| `io-bound` | `io-bound:30002` | 1/1 | 250m / 1 | 128Mi / 512Mi |
| `memory-bound` | `memory-bound:30003` | 1/1 | 250m / 1 | 512Mi / 2Gi |

Cada Service selecionava `app=<nome>`, encaminhava à porta 8000 e tinha endpoints correspondentes a todos os pods prontos. Os três NodePorts responderam com HTTP 200 no loopback da VM. O PVC `io-bound-data` estava `Bound`, com 2 GiB, `ReadWriteOnce` e StorageClass `standard`. A IO-bound usava estratégia `Recreate`. O código dentro da imagem em execução confirmou nome de arquivo por UUID, `fsync` e remoção no `finally`. O namespace estava sem HPA, PDB, ResourceQuota ou LimitRange e a API do VPA ainda não existia.

| Aplicação | Imagem em execução | SHA-256 observado |
|---|---|---|
| CPU-bound | `arthurgb469/cpu-bound:atividade-4` | `ca7a5474684fde6c9afb0b15726da48e11df95dd49456610c938c5b9a06910eb` |
| IO-bound | `arthurgb469/io-bound:atividade-4` | `b9e3b96f6c74954c46610a98c33c6ae9fd192070c5cd95b3f4a28abd99a62b8d` |
| Memory-bound | `victorxluna/memory-bound:atv4` | `6475187c196fff9d51c85c2b4b51e583ec21940220a49a721f23aa86a15bdbac` |

O Metrics Server `v0.9.0` já fornecia CPU e memória para as três aplicações. O VPA `1.7.2` foi instalado com recommender, updater e admission controller prontos e com o webhook disponível. Os dois manifestos de HPA e os dois de VPA passaram pelo `dry-run` do servidor. O gerador instalado para as medições foi o k6 `v1.5.0` para Linux amd64, com SHA-256 conferido com a release oficial.

O Kubernetes anunciava 4 CPUs e 7.941 MiB alocáveis. O contêiner do nó Minikube tinha teto de 6 GiB e não tinha quota nem conjunto de CPUs dedicados no Docker. Os requests agregados do nó passaram de 2.450 mCPU e 1.316 MiB para 2.600 mCPU e 2.516 MiB após a instalação do VPA. Nos máximos de HPA, em testes separados por aplicação, os requests chegam a 3.600 mCPU no CPU-bound ou 3.028 MiB no Memory-bound. O maior aumento de requests projetado para VPA é de 400 mCPU no CPU-bound e 128 MiB no CPU-bound ou Memory-bound. O k6 e o nó compartilham os quatro núcleos da VM. A soma de limits permite sobrealocação, inclusive acima dos 6 GiB do contêiner do nó. A coleta de memória e de eventos registra efeitos de pressão, se ocorrerem.

## Método e critérios de resultado

A matriz de teste cobre três aplicações × duas políticas HPA e duas VPA × três demandas, com as taxas finais definidas no piloto, e uma linha de base sem autoscaler, com os mesmos parâmetros, mostra se cada política melhorou ou piorou o resultado em relação a não escalar. As duas HPAs usam a utilização de CPU nas três aplicações e diferem só pelo alvo, enquanto as VPAs usam `Recreate`, mantêm as réplicas desejadas e diferem pelo teto de recursos:

- **`vpa-contido`:** o teto fica abaixo do request original nas três aplicações (350m contra 500m no CPU-bound, 150m contra 250m no IO-bound e 175m/320 MiB contra 250m/512 MiB no Memory-bound), então a política só mantém ou reduz a CPU, e os limits caem na mesma proporção.
- **`vpa-amplo`:** permite subir, mas o VPA recomenda com base no uso já registrado, que no início da rodada ainda era baixo, e por isso também reduziu a CPU no CPU-bound a 2 e 4 req/s e no IO-bound.

A carga é gerada em taxa constante, e a coleta preserva o início da carga, o timestamp próprio das métricas do Kubernetes, os eventos e o estado de cada pod. As políticas, os comandos e a coleta estão no [guia de reprodução](../autoscaling/README.md).

| Medida | Interpretação |
|---|---|
| Demanda, envio e vazão | Demanda em req/s solicitadas. Envio é a contagem real de inícios na janela. Vazão útil é a taxa de respostas válidas às requisições iniciadas na janela, incluindo respostas recebidas durante a drenagem |
| Latência e erros | Mediana e p95 sobre as requisições finalizadas que começaram na janela de medição, incluindo falhas e timeouts. O p95 usa o posto mais próximo. O relógio mede a chamada HTTP do início até a resposta ou timeout. Erros incluem HTTP, rede, timeout e violação do contrato. Iterações sem envio e requisições sem resultado têm contagens próprias |
| Recursos | Uso de CPU dos containers em mCPU e working set de memória em MiB. A soma por aplicação exige medição em todos os pods ativos da amostra. A média dá peso igual a cada amostra única e completa cuja janela do Metrics Server caia dentro da medição. Cobertura e timestamps permitem identificar atrasos e lacunas |
| HPA | `ScalingActive`, valor da métrica, réplicas desejadas e prontas e eventos como `SuccessfulRescale` |
| VPA | `target` e `uncappedTarget` recomendados, recursos aplicados no Pod, UID e horário de criação. Compare com a configuração inicial e correlacione a alteração com as anotações de admissão e eventos do updater |

## Piloto

O primeiro piloto de CPU usou uma carga de 16 req/s. Com HPA de 50%, foram enviados 45,28% dos inícios programados, com 1,27 req/s de vazão útil, 82,52% de erros e p95 de 10.002 ms. O Metrics Server registrou uso de CPU, mas as sondas falharam, houve reinícios por liveness e o HPA registrou `FailedGetResourceMetric` e `FailedComputeMetricsReplicas`. As amostras de CPU de pods que perderam prontidão durante sua inicialização podem ser excluídas pelo controlador. Essa rodada mediu sobrecarga e perda de prontidão antes de observar escala horizontal. [Documentação de prontidão e métricas do HPA](https://kubernetes.io/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale/#pod-readiness-and-autoscaling-metrics)

Com VPA amplo sob a mesma taxa de piloto, a primeira recomendação foi registrada a 44,88 s e o primeiro request alterado a 104,88 s desde o início da carga. Nos pods substitutos, os requests passaram de 500 mCPU e 128 MiB para 700 mCPU e 192 MiB. Os limits passaram de 1.000 mCPU e 512 MiB para 1.400 mCPU e 768 MiB. O evento `EvictedByVPA` confirmou a recriação iniciada pelo updater. A rodada também apresentou saturação, com 49,51% de entrega, 1,46 req/s de vazão útil e 81,63% de erros. Os pilotos de 16 req/s são evidências diagnósticas. As comparações da matriz usam taxas calibradas. [Série do piloto HPA](../autoscaling/graficos/publicados/a5-cpu-bound-hpa-50-alta-bbb75f59-serie.svg) · [Série do piloto VPA](../autoscaling/graficos/publicados/a5-cpu-bound-vpa-amplo-alta-598393fc-serie.svg)

O piloto sem autoscaler de IO sustentou 20 req/s com p95 de 45 ms e 0% de erros. A linha de base de memória sustentou 3 req/s com p95 de 314 ms e 0% de erros. A 6 req/s, todas as respostas da janela de medição falharam e houve timeouts nas sondas de prontidão. As rodadas de linha de base tiveram 45 s de medição para calibrar vazão, latência e erros. Algumas janelas do Metrics Server duraram mais do que isso, o que deixou essas linhas sem uma média de CPU ou memória comparável.

Em CPU-bound a 4 req/s, o HPA de 50% teve métrica válida e passou de 2 a 4 réplicas desejadas. A primeira alteração ficou visível na série a 104,87 s desde o início da carga, com evento `SuccessfulRescale`. As 540 requisições programadas na medição foram enviadas e responderam com sucesso. A vazão útil foi de 4 req/s e o p95 de 1.022 ms. [Série do piloto HPA a 4 req/s](../autoscaling/graficos/publicados/a5-cpu-bound-hpa-50-alta-b3536035-serie.svg)

Em Memory-bound a 4 req/s, o HPA de 50% aumentou de 1 para 2 réplicas desejadas a 28,07 s. A segunda réplica estava pronta na amostra de 43,07 s. A vazão útil foi de 4,01 req/s, com p95 de 6.358 ms e 0% de erros. A rodada confirmou a escolha da taxa de 4 req/s como demanda alta. [Série HPA do Memory-bound a 4 req/s](../autoscaling/graficos/publicados/a5-memory-bound-hpa-50-alta-8ec14c75-serie.svg)

## Matriz

Os 36 cenários foram concluídos entre 15h52 e 19h28 UTC de 7 de dezembro de 2026, em aproximadamente 3 h 36 min com a restauração final. A ordem foi aleatorizada com semente 15. O [perfil final](../k8s/autoscaling/politicas.json) preserva payloads e políticas e incorpora as taxas do piloto. As 9 rodadas de linha de base, com o mesmo perfil, as mesmas janelas e a mesma semente, rodaram entre 19h16 e 20h10 UTC de 8 de dezembro, e o perfil de comparação de cada uma coincidiu com o das rodadas da matriz no mesmo nível ([plano da linha de base](../autoscaling/dados/publicados/plano-base.json)).

| Aplicação | Baixa (req/s) | Média (req/s) | Alta (req/s) |
|---|---:|---:|---:|
| CPU-bound | 1 | 2 | 4 |
| IO-bound | 2 | 8 | 20 |
| Memory-bound | 1 | 3 | 4 |

O k6 roda na VM via NodePorts do loopback. Cada cenário tem estabilização de 30 s, aquecimento de 35 s, medição de 180 s e observação de 45 s, com amostras a cada 15 s. As rodadas usaram 64 VUs e timeout HTTP de 10 s. O VPA já havia aplicado requests em aproximadamente 105 s no piloto. A janela sem carga de 45 s cobre o início da recuperação. A estabilização do HPA para redução de réplicas é de 120 s.

## Resultados

O HPA recebeu métrica válida nas 18 rodadas e aumentou réplicas em 14. As quatro rodadas sem aumento foram as de carga baixa de CPU-bound e IO-bound. O VPA forneceu recomendações nas 18 rodadas. Em 15 delas, a coleta observou novos requests e a anotação de admissão. As três rodadas de VPA amplo do Memory-bound mantiveram os requests originais durante a janela observada. Em 35 cenários houve duas amostras completas de CPU e memória do Metrics Server na janela de medição. O outro teve três. [Tabela com as 58 rodadas](../autoscaling/graficos/publicados/comparacao.csv) · [Séries do cluster](../autoscaling/graficos/publicados/serie-cluster.csv) · [Séries dos pods](../autoscaling/graficos/publicados/serie-pods.csv) · [Eventos](../autoscaling/graficos/publicados/eventos.csv)

### Demanda alta

| Aplicação e demanda | Política | p95 (ms) | Vazão útil (req/s) | Erros | CPU média (mCPU) | Memória média (MiB) |
|---|---|---:|---:|---:|---:|---:|
| CPU-bound · 4 req/s | Sem autoscaler | 964 | 4,00 | 0% | 1.535 | 82,4 |
| CPU-bound · 4 req/s | HPA 50% | 683 | 4,01 | 0% | 1.656 | 164,7 |
| CPU-bound · 4 req/s | HPA 75% | 947 | 4,01 | 0% | 1.676 | 164,7 |
| CPU-bound · 4 req/s | VPA contido | 8.027 | 3,61 | 9,85% | 1.249 | 82,4 |
| CPU-bound · 4 req/s | VPA amplo | 7.294 | 3,92 | 1,94% | 1.409 | 82,5 |
| IO-bound · 20 req/s | Sem autoscaler | 43 | 20,01 | 0% | 431 | 39,0 |
| IO-bound · 20 req/s | HPA 50% | 43 | 20,01 | 0% | 440 | 103,7 |
| IO-bound · 20 req/s | HPA 75% | 45 | 20,01 | 0% | 457 | 103,2 |
| IO-bound · 20 req/s | VPA contido | 48 | 19,42 | 0,79% | 434 | 99,6 |
| IO-bound · 20 req/s | VPA amplo | 48 | 19,46 | 0,71% | 434 | 99,2 |
| Memory-bound · 4 req/s | Sem autoscaler | 10.014 | 0,34 | 91,54% | 926 | 233,6 |
| Memory-bound · 4 req/s | HPA 50% | 481 | 4,01 | 0% | 1.052 | 125,9 |
| Memory-bound · 4 req/s | HPA 75% | 387 | 4,00 | 0% | 997 | 101,6 |
| Memory-bound · 4 req/s | VPA contido | 10.018 | 0,37 | 90,85% | 564 | 167,4 |
| Memory-bound · 4 req/s | VPA amplo | 10.013 | 0,67 | 83,36% | 972 | 218,7 |

### Comparação por aplicação

- **CPU-bound.** A 4 req/s, os dois HPAs chegaram a quatro réplicas e sustentaram a demanda sem erros, com p95 de 683 ms no alvo de 50% e 947 ms no de 75%, que reagiu mais tarde (primeira mudança em 104,91 s, contra 29,88 s). As VPAs mantiveram duas réplicas e ficaram com p95 de 7.294 ms e 1,94% de erros no amplo e 8.027 ms e 9,85% no contido. A 2 req/s, todas sustentaram a taxa, mas o contido, que cortou a CPU para 350 mCPU, teve p95 de 1.293 ms, contra 453–469 ms nas demais. Sem autoscaler, as duas réplicas originais sustentaram 4 req/s sem erros, com p95 de 964 ms, então as VPAs pioraram o resultado ao cortar a CPU, e o ganho dos HPAs sobre a base apareceu no p95 do alvo de 50%. [Painel CPU-bound](../autoscaling/graficos/publicados/cpu-bound-comparacao.svg)
- **IO-bound.** A 20 req/s, os dois HPAs chegaram a três réplicas (o de 50% em 29,92 s e o de 75% em 104,92 s) e entregaram a taxa com p95 de 43–45 ms, enquanto as VPAs, com uma réplica, ficaram em 48 ms e cerca de 19,5 req/s úteis. Esse p95 esconde a recriação do pod, que em todas as rodadas VPA causou um tempo de indisponibilidade, com requisições falhando ou passando de 1 s, algo que não ocorreu em nenhuma rodada HPA. A duração acompanhou a CPU dada ao pod novo: com 143 a 203 mCPU, os apagões duraram de 5 a 10 s e atingiram até 3,3% das requisições, abaixo dos 5% que o p95 deixa de fora, mas o VPA contido aplicou só 60 e 93 mCPU a 2 e 8 req/s, e os apagões de cerca de 13 e 20 s atingiram 7,2% e 10,3%, elevando o p95 para 2.068 e 5.844 ms. O disco `vda` chegou a no máximo 32,31% de ocupação nas medições a 20 req/s, sem saturar na escala de 15 s. Sem autoscaler, o pod único sustentou as três demandas sem erros e sem apagão, com p95 de 68, 46 e 43 ms, então a indisponibilidade das VPAs veio da recriação do pod, não da carga. [Painel IO-bound](../autoscaling/graficos/publicados/io-bound-comparacao.svg)
- **Memory-bound.** Os HPAs chegaram a duas réplicas, o máximo configurado, nos três níveis e, a 4 req/s, sustentaram a demanda sem erros, com p95 de 387–481 ms, mesmo presos no teto na maior parte da medição (12 de 12 amostras no alvo de 50% e 9 de 12 no de 75%) e com utilização de até 295% do request, excesso absorvido pelo limit de 1.000 mCPU por pod. As VPAs mantiveram uma réplica e tiveram 83,36–90,85% de erros, com p95 próximo do timeout. No contido, o pod foi recriado após o `EvictedByVPA`, por volta de 103 s, com requests de 175 mCPU e 250 MiB e limits de 700 mCPU e 1.000 MiB, e a medição somou 582 timeouts, 73 erros de rede, falhas de prontidão e reinícios por liveness ([dados da rodada 0e5945d8](../autoscaling/dados/publicados/a5-memory-bound-vpa-contido-alta-0e5945d8/)). No amplo, o alvo de CPU chegou a 350 mCPU sem ser aplicado, e o pod usou em média 972 mCPU, perto do limit, sinal de que um único pod já não sustenta 4 req/s. A 3 req/s, a diferença entre as duas VPAs coincide com o limit: o amplo manteve 1.000 mCPU, usou em média 755 mCPU e sustentou a demanda com p95 de 314 ms e 0% de erros, enquanto o contido, com 700 mCPU, entregou só 1,11 req/s úteis e teve 63,22% de erros. Sem autoscaler, o pod único sustentou 1 e 3 req/s sem erros, com p95 de 334 e 324 ms, mas a 4 req/s teve 91,54% de erros, com falhas de sonda e um reinício por liveness, como as VPAs. A 4 req/s, portanto, o VPA não piorou o resultado, apenas não ajudou, e só a segunda réplica do HPA sustentou a demanda, enquanto a 3 req/s o contido piorou um resultado que a configuração original já sustentava. [Painel Memory-bound](../autoscaling/graficos/publicados/memory-bound-comparacao.svg)

## Conclusão

Nos níveis altos testados, os HPAs sustentaram a demanda com menor p95 e menor taxa de erros em todas as aplicações. O ganho de disponibilidade foi mais evidente no Memory-bound. No IO-bound, as quatro políticas ficaram próximas em p95 na demanda alta, mas esse p95 esconde a indisponibilidade de 8 a 10 s das VPAs na recriação do pod, e os HPAs sustentaram um pouco mais de vazão. O VPA aplicou mudanças de recursos sem alterar as réplicas desejadas, e sua desvantagem frente ao HPA veio da recriação com um único pod e, na política contida, do teto abaixo dos requests originais, que reduziu também os limits e, no Memory-bound a 3 req/s, deixou o de CPU abaixo do uso. A linha de base mostra que o VPA piorou o resultado onde a configuração original já bastava (CPU-bound a 4 req/s, IO-bound na recriação e Memory-bound a 3 req/s no contido) e só não ajudou onde um pod não bastava (Memory-bound a 4 req/s), enquanto os HPAs ficaram próximos da base ou melhores em todos os casos.

Cada combinação tem uma execução. As rodadas de linha de base rodaram um dia depois da matriz, no mesmo cluster e com o mesmo perfil de comparação, mas variações do host entre os dois dias não foram medidas. A média de CPU e memória de cada cenário se baseia em duas ou três amostras completas dentro da janela de medição. A variabilidade entre repetições ficou fora da medição. O nó e o k6 compartilham a VM. A maior amostra do processo k6 foi 41,87% de um núcleo e cerca de 1.006 MiB de RSS. A resolução das métricas do Kubernetes limita a identificação de picos. A ordem aleatorizada distribui variações temporais, mas o histórico do VPA pode persistir entre rodadas. [Medições do gerador](../autoscaling/dados/publicados/gerador-k6.csv) · [Medições de disco](../autoscaling/dados/publicados/disco-vda.csv)

## Restauração e saúde

Às 19h28 UTC, as especificações dos três Deployments e dos Services foram conferidas contra o snapshot. As imagens em execução tinham os digests originais e os EndpointSlices correspondiam a 2 pods prontos no CPU-bound, 1 no IO-bound e 1 no Memory-bound. O PVC original permaneceu `Bound` e a inspeção final encontrou zero arquivos no diretório de dados do IO-bound. As três rotas de saúde responderam com HTTP 200 na VM. O teste pelo load balancer executou os POSTs das três APIs e confirmou os resultados esperados. O namespace ficou com zero HPA e zero VPA, como no início dos experimentos. O Metrics Server e os componentes VPA ficaram prontos no `kube-system` para a demonstração. Ao fim das rodadas de linha de base, às 20h10 UTC de 8 de dezembro, o runner restaurou de novo os Deployments e conferiu EndpointSlices e rotas de saúde, sem falhas. [Verificação da restauração](../autoscaling/dados/publicados/verificacao-final.json) · [Teste externo das três APIs](../autoscaling/dados/publicados/teste-externo-final.json)

## Resumo para o formulário

O envio está pendente até que o grupo forneça o link oficial e confirme a submissão.

> Grupo 2. Executamos 13 pilotos, os 36 cenários da matriz e 9 rodadas de linha de base sem autoscaler no Minikube com Kubernetes v1.37.0, Metrics Server v0.9.0 e VPA 1.7.2. O HPA leu a métrica nos 18 cenários e aumentou réplicas em 14. O VPA recomendou recursos nos 18 cenários e aplicou novos requests em 15. Em carga alta, os HPAs sustentaram a demanda das três aplicações sem erros. No Memory-bound a 4 req/s, o p95 dos HPAs foi de 387 a 481 ms, com 83,36% a 90,85% de erros nas rodadas VPA. No IO-bound a 20 req/s, os p95 das quatro políticas ficaram entre 43 e 48 ms. Sem autoscaler, o Memory-bound também falhou a 4 req/s, com 91,54% de erros, e o CPU-bound e o IO-bound sustentaram a demanda alta sem erros, o que mostra que o VPA piorou o resultado nessas duas aplicações. Restauramos a configuração original e confirmamos a saúde das três APIs na VM e pelo load balancer.
>
> [Dados e gráficos](../autoscaling/graficos/publicados/) · [Roteiro da demonstração](Atividade-5.2-Roteiro.md)
