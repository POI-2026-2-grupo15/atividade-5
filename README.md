# Atividade 5 — Kubernetes (Minikube) na cloud OpenStack do LSD

Grupo: Arthur Gabriel Santos Albuquerque (122110395), Hildon Regis Navarro Neto (122110322) e Victor Vili Xavier Luna (122110387).

As três aplicações das atividades anteriores (CPU-bound, IO-bound e Memory-bound) rodam em um cluster Kubernetes de um nó, criado com o Minikube em uma VM da cloud OpenStack do LSD. Elas são acessadas de fora pelo load balancer `poi-atividades`.

| Aplicação | URL externa | Exemplo |
|---|---|---|
| CPU-bound | http://150.165.85.77:10002 | `GET /health`, `POST /benchmark` |
| IO-bound | http://150.165.85.77:10003 | `GET /health`, `POST /io` |
| Memory-bound | http://150.165.85.77:10004 | `GET /docs`, `POST /memory-test` |

Em uma máquina com Bash, curl e Python 3, teste as três aplicações pelo IP público.

```bash
./testar-acesso.sh
```

O script verifica os resultados das três APIs, limita cada requisição a 15 segundos e retorna erro ao final se algum teste falhar.

## Atividade 5.1 · HPA e VPA

O grupo 15 executou 13 pilotos e 36 cenários de autoscaling nas três aplicações. A entrega reúne o [relatório](docs/Atividade-5.1-Autoscaling-Relatorio.md), o [roteiro da demonstração](docs/Atividade-5.1-Roteiro.md), as [políticas e taxas calibradas](k8s/autoscaling/politicas.json), os [dados publicados](autoscaling/dados/README.md) e os [gráficos e tabelas](autoscaling/graficos/README.md). O [guia do experimento](autoscaling/README.md) documenta a instalação e a execução na VM.

Para reproduzir as tabelas e os gráficos a partir deste clone, use Python 3.11 ou superior. A análise local lê os dados versionados.

```bash
python3 -m venv autoscaling/.venv
autoscaling/.venv/bin/python -m pip install -r autoscaling/requisitos-graficos.txt
saida=$(mktemp -d)
MPLCONFIGDIR="$saida/.matplotlib" autoscaling/.venv/bin/python autoscaling/analisar.py \
    --dados autoscaling/dados/publicados --saida "$saida"
cmp autoscaling/graficos/publicados/comparacao.csv "$saida/comparacao.csv" &&
cmp autoscaling/graficos/publicados/serie-cluster.csv "$saida/serie-cluster.csv" &&
cmp autoscaling/graficos/publicados/serie-pods.csv "$saida/serie-pods.csv" &&
cmp autoscaling/graficos/publicados/eventos.csv "$saida/eventos.csv"
```

Abra os painéis [CPU-bound](autoscaling/graficos/publicados/cpu-bound-comparacao.svg), [IO-bound](autoscaling/graficos/publicados/io-bound-comparacao.svg) e [Memory-bound](autoscaling/graficos/publicados/memory-bound-comparacao.svg) diretamente no repositório. O formulário está pendente do link oficial e da confirmação do grupo.

## Estrutura do repositório

| Caminho | Conteúdo |
|---|---|
| [openstack/01-provisionar-vm.sh](openstack/01-provisionar-vm.sh) | Cria o par de chaves, o security group e a VM |
| [openstack/02-configurar-load-balancer.sh](openstack/02-configurar-load-balancer.sh) | Aponta os listeners do grupo no `poi-atividades` para a VM |
| [vm/instalar-minikube.sh](vm/instalar-minikube.sh) | Instala Docker, kubectl e Minikube na VM e sobe o cluster |
| [k8s/](k8s/) | Manifestos do Kubernetes: namespace e, para cada aplicação, um `*-deployment.yaml` (configuração do workload) e um `*-service.yaml` (exposição) |
| [docs/Atividade-5.1-Infraestrutura-Kubernetes.docx](docs/Atividade-5.1-Infraestrutura-Kubernetes.docx) | Documento de entrega descrevendo as etapas |
| [testar-acesso.sh](testar-acesso.sh) | Testa as três aplicações pelo IP do load balancer |

## Arquitetura

```
Internet ── 150.165.85.77 (floating IP do LB poi-atividades, VIP 10.5.8.242)
              │
              ├─ :10001 TCP  ─► 10.5.9.224:22     SSH da VM
              ├─ :10002 HTTP ─► 10.5.9.224:30001  ─► Service cpu-bound    ─► 2 pods
              ├─ :10003 HTTP ─► 10.5.9.224:30002  ─► Service io-bound     ─► 1 pod + PVC
              └─ :10004 HTTP ─► 10.5.9.224:30003  ─► Service memory-bound ─► 1 pod

VM grupo-2-ahv-k8s-vm (Ubuntu 24.04, general.large: 4 vCPUs, 8 GB, 20 GB)
  └─ Docker ─► container "minikube" (nó único do Kubernetes, 3 vCPUs / 6 GB)
                 portas 30001-30003 publicadas na interface da VM
```

