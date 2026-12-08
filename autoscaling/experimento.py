#!/usr/bin/env python3
"""Renderiza políticas, executa cenários k6 e restaura os workloads."""
import argparse
import fcntl
import hashlib
import itertools
import json
import os
import random
import re
import signal
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from cluster import ANOTACAO, RECURSOS, Kube, agora, coletar, deployment_resumo, escrever, objeto_restauravel
from medidas import carga as verificar_carga

PASTA = Path(__file__).resolve().parent
POLITICAS = ("hpa-50", "hpa-75", "vpa-contido", "vpa-amplo")
NIVEIS = ("baixa", "media", "alta")


def carregar_config(caminho=None):
    caminho = caminho or PASTA.parent / "k8s/autoscaling/politicas.json"
    config = json.loads(Path(caminho).read_text())
    if set(config) != {"cpu-bound", "io-bound", "memory-bound"}:
        raise ValueError("O plano precisa conter as três aplicações")
    for app, perfil in config.items():
        taxas = [perfil["rps"][nivel] for nivel in NIVEIS]
        if any(type(taxa) is not int or taxa <= 0 for taxa in taxas) or taxas != sorted(set(taxas)):
            raise ValueError(f"{app}: informe taxas inteiras, positivas e crescentes")
    return config


def cenarios(config, semente, politicas=POLITICAS):
    matriz = list(itertools.product(config, politicas, NIVEIS))
    random.Random(semente).shuffle(matriz)
    return matriz


def manifesto(config, namespace, app, politica, nome, replicas=None):
    tipo = politica.split("-", 1)[0]
    if politica not in POLITICAS:
        raise ValueError(f"Política desconhecida: {politica}")
    caminho = PASTA.parent / f"k8s/autoscaling/{tipo}.json"
    obj = json.loads(caminho.read_text())
    obj["metadata"] = {"name": nome, "namespace": namespace, "labels": {"experimento": "atividade5-grupo2"}}
    spec, perfil = obj["spec"], config[app]
    if tipo == "hpa":
        hpa = perfil["hpa"]
        replicas = replicas if replicas is not None else (2 if app == "cpu-bound" else 1)
        if not 1 <= replicas < hpa["max_replicas"]:
            raise ValueError(f"{app}: revise o máximo HPA para a quantidade inicial de réplicas")
        spec["scaleTargetRef"]["name"] = app
        spec.update(minReplicas=replicas, maxReplicas=hpa["max_replicas"], metrics=[{
            "type": "Resource", "resource": {"name": hpa["metrica"], "target": {
                "type": "Utilization", "averageUtilization": hpa["alvos"][politica],
            }},
        }])
    else:
        spec["targetRef"]["name"] = app
        spec["resourcePolicy"]["containerPolicies"][0].update(
            containerName=app, minAllowed=perfil["vpa"]["min"], maxAllowed=perfil["vpa"]["max"][politica],
        )
    return obj


def base_url(args, app, perfil):
    base = args.url if getattr(args, "app", None) == app else None
    base = base or getattr(args, "urls_salvas", {}).get(app) or f"http://127.0.0.1:{perfil['node_port']}"
    parsed = urlsplit(base)
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username
            or parsed.password or parsed.query or parsed.fragment):
        raise ValueError("Use uma URL base HTTP(S) sem credenciais, parâmetros ou fragmento")
    return base.rstrip("/")


def checar_saude(args, config, app):
    with urllib.request.urlopen(base_url(args, app, config[app]) + config[app]["rota_saude"], timeout=10) as resp:
        if resp.status // 100 != 2:
            raise RuntimeError(f"{app}: saúde HTTP {resp.status}")


