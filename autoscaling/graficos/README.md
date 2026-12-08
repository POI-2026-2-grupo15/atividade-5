# Gráficos da atividade 5.2

A pasta [`publicados/`](publicados/) contém os 61 SVGs e quatro CSVs dos 13 pilotos, dos 36 cenários da matriz e das 9 rodadas de linha de base. A [reprodução em um clone](../../README.md#atividade-52--hpa-e-vpa) usa somente os dados versionados. Abra os painéis [CPU-bound](publicados/cpu-bound-comparacao.svg), [IO-bound](publicados/io-bound-comparacao.svg) e [Memory-bound](publicados/memory-bound-comparacao.svg) para comparar as políticas.

| Arquivo | Leitura |
|---|---|
| `cpu-bound-comparacao.svg`, `io-bound-comparacao.svg`, `memory-bound-comparacao.svg` | p95, vazão útil, erros, CPU total, memória total e proporção da demanda enviada |
| `<id>-serie.svg` | Réplicas, sinal de controle, uso e requests ao longo da rodada, com faixa de medição |
| `comparacao.csv` | Métricas HTTP, cobertura das métricas Kubernetes e tempo do primeiro efeito detectado |
| `serie-cluster.csv`, `serie-pods.csv` | Estado das réplicas e uso/requests por pod e total da aplicação |
| `eventos.csv` | Eventos observados quando presentes |

Os pontos do comparativo usam o grupo `matriz`, com a linha de base em cinza como referência. Rodadas de política em que mudou o perfil de comparação dentro da mesma aplicação e demanda continuam no CSV, mas são excluídas desse painel, e uma linha de base com perfil diferente continua no painel com um aviso no terminal. Os gráficos temporais incluem o piloto. Cada repetição é um ponto com seu próprio ID, preservando a variação observada. Sem rodadas completas, o script termina com código 2 e não cria gráficos.