## 1. Criação da VM — [openstack/01-provisionar-vm.sh](openstack/01-provisionar-vm.sh)

Na máquina local, abra a raiz deste repositório. Use a CLI do OpenStack com o plugin Octavia e carregue o OpenRC do projeto do LSD. Ajuste o caminho do OpenRC no exemplo.

```bash
source ~/openrc.sh
bash openstack/01-provisionar-vm.sh
```

1. **Par de chaves:** uma chave Ed25519 é gerada localmente (`~/.ssh/grupo-2-ahv-k8s`) e a parte pública é registrada como `grupo-2-ahv-k8s-key`.
2. **Security group `grupo-2-ahv-k8s-sg`:**
   - TCP 22 (SSH) e ICMP, liberados de qualquer origem.
   - TCP 30001–30003, liberados apenas para a rede `provider` (10.5.8.0/22), de onde vem o tráfego do load balancer. As NodePorts não ficam abertas para outras origens.
3. **VM `grupo-2-ahv-k8s-vm`:**
   - Flavor `general.large`: 4 vCPUs, 8 GB de RAM e 20 GB de disco, o que atende ao mínimo exigido.
   - Imagem `ubuntu-24.04`, rede `provider`.
   - Nesta versão da API, a busca do flavor pelo nome retorna `400 Additional properties are not allowed ('name' was unexpected)`. Por isso o script usa os IDs do flavor e da imagem.

Resultado:

| Campo | Valor |
|---|---|
| ID da VM | `f8a243ee-36c6-4433-8754-69382227602a` |
| IP | 10.5.9.224 |
| Flavor | general.large (4 vCPUs, 8192 MB) |
| SO | Ubuntu 24.04.3 LTS |

![VM grupo-2-ahv-k8s-vm em ACTIVE, com flavor general.large (4 vCPUs, 8 GB), imagem ubuntu-24.04, chave e security group do grupo.](docs/figuras/01-vm-openstack.png)

*Figura 1 — VM grupo-2-ahv-k8s-vm em ACTIVE, com flavor general.large (4 vCPUs, 8 GB), imagem ubuntu-24.04, chave e security group do grupo.*

## 2. Load balancer — [openstack/02-configurar-load-balancer.sh](openstack/02-configurar-load-balancer.sh)

A VM tem IP privado. O acesso externo, inclusive o SSH, passa pelo `poi-atividades`, seguindo a cadeia listener → pool → member. O script reaproveita os listeners e pools do grupo. Ele usa o UUID `57c2b14a-b746-4f34-8719-d0627e409609` (VIP 10.5.8.242) para distinguir o load balancer dos demais.

Na máquina local, com o OpenRC carregado e Python 3 instalado, execute:

```bash
bash openstack/02-configurar-load-balancer.sh
```

O script confere os quatro listeners e seus pools exclusivos antes de alterar qualquer membro. Se o destino já estiver cadastrado e `ACTIVE`, ele o reaproveita. Quando o novo destino fica `ACTIVE`, o script remove somente os destinos obsoletos com o nome exato `grupo-2-ahv-k8s-<app>-member` do pool correspondente. Membros legados com outros nomes exigem identificação manual antes de qualquer remoção.

| Listener | Protocolo/porta | Pool | Member (destino) |
|---|---|---|---|
| `grupo-2-ahv-ssh` | TCP 10001 | `grupo-2-ahv-ssh-pool` | 10.5.9.224:22 |
| `grupo-2-ahv-cpu` | HTTP 10002 | `grupo-2-ahv-cpu-pool` | 10.5.9.224:30001 |
| `grupo-2-ahv-io` | HTTP 10003 | `grupo-2-ahv-io-pool` | 10.5.9.224:30002 |
| `grupo-2-ahv-memory` | HTTP 10004 | `grupo-2-ahv-memory-pool` | 10.5.9.224:30003 |

Acesso SSH à VM:

```bash
ssh -i ~/.ssh/grupo-2-ahv-k8s -p 10001 ubuntu@150.165.85.77
```

![Listeners do grupo no poi-atividades (portas 10001 a 10004) e os members de cada pool, todos apontando para a VM 10.5.9.224.](docs/figuras/02-load-balancer.png)

*Figura 2 — Listeners do grupo no poi-atividades (portas 10001 a 10004) e os members de cada pool, todos apontando para a VM 10.5.9.224.*

## 3. Instalação do Kubernetes com Minikube — [vm/instalar-minikube.sh](vm/instalar-minikube.sh)

Na máquina local, copie o script e execute-o na VM via SSH.