def rodada(args, kube, config, estado, caminho, app, politica, nivel):
    perfil = config[app]
    original = estado["originais"][app]
    replicas = original["deployment"]["spec"]["replicas"]
    id_ = f"a5-{app}-{politica}-{nivel}-{uuid.uuid4().hex[:8]}"
    pasta = args.dados / id_
    pasta.mkdir(parents=True, exist_ok=False)
    carga = {
        "app": app, "url": base_url(args, app, perfil) + perfil["rota"],
        "corpo": perfil.get("corpo"), "linhas": perfil.get("linhas_por_csv"),
        "rps": getattr(args, "rps", None) or perfil["rps"][nivel],
        "aquecimento": args.aquecimento, "duracao": args.duracao,
        "timeout": args.timeout, "vus": args.vus, "sonda": False,
    }
    cmd = ["k6", "run", "--quiet", "--no-color", "--no-usage-report"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("K6_")}
    caso = {
        "id": id_, "politica": politica, "nivel": nivel, **carga, "contexto": args.contexto,
        "namespace": args.namespace, "gerador": args.gerador, "amostra_s": args.amostra,
        "estabilizacao_s": args.estabilizacao, "observacao_s": args.observacao, "replicas_iniciais": replicas,
        "grupo": args.grupo, "repeticao_de": getattr(args, "repeticao_de", None),
        "k6": subprocess.check_output(["k6", "version"], text=True).strip(),
        "baseline": deployment_resumo(original["deployment"]),
        "revisao_git": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=PASTA, text=True).strip(),
        "inicio_preparo": agora(), "status": "sonda",
    }
    comparavel = {c: v for c, v in carga.items() if c != "sonda"}
    comparavel.update(gerador=args.gerador, k6=caso["k6"], baseline=caso["baseline"]["containers"], replicas=replicas,
                      metrica_hpa=perfil["hpa"]["metrica"], namespace_uid=estado["namespace_uid"],
                      estabilizacao=args.estabilizacao, observacao=args.observacao, amostra=args.amostra)
    caso["perfil_comparacao"] = hashlib.sha256(json.dumps(comparavel, sort_keys=True).encode()).hexdigest()[:12]
    escrever(pasta / "cenario.json", caso)
    print(f"{agora()} {id_} {carga['rps']} req/s", flush=True)
    env["PERFIL_ATIVIDADE5"] = json.dumps(carga | {"sonda": True, "aquecimento": 0, "duracao": 1, "rps": 1, "vus": 1})
    with (pasta / "sonda.log").open("w") as log:
        subprocess.run(cmd + [str(PASTA / "carga.js")], env=env, stdout=log, stderr=subprocess.STDOUT,
                       check=True, timeout=args.timeout + 30)
    caso["status"] = "preparo"
    escrever(pasta / "cenario.json", caso)
    obj = None if politica == "base" else manifesto(config, kube.namespace, app, politica, id_, replicas)
    if obj:
        escrever(pasta / "politica.json", obj)

    if app not in estado["tocados"]:
        estado["tocados"].append(app)
        escrever(caminho, estado)
        for anterior in original["autoscalers"]:
            kube.remover(anterior["kind"], anterior["metadata"]["name"])
    kube.reiniciar(app, replicas, id_)
    kube.esperar_metricas(app, app)
    time.sleep(args.estabilizacao)
    checar_saude(args, config, app)

    def gravar(banco):
        banco.write(json.dumps(coletar(kube, caso), ensure_ascii=False) + "\n")
        banco.flush()

    with (pasta / "cluster.jsonl").open("w") as banco:
        gravar(banco)
        caso["inicio_politica"] = agora()
        if obj:
            tipo = politica.split("-", 1)[0]
            estado["politicas"][app] = [RECURSOS[tipo], id_]
            escrever(caminho, estado)
            kube.aplicar(obj, "create")
        caso["status"] = "carga"
        escrever(pasta / "cenario.json", caso)
        env["PERFIL_ATIVIDADE5"] = json.dumps(carga)
        with (pasta / "k6.log").open("w") as log:
            processo = subprocess.Popen(
                cmd + ["--log-output=none", "--out", f"json={pasta / 'k6.jsonl.gz'}", str(PASTA / "carga.js")],
                env=env, stdout=log, stderr=subprocess.STDOUT,
            )
            try:
                limite = time.monotonic() + args.aquecimento + args.duracao + args.timeout + 120
                while processo.poll() is None:
                    if time.monotonic() >= limite:
                        raise RuntimeError(f"{id_}: k6 excedeu o tempo previsto")
                    inicio = time.monotonic()
                    gravar(banco)
                    try:
                        processo.wait(timeout=max(0, args.amostra - (time.monotonic() - inicio)))
                    except subprocess.TimeoutExpired:
                        pass
                caso["fim_carga"] = agora()
                caso["k6_status"] = processo.returncode
                if processo.returncode:
                    raise RuntimeError(f"{id_}: k6 saiu com {processo.returncode}; consulte {pasta / 'k6.log'}")
            finally:
                if processo.poll() is None:
                    processo.terminate()
                    try:
                        processo.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        processo.kill()
                        processo.wait()
                escrever(pasta / "cenario.json", caso)
        fim = time.monotonic() + args.observacao
        gravar(banco)
        while time.monotonic() < fim:
            time.sleep(min(args.amostra, max(0, fim - time.monotonic())))
            gravar(banco)
    if obj:
        kube.remover(*estado["politicas"][app])
        del estado["politicas"][app]
        escrever(caminho, estado)
    try:
        verificar_carga(pasta, caso)
    except (OSError, EOFError, ValueError, KeyError) as erro:
        caso.update(status="falha-dados", diagnostico=str(erro))
        escrever(pasta / "cenario.json", caso)
        raise RuntimeError(f"{id_}: k6 não produziu dados utilizáveis: {erro}") from erro
    kube.reiniciar(app, replicas, id_ + "-fim")
    caso.update(status="completo", fim=agora())
    escrever(pasta / "cenario.json", caso)


