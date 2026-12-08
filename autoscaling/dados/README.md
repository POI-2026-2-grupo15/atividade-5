# Dados de execução

A pasta [`publicados/`](publicados/) reúne os dados de 13 pilotos e 36 cenários da matriz executados em 7 de dezembro de 2026 e das 9 rodadas de linha de base, sem autoscaler, executadas em 8 de dezembro com os mesmos parâmetros da matriz. O [relatório](../../docs/Atividade-5.2-Autoscaling-Relatorio.md) descreve o experimento, e os [gráficos e tabelas](../graficos/publicados/) podem ser regenerados a partir desses dados.

| Arquivo | Conteúdo |
|---|---|
| `<id-da-rodada>/cenario.json` | Identificador, status, timestamps UTC, parâmetros da carga, revisão Git de base e condições iniciais |
| `<id-da-rodada>/politica.json` | Manifesto aplicado nas rodadas HPA e VPA |
| `<id-da-rodada>/k6.jsonl.gz` | Pontos originais do k6, com início da carga, timestamps, latências, resultados e iterações descartadas |
| `<id-da-rodada>/cluster.jsonl` | Deployment, HPA ou VPA, pods, métricas e eventos amostrados |
| [`plano-matriz.json`](publicados/plano-matriz.json) | Ordem com semente 15, perfil calibrado, versão do Kubernetes e configuração original dos Deployments |
| [`plano-base.json`](publicados/plano-base.json) | O mesmo registro para as 9 rodadas de linha de base |
| [`verificacao-final.json`](publicados/verificacao-final.json) | Resultado da conferência dos workloads restaurados e das rotas de saúde na VM |
| [`teste-externo-final.json`](publicados/teste-externo-final.json) | Resultados dos três POSTs históricos pelo load balancer |
| [`gerador-k6.csv`](publicados/gerador-k6.csv) e [`disco-vda.csv`](publicados/disco-vda.csv) | Medições agregadas da VM, com timestamps em UTC e intervalos de coleta de 15 s |

A revisão Git em `cenario.json` identifica a base do checkout usado na coleta. Os scripts e o perfil calibrado ainda estavam em arquivos de trabalho Git naquela data. A configuração publicada corresponde ao perfil registrado no plano e aos parâmetros das 36 rodadas. As rodadas de linha de base registram a revisão `06b1221`, que já contém os scripts e o perfil, e receberam o mesmo tratamento de publicação descrito abaixo.

A cópia versionada preserva os IDs, horários, valores, unidades e resultados medidos. Nos JSONL do cluster, `[IP interno]` substitui endereços internos em mensagens, e o identificador do runtime `containerID` foi suprimido. Os nomes e UIDs dos pods permitem seguir as recriações. O plano publica os Deployments iniciais em resumo. As séries da VM retêm os campos usados no relatório, e a verificação externa publica o resultado de cada contrato. Os snapshots completos, os logs de sonda e as saídas operacionais originais ficam nas pastas locais ignoradas.

O p95 e os totais HTTP são obtidos dos pontos k6 por cenário. As supressões de texto aparecem em `eventos.csv`. As métricas de comparação, a série do cluster e a dos pods preservam os valores já revisados. Siga o [README principal](../../README.md#atividade-52--hpa-e-vpa) para gerar os quatro CSVs e 61 SVGs em outro diretório.