```bash
scp -i ~/.ssh/grupo-2-ahv-k8s -P 10001 vm/instalar-minikube.sh ubuntu@150.165.85.77:~/
ssh -i ~/.ssh/grupo-2-ahv-k8s -p 10001 ubuntu@150.165.85.77 'bash ~/instalar-minikube.sh'
```

O que o script faz:

1. **Docker** (`docker.io`, versão 29.1.3): é o driver do Minikube, ou seja, o nó do cluster roda como um container. O usuário `ubuntu` entra no grupo `docker`, porque o Minikube não deve rodar como root.
2. **kubectl** (v1.37.2) e **Minikube** (v1.39.0): binários oficiais instalados em `/usr/local/bin`.
3. **`minikube start`** com:
   - `--driver=docker`.
   - `--cpus=3 --memory=6144`: sobram 1 vCPU e cerca de 2 GB para o SO e o Docker.
   - `--ports=30001:30001,30002:30002,30003:30003` e `--listen-address=0.0.0.0`. Com o driver docker, as NodePorts existem só no IP interno do container do Minikube (192.168.49.2). Essas opções publicam as três NodePorts na interface da VM, e é assim que o load balancer as alcança. As demais portas do Minikube, como a API do Kubernetes, ficam bloqueadas pelo security group.
4. **Addon `metrics-server`**, para usar `kubectl top`.
5. **Unidade systemd `minikube.service`**: sobe o cluster de novo após um reboot da VM.

Resultado: Kubernetes v1.37.0 com runtime containerd 2.3.4, nó `minikube` em `Ready`.

```bash
minikube status
kubectl get nodes -o wide
```

![Minikube em execução, nó Ready (Kubernetes v1.37.0, containerd) e as NodePorts 30001 a 30003 publicadas na interface da VM.](docs/figuras/03-minikube-cluster.png)

*Figura 3 — Minikube em execução, nó Ready (Kubernetes v1.37.0, containerd) e as NodePorts 30001 a 30003 publicadas na interface da VM.*

## 4. Deploy das aplicações — [k8s/](k8s/)

As imagens foram publicadas no Docker Hub na atividade 4. As três aplicações escutam na porta 8000. Os links para o código apontam para versões no repositório da atividade 2.

