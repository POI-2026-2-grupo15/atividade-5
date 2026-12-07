"""Operações Kubernetes e coleta do experimento."""
import json
import subprocess
import time
from datetime import datetime, timezone

RECURSOS = {"hpa": "horizontalpodautoscalers", "vpa": "verticalpodautoscalers"}
ANOTACAO = "atividade5.grupo15/rodada"


def agora():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def escrever(path, dados):
    temporario = path.with_suffix(path.suffix + ".tmp")
    temporario.write_text(json.dumps(dados, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporario.replace(path)


class Kube:
    def __init__(self, contexto, namespace):
        self.contexto = contexto
        self.namespace = namespace

    def kubectl(self, *args, entrada=None, timeout=35):
        comando = [
            "kubectl", "--context", self.contexto, "--namespace", self.namespace,
            f"--request-timeout={timeout - 5}s", *args,
        ]
        processo = subprocess.run(
            comando, input=entrada, text=True, capture_output=True, check=False, timeout=timeout,
        )
        if processo.returncode:
            raise RuntimeError(f"kubectl {' '.join(args[:3])}: {processo.stderr.strip()}")
        return processo.stdout

    def get(self, *args):
        return json.loads(self.kubectl("get", *args, "-o", "json"))

    def lista(self, *args):
        return self.get(*args)["items"]

    def tipos(self):
        tipos = self.kubectl("api-resources", "--api-group=autoscaling.k8s.io", "-o", "name")
        return ["hpa", "vpa"] if "verticalpodautoscalers.autoscaling.k8s.io" in tipos.split() else ["hpa"]

    def salvar_originais(self, apps):
        tipos = self.tipos()
        originais = {
            app: {
                "deployment": self.get("deployment", app),
                "pods": self.pods_resumo(app),
                "autoscalers": [],
            }
            for app in apps
        }
        for tipo in tipos:
            for obj in self.lista(RECURSOS[tipo]):
                alvo = obj["spec"]["scaleTargetRef" if tipo == "hpa" else "targetRef"]
                if alvo["kind"] == "Deployment" and alvo["name"] in originais:
                    originais[alvo["name"]]["autoscalers"].append(obj)
        return originais

    def aplicar(self, obj, comando="apply"):
        return self.kubectl(comando, "-f", "-", entrada=json.dumps(obj))

    def remover(self, tipo, nome):
        self.kubectl("delete", tipo, nome, "--ignore-not-found", "--timeout=30s", timeout=40)

    def patch(self, app, spec):
        self.kubectl("patch", "deployment", app, "--type=merge", "-p", json.dumps({"spec": spec}))

    def reiniciar(self, app, replicas, marca):
        self.patch(app, {"replicas": replicas, "template": {"metadata": {"annotations": {ANOTACAO: marca}}}})
        self.aguardar(app, replicas, marca)

    def aguardar(self, app, replicas=None, marca=None):
        self.kubectl("rollout", "status", f"deployment/{app}", "--timeout=180s", timeout=195)
        limite = time.monotonic() + 100
        while time.monotonic() < limite:
            dep = self.get("deployment", app)
            esperado = dep["spec"]["replicas"] if replicas is None else replicas
            pods = self.lista("pods", "-l", f"app={app}")
            slices = self.lista("endpointslices", "-l", f"kubernetes.io/service-name={app}")
            prontos = {
                ep["targetRef"]["uid"]
                for item in slices for ep in item["endpoints"]
                if ep.get("conditions", {}).get("ready") is True and ep.get("targetRef", {}).get("uid")
            }
            if esperado > 0 and len(pods) == esperado and all(
                p["metadata"]["uid"] in prontos
                and not p["metadata"].get("deletionTimestamp")
                and (replicas is None or p["metadata"].get("annotations", {}).get(ANOTACAO) == marca)
                for p in pods
            ):
                return
            time.sleep(3)
        raise RuntimeError(f"{app}: réplicas/EndpointSlices não estabilizaram")

    def metricas(self):
        caminho = f"/apis/metrics.k8s.io/v1beta1/namespaces/{self.namespace}/pods"
        return json.loads(self.kubectl("get", "--raw", caminho))["items"]

    def pods_resumo(self, app):
        return [
            {
                "nome": p["metadata"]["name"], "uid": p["metadata"]["uid"],
                "criado": p["metadata"].get("creationTimestamp"),
                "terminando": p["metadata"].get("deletionTimestamp"),
                "vpa_observado": p["metadata"].get("annotations", {}).get("vpaObservedContainers"),
                "vpa_atualizado": p["metadata"].get("annotations", {}).get("vpaUpdates"),
                "fase": p["status"].get("phase"), "no": p["spec"].get("nodeName"),
                "containers": [{"name": c["name"], "resources": c.get("resources", {})}
                               for c in p["spec"]["containers"]],
                "status_containers": [
                    {k: v for k, v in status.items() if k in {
                        "name", "ready", "restartCount", "state", "lastState", "allocatedResources", "resources",
                    }}
                    for status in p["status"].get("containerStatuses", [])
                ],
            }
            for p in self.lista("pods", "-l", f"app={app}")
        ]

    def esperar_metricas(self, app, container):
        limite = time.monotonic() + 120
        diagnostico = "CPU/memória ainda sem amostras para os pods atuais"
        while time.monotonic() < limite:
            try:
                nomes = {p["metadata"]["name"] for p in self.lista("pods", "-l", f"app={app}")}
                disponiveis = {
                    m["metadata"]["name"] for m in self.metricas()
                    if any(c["name"] == container and {"cpu", "memory"} <= c["usage"].keys()
                           for c in m["containers"])
                }
                if nomes and nomes <= disponiveis:
                    return
            except RuntimeError as erro:
                diagnostico = str(erro)
            time.sleep(5)
        raise RuntimeError(f"{app}: {diagnostico}")

    def preflight(self, originais, config):
        self.kubectl("get", "--raw", "/readyz")
        self.metricas()
        for app, dados in originais.items():
            spec = dados["deployment"]["spec"]
            if spec["selector"].get("matchLabels", {}).get("app") != app:
                raise RuntimeError(f"{app}: seletor do Deployment difere do manifesto esperado")
            containers = spec["template"]["spec"]["containers"]
            if len(containers) != 1 or containers[0]["name"] != app:
                raise RuntimeError(f"{app}: revisão de política necessária para a composição atual dos containers")
            resources = containers[0].get("resources", {})
            for categoria in ("requests", "limits"):
                if not {"cpu", "memory"} <= resources.get(categoria, {}).keys():
                    raise RuntimeError(f"{app}: CPU e memória devem estar definidos em {categoria}")
            service = self.get("service", app)["spec"]
            esperado = config[app]["node_port"]
            if service.get("selector", {}).get("app") != app or esperado not in [
                port.get("nodePort") for port in service["ports"]
            ]:
                raise RuntimeError(f"{app}: Service diverge do seletor ou NodePort configurado")
            self.aguardar(app)


def deployment_resumo(obj):
    spec = obj["spec"]
    status = obj.get("status", {})
    return {
        "replicas_desejadas": spec["replicas"],
        "replicas_prontas": status.get("readyReplicas", 0),
        "replicas_disponiveis": status.get("availableReplicas", 0),
        "containers": [
            {"name": c["name"], "image": c["image"], "resources": c.get("resources", {})}
            for c in spec["template"]["spec"]["containers"]
        ],
    }


def objeto_restauravel(obj):
    metadados = {k: v for k, v in obj["metadata"].items() if k in {
        "name", "namespace", "labels", "annotations", "ownerReferences", "finalizers",
    }}
    return {"apiVersion": obj["apiVersion"], "kind": obj["kind"], "metadata": metadados, "spec": obj["spec"]}


def coletar(kube, caso):
    app = caso["app"]
    amostra = {"timestamp": agora(), "id": caso["id"], "falhas": {}}

    def ler(chave, consulta):
        try:
            amostra[chave] = consulta()
        except (RuntimeError, subprocess.TimeoutExpired) as erro:
            amostra["falhas"][chave] = str(erro)
            amostra[chave] = None

    ler("deployment", lambda: deployment_resumo(kube.get("deployment", app)))

    ler("pods", lambda: kube.pods_resumo(app))
    nomes = {p["nome"] for p in amostra["pods"] or []}
    ler("metricas", lambda: [
        {"nome": m["metadata"]["name"], "timestamp": m["timestamp"], "janela": m["window"],
         "containers": m["containers"]}
        for m in kube.metricas() if m["metadata"]["name"] in nomes
    ])
    nomes_eventos = nomes | {app, caso["id"]}
    ler("eventos", lambda: [
        {
            "uid": e["metadata"]["uid"], "objeto": e["involvedObject"]["name"],
            "tipo_objeto": e["involvedObject"]["kind"], "motivo": e.get("reason"),
            "tipo": e.get("type"), "mensagem": e.get("message"), "contagem": e.get("count"),
            "primeiro": e.get("firstTimestamp") or e.get("eventTime") or e["metadata"]["creationTimestamp"],
            "ultimo": e.get("series", {}).get("lastObservedTime") or e.get("lastTimestamp") or e.get("eventTime"),
        }
        for e in kube.lista("events")
        if e["involvedObject"]["name"] in nomes_eventos or (
            e["involvedObject"]["kind"] in {"ReplicaSet", "Pod"}
            and e["involvedObject"]["name"].startswith(app + "-")
        )
    ])
    tipo = caso["politica"].split("-", 1)[0]
    if tipo in RECURSOS and "inicio_politica" in caso:
        ler(tipo, lambda: kube.get(RECURSOS[tipo], caso["id"]).get("status", {}))
    amostra["fim_coleta"] = agora()
    return amostra