def restaurar(args, kube, config, estado, caminho):
    erros = []
    for app in estado["tocados"][:]:
        erros_app = []
        try:
            if app in estado["politicas"]:
                kube.remover(*estado["politicas"][app])
                del estado["politicas"][app]
                escrever(caminho, estado)
        except (OSError, subprocess.SubprocessError, RuntimeError) as erro:
            erros.append(f"{app}: falha ao remover política experimental: {erro}")
            continue

        original = estado["originais"][app]

        def repor_autoscaler(anterior):
            try:
                tipo = anterior["kind"]
                nome = anterior["metadata"]["name"]
                presentes = [a for a in kube.lista(tipo) if a["metadata"]["name"] == nome]
                if not presentes:
                    kube.aplicar(objeto_restauravel(anterior), "create")
                elif presentes[0]["spec"] != anterior["spec"]:
                    raise RuntimeError(f"{nome}: autoscaler original presente com configuração divergente")
            except (OSError, subprocess.SubprocessError, RuntimeError) as erro:
                erros_app.append(str(erro))

        for anterior in original["autoscalers"]:
            if anterior["kind"] == "VerticalPodAutoscaler":
                repor_autoscaler(anterior)
        try:
            spec = original["deployment"]["spec"]
            atual = kube.get("deployment", app)["spec"]
            marca = spec["template"]["metadata"].get("annotations", {}).get(ANOTACAO)
            if (atual["template"]["metadata"].get("annotations", {}).get(ANOTACAO) != marca
                    or atual["replicas"] != spec["replicas"]):
                kube.patch(app, {"replicas": spec["replicas"], "template": {"metadata": {"annotations": {ANOTACAO: marca}}}})
            verificado = kube.get("deployment", app)["spec"]
            if verificado["template"]["spec"] != spec["template"]["spec"]:
                raise RuntimeError(f"{app}: pod template divergiu da configuração original")
        except (OSError, subprocess.SubprocessError, RuntimeError) as erro:
            erros_app.append(str(erro))
        for anterior in original["autoscalers"]:
            if anterior["kind"] == "HorizontalPodAutoscaler":
                repor_autoscaler(anterior)
        if erros_app:
            erros.extend(f"{app}: {erro}" for erro in erros_app)
        else:
            estado["tocados"].remove(app)
            escrever(caminho, estado)

    saude = {}
    for app in config:
        try:
            kube.aguardar(app)
            checar_saude(args, config, app)
            saude[app] = deployment_resumo(kube.get("deployment", app))
        except (OSError, subprocess.SubprocessError, RuntimeError) as erro:
            erros.append(f"Saúde {app}: {erro}")

    args.dados.mkdir(parents=True, exist_ok=True)
    escrever(args.dados / f"restauracao-{estado['id']}.json", {"timestamp": agora(), "saude": saude, "falhas": erros})
    if erros:
        raise RuntimeError(f"Recuperação pendente em {caminho}: " + " | ".join(erros))
    caminho.replace(caminho.with_name(f"original-{estado['id']}.json"))
    print("Configuração original restaurada. Deployments, EndpointSlices e HTTP verificados.")