| Aplicação | Imagem | Código-fonte |
|---|---|---|
| CPU-bound | `arthurgb469/cpu-bound:atividade-4` | [CPU-bound](https://github.com/POI-2026-2-grupo15/atividade-2/tree/f42e5d24c7df2d59aaa7e1ba6e573fc9ccf6a54d/cpu-bound) |
| IO-bound | `arthurgb469/io-bound:atividade-4` | [IO-bound](https://github.com/POI-2026-2-grupo15/atividade-2/tree/1a1d48c96de9f7c044c2df8d52b2a5498c248b91/io-bound) |
| Memory-bound | `victorxluna/memory-bound:atv4` | [Memory-bound](https://github.com/POI-2026-2-grupo15/atividade-2/tree/cdf684864a15de2ea7d8b8242b9c01e95d8fa01b/memory-bound) |

Na máquina local, transfira os manifestos e abra uma sessão SSH.

```bash
scp -r -i ~/.ssh/grupo-2-ahv-k8s -P 10001 k8s ubuntu@150.165.85.77:~/
ssh -i ~/.ssh/grupo-2-ahv-k8s -p 10001 ubuntu@150.165.85.77
```

Dentro da VM, aplique os manifestos e aguarde os Deployments.

```bash
cd ~
kubectl apply -f k8s/
kubectl -n atividade5 rollout status deploy
kubectl -n atividade5 get deploy,pods,svc,pvc
```

Tudo fica no namespace `atividade5`, isolado dos componentes do sistema.

| Aplicação | Configuração (workload) | Exposição (Service) |
|---|---|---|
| CPU-bound | [01-cpu-bound-deployment.yaml](k8s/01-cpu-bound-deployment.yaml) | [01-cpu-bound-service.yaml](k8s/01-cpu-bound-service.yaml) |
| IO-bound | [02-io-bound-deployment.yaml](k8s/02-io-bound-deployment.yaml) (Deployment + PVC) | [02-io-bound-service.yaml](k8s/02-io-bound-service.yaml) |
| Memory-bound | [03-memory-bound-deployment.yaml](k8s/03-memory-bound-deployment.yaml) | [03-memory-bound-service.yaml](k8s/03-memory-bound-service.yaml) |

![Deployments, pods, Services NodePort e o PVC do IO-bound (Bound, 2Gi) no namespace atividade5, além do consumo de cada pod (kubectl top).](docs/figuras/04-workloads.png)

*Figura 4 — Deployments, pods, Services NodePort e o PVC do IO-bound (Bound, 2Gi) no namespace atividade5, além do consumo de cada pod (kubectl top).*

### Escolhas de workload (justificativa)

| Aplicação | Workload | Réplicas | Recursos (request / limit) | Por quê |
|---|---|---|---|---|
| CPU-bound | Deployment | 2 | CPU 500m / 1, mem 128Mi / 512Mi | API **sem estado**: qualquer réplica atende qualquer requisição. Com 2 pods, o Service distribui a carga e o trabalho de CPU usa mais de um núcleo (o container roda Uvicorn com 1 worker). Com 2 réplicas, a aplicação também continua respondendo se um pod cair. O Deployment é o workload padrão para apps sem estado: faz rolling update e recria pods que falham. |
| IO-bound | Deployment + **PersistentVolumeClaim** (2Gi, `ReadWriteOnce`) | 1 | CPU 250m / 1, mem 128Mi / 512Mi | O PVC mantém o diretório de trabalho `/data` entre recriações do pod. A StorageClass `standard` do Minikube provisiona o volume no disco da VM. Uma réplica com estratégia `Recreate` evita que dois pods escrevam no mesmo volume durante uma atualização e interfiram nas medições. Um Deployment basta porque a aplicação usa um volume compartilhado entre revisões e dispensa identidade estável por pod. |
| Memory-bound | Deployment | 1 | CPU 250m / 1, mem 512Mi / **2Gi** | É sem estado, mas cada requisição consolida CSVs **em memória**. Ganhou o maior limite de memória, para aceitar cargas maiores sem ser morta por OOM. Ficou com 1 réplica, porque várias cópias disputariam a RAM do nó único (6 GB). |

Em todos os casos:

- **Service do tipo NodePort**, com portas fixas 30001, 30002 e 30003, para que os members do load balancer apontem sempre para a mesma porta.
- **Probes:**
  - `readinessProbe`: o Service só envia tráfego a pods prontos.
  - `livenessProbe`: o kubelet reinicia o container se ele travar.
  - Rotas: `/health` na CPU-bound e na IO-bound. A Memory-bound não tem `/health`, então as probes dela usam `/docs`.
- **Requests e limits:** dão ao scheduler a reserva de cada pod (soma dos requests: 1,5 de 3 vCPUs) e impedem que uma aplicação consuma o nó inteiro.

## 5. Verificação do acesso externo

Exemplo de saída do teste executado em uma máquina fora da cloud.

```
$ ./testar-acesso.sh
== CPU-bound (porta 10002)
{"status":"ok"}
{"algorithm":"sha256","data_size_mb":1,"iterations":2,"total_processed_mb":2,...,"digest":"1599677..."}
OK: CPU-bound
== IO-bound (porta 10003)
{"status":"ok"}
{"size_kb":1024,"fsync":true,"write_ms":5.06,"read_ms":4.01,"total_ms":9.08,"verified":true}
OK: IO-bound
== Memory-bound (porta 10004)
{"files_processed":2,"records_received":4,"unique_records":3,"replaced_occurrences":1,...}
OK: Memory-bound
```


![Saída do testar-acesso.sh executado em uma máquina fora da cloud: as três aplicações respondem pelo IP do load balancer.](docs/figuras/05-teste-externo.png)

*Figura 5 — Saída do testar-acesso.sh executado em uma máquina fora da cloud: as três aplicações respondem pelo IP do load balancer.*

Também foi verificado que o Service da CPU-bound distribui as requisições entre as duas réplicas: as requisições `/benchmark` enviadas de fora aparecem divididas entre os dois pods.

![Contagem de requisições /benchmark nos logs de cada réplica da CPU-bound.](docs/figuras/06-balanceamento-cpu.png)

*Figura 6 — Contagem de requisições /benchmark nos logs de cada réplica da CPU-bound.*

Por fim, as páginas de documentação (Swagger) das três APIs, abertas no navegador pelo IP do load balancer:

![CPU-bound em http://150.165.85.77:10002/docs.](docs/figuras/07-navegador-cpu-docs.png)

*Figura 7 — CPU-bound em http://150.165.85.77:10002/docs.*

![IO-bound em http://150.165.85.77:10003/docs.](docs/figuras/08-navegador-io-docs.png)

*Figura 8 — IO-bound em http://150.165.85.77:10003/docs.*

![Memory-bound em http://150.165.85.77:10004/docs.](docs/figuras/09-navegador-memory-docs.png)

*Figura 9 — Memory-bound em http://150.165.85.77:10004/docs.*


## Comandos úteis na VM

```bash
kubectl -n atividade5 get pods -o wide        # estado dos pods
kubectl -n atividade5 logs deploy/io-bound    # logs de uma aplicação
kubectl -n atividade5 scale deploy/cpu-bound --replicas=3
kubectl top pods -n atividade5                # consumo (metrics-server)
minikube dashboard --url                      # painel web (acessar via túnel SSH)
```