def executar(args, config, matriz):
    kube = Kube(args.contexto, args.namespace)
    chave = hashlib.sha256(f"{args.contexto}/{args.namespace}".encode()).hexdigest()[:16]
    args.privado.mkdir(mode=0o700, parents=True, exist_ok=True)
    arquivo = args.privado / f"estado-{chave}.json"
    trava = args.privado / f"estado-{chave}.lock"
    with trava.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        uid = kube.get("namespace", args.namespace)["metadata"]["uid"]
        if args.acao == "restaurar":
            estado = json.loads(arquivo.read_text())
            if estado["namespace_uid"] != uid:
                raise RuntimeError("Namespace atual diferente do inventário salvo")
            args.urls_salvas = estado.get("urls", {})
            restaurar(args, kube, config, estado, arquivo)
            return
        if arquivo.exists():
            raise RuntimeError(f"Há recuperação pendente em {arquivo}; use restaurar")
        if any(p.startswith("vpa-") for _, p, _ in matriz) and "vpa" not in kube.tipos():
            raise RuntimeError("API do VPA indisponível; execute o preflight e a instalação")
        originais = kube.salvar_originais(config)
        kube.preflight(originais, config)
        if any(app == "io-bound" and p.startswith("hpa-") for app, p, _ in matriz):
            pvc = kube.get("pvc", "io-bound-data")
            nos = [n for n in kube.lista("nodes") if not n["spec"].get("unschedulable")
                   and any(c["type"] == "Ready" and c["status"] == "True" for c in n["status"]["conditions"])]
            if (pvc["status"]["phase"] != "Bound" or "ReadWriteOncePod" in pvc["spec"]["accessModes"]
                    or ("ReadWriteMany" not in pvc["spec"]["accessModes"] and len(nos) != 1)):
                raise RuntimeError("O HPA de IO exige confirmar que as réplicas podem montar o PVC simultaneamente")
        for app in config:
            checar_saude(args, config, app)
        for app, politica, _ in matriz:
            if politica != "base":
                manifesto(config, args.namespace, app, politica, "preflight", originais[app]["deployment"]["spec"]["replicas"])
        estado = {
            "id": uuid.uuid4().hex[:12], "namespace_uid": uid, "originais": originais,
            "timestamp": agora(), "tocados": [], "politicas": {},
            "urls": {app: base_url(args, app, perfil) for app, perfil in config.items()},
        }
        args.dados.mkdir(parents=True, exist_ok=True)
        escrever(args.dados / f"plano-{estado['id']}.json", {
            "timestamp": agora(), "semente": args.semente, "cenarios": matriz, "perfil": config,
            "aplicacoes_originais": {
                app: {
                    "deployment": deployment_resumo(dados["deployment"]),
                    "pods": dados["pods"],
                    "autoscalers": [{
                        "kind": obj["kind"], "name": obj["metadata"]["name"], "spec": obj["spec"],
                    } for obj in dados["autoscalers"]],
                }
                for app, dados in originais.items()
            },
            "kubernetes": json.loads(kube.kubectl("version", "-o", "json")),
            "nos": [{
                "nome": n["metadata"]["name"], "capacity": n["status"]["capacity"],
                "allocatable": n["status"]["allocatable"],
            } for n in kube.lista("nodes")],
        })
        escrever(arquivo, estado)
        try:
            for item in matriz:
                rodada(args, kube, config, estado, arquivo, *item)
        finally:
            restaurar(args, kube, config, estado, arquivo)


def inteiro_positivo(valor):
    numero = int(valor)
    if numero < 1:
        raise argparse.ArgumentTypeError("Informe um inteiro positivo")
    return numero


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--contexto")
    parser.add_argument("--namespace", default="atividade5")
    parser.add_argument("--dados", type=Path, default=PASTA / "dados/runs")
    parser.add_argument("--privado", type=Path, default=PASTA / "privado")
    parser.add_argument("--url", help="URL base para uma aplicação apenas")
    parser.add_argument("--gerador", default="VM via loopback NodePort")
    parser.add_argument("--duracao", type=inteiro_positivo, default=480)
    parser.add_argument("--aquecimento", type=int, default=60)
    parser.add_argument("--observacao", type=int, default=75)
    parser.add_argument("--estabilizacao", type=int, default=30)
    parser.add_argument("--amostra", type=inteiro_positivo, default=15)
    parser.add_argument("--timeout", type=inteiro_positivo, default=10)
    parser.add_argument("--vus", type=inteiro_positivo, default=64)
    parser.add_argument("--semente", type=int, default=15)
    parser.add_argument("--grupo", choices=("piloto", "matriz"), default="matriz")
    comandos = parser.add_subparsers(dest="acao", required=True)
    for acao in ("render", "rodar"):
        sub = comandos.add_parser(acao)
        sub.add_argument("app", choices=("cpu-bound", "io-bound", "memory-bound"))
        sub.add_argument("politica", choices=POLITICAS if acao == "render" else (*POLITICAS, "base"))
        if acao == "render":
            sub.add_argument("--nome")
            sub.add_argument("--replicas", type=inteiro_positivo)
        else:
            sub.add_argument("nivel", choices=NIVEIS)
            sub.add_argument("--rps", type=inteiro_positivo)
            sub.add_argument("--repeticao-de")
    bateria = comandos.add_parser("bateria")
    bateria.add_argument("--listar", action="store_true")
    bateria.add_argument("--politicas", nargs="+", choices=(*POLITICAS, "base"), default=POLITICAS,
                         help="Executa apenas estas políticas, na ordem definida pela semente")
    comandos.add_parser("restaurar")
    args = parser.parse_args()
    config = carregar_config(args.config)
    if args.acao == "render":
        print(json.dumps(manifesto(config, args.namespace, args.app, args.politica,
                                   args.nome or f"a5-{args.app}-{args.politica}", args.replicas), indent=2))
        return
    if args.acao == "bateria":
        politicas = tuple(p for p in (*POLITICAS, "base") if p in args.politicas)
        matriz = cenarios(config, args.semente, politicas)
    else:
        matriz = []
    if args.acao == "bateria" and args.listar:
        for app, politica, nivel in matriz:
            print(f"{app}\t{politica}\t{nivel}\t{config[app]['rps'][nivel]}")
        return
    if args.acao == "rodar":
        matriz = [(args.app, args.politica, args.nivel)]
    if (not args.contexto or min(args.aquecimento, args.estabilizacao, args.observacao) < 0
            or (args.url and args.acao != "rodar") or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", args.namespace)):
        parser.error("Informe --contexto, durações válidas e use --url somente com rodar")
    if args.acao == "rodar" and args.rps is not None and args.grupo != "piloto":
        parser.error("Use --grupo piloto para taxa avulsa")
    os.umask(0o077)
    executar(args, config, matriz)


def tratar_terminacao(*_):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, tratar_terminacao)
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, KeyboardInterrupt) as erro:
        print(f"Interrompido: {erro or 'sinal recebido'}", file=sys.stderr)
        sys.exit(1)
