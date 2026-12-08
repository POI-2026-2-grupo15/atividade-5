#!/usr/bin/env python3
"""Gera tabelas e figuras a partir de amostras reais do k6 e do Kubernetes."""
import argparse
import csv
import json
import math
import re
import statistics
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from medidas import carga, jsonl
from experimento import NIVEIS, PASTA, POLITICAS

FATORES = {
    "n": Decimal("1e-9"), "u": Decimal("1e-6"), "m": Decimal("1e-3"), "": Decimal(1),
    "k": Decimal(1000), "M": Decimal(10**6), "G": Decimal(10**9),
    "Ki": Decimal(1024), "Mi": Decimal(1024**2), "Gi": Decimal(1024**3),
}
CORES = {"base": "#6b7280", "hpa-50": "#007c91", "hpa-75": "#2058aa", "vpa-contido": "#af550d", "vpa-amplo": "#954e91"}
ORDEM = ("base", *POLITICAS)


def quantidade(valor, recurso):
    if valor is None:
        return None
    match = re.fullmatch(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)([a-zA-Z]*)", str(valor))
    if not match or match[2] not in FATORES:
        raise ValueError(f"Quantidade Kubernetes desconhecida: {valor}")
    base = Decimal(match[1]) * FATORES[match[2]]
    return float(base * 1000 if recurso == "cpu" else base / 1024**2)


def instante(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def recursos(valores):
    return (quantidade(valores.get("cpu"), "cpu"), quantidade(valores.get("memory"), "memoria"))


def somar(valores):
    return sum(valores) if valores and all(v is not None for v in valores) else None


def janela_segundos(valor):
    partes = re.findall(r"(\d+(?:\.\d+)?)(ns|µs|us|ms|s|m|h)", valor)
    if not partes or "".join(numero + unidade for numero, unidade in partes) != valor:
        raise ValueError(f"Janela do Metrics Server inválida: {valor}")
    base = {"ns": 1e-9, "µs": 1e-6, "us": 1e-6, "ms": 1e-3, "s": 1, "m": 60, "h": 3600}
    return sum(float(numero) * base[unidade] for numero, unidade in partes)


def ler_cluster(caso, amostras, inicio):
    registros, pods, eventos = [], [], {}
    janela_inicio = inicio + caso["aquecimento"]
    janela_fim = janela_inicio + caso["duracao"]
    app = caso["app"]
    baseline = next(c for c in caso["baseline"]["containers"] if c["name"] == app)
    cpu_base, mem_base = recursos(baseline["resources"]["requests"])
    for amostra in amostras:
        if amostra["id"] != caso["id"]:
            raise ValueError("Amostra de cluster pertence a outro cenário")
        rel = instante(amostra["timestamp"]) - inicio
        pod_usage = {m["nome"]: m for m in amostra["metricas"] or []}
        inicio_politica = instante(caso["inicio_politica"])
        registro = {
            "id": caso["id"], "timestamp": amostra["timestamp"], "segundo": rel,
            "fase": "preparo" if rel < 0 else "aquecimento" if rel < caso["aquecimento"]
            else "medicao" if rel < caso["aquecimento"] + caso["duracao"] else "observacao",
            "falhas": ",".join(sorted(k for k in amostra["falhas"]
                                     if k not in {"hpa", "vpa"} or instante(amostra["timestamp"]) >= inicio_politica)),
        }
        dep = amostra.get("deployment") or {}
        for chave in ("replicas_desejadas", "replicas_prontas"):
            registro[chave] = dep.get(chave)
        hpa = amostra.get("hpa") or {}
        registro["hpa_ativo"] = next((c["status"] for c in hpa.get("conditions", [])
                                      if c["type"] == "ScalingActive"), None)
        registro["hpa_limitado"] = next((c["status"] for c in hpa.get("conditions", [])
                                          if c["type"] == "ScalingLimited"), None)
        registro["hpa_utilizacao_pct"] = next((
            m["resource"]["current"].get("averageUtilization") for m in hpa.get("currentMetrics", [])
            if m["type"] == "Resource"), None)
        rec = next((c for c in (amostra.get("vpa") or {}).get("recommendation", {}).get(
            "containerRecommendations", []) if c["containerName"] == app), {})
        registro["cpu_recomendado_m"], registro["mem_recomendada_mib"] = recursos(rec.get("target", {}))
        registro["cpu_sem_limite_m"], registro["mem_sem_limite_mib"] = recursos(rec.get("uncappedTarget", {}))

        atuais = []
        for pod in amostra["pods"] or []:
            container = next((c for c in pod["containers"] if c["name"] == app), None)
            if container is None:
                continue
            requests = container["resources"].get("requests", {})
            limits = container["resources"].get("limits", {})
            uso = pod_usage.get(pod["nome"], {})
            medidor = next((c["usage"] for c in uso.get("containers", []) if c["name"] == app), {})
            cpu, mem = recursos(medidor)
            cpu_req, mem_req = recursos(requests)
            cpu_lim, mem_lim = recursos(limits)
            linha = {
                "id": caso["id"], "timestamp": amostra["timestamp"], "segundo": rel,
                "pod": pod["nome"], "uid": pod["uid"], "fase": pod["fase"], "terminando": pod["terminando"],
                "timestamp_uso": uso.get("timestamp"), "janela_uso": uso.get("janela"),
                "cpu_m": cpu, "mem_mib": mem, "cpu_request_m": cpu_req, "mem_request_mib": mem_req,
                "cpu_limit_m": cpu_lim, "mem_limit_mib": mem_lim,
                "request_diferente_do_original": (cpu_req, mem_req) != (cpu_base, mem_base),
                "vpa_atualizado": bool(pod.get("vpa_atualizado")),
            }
            pods.append(linha)
            if pod["fase"] == "Running" and not pod["terminando"]:
                atuais.append(linha)
        registro["pods_running"] = len(atuais) if amostra["pods"] is not None else None
        registro["pods_com_uso"] = sum(p["cpu_m"] is not None and p["mem_mib"] is not None for p in atuais)
        registro["uso_na_medicao"] = bool(atuais) and all(
            p["timestamp_uso"] and p["janela_uso"]
            and janela_inicio <= instante(p["timestamp_uso"]) - janela_segundos(p["janela_uso"])
            and instante(p["timestamp_uso"]) <= janela_fim
            for p in atuais
        )
        registro["id_amostra_uso"] = ",".join(sorted(f"{p['uid']}@{p['timestamp_uso']}" for p in atuais))
        for chave in ("cpu_m", "mem_mib"):
            registro[chave] = somar([p[chave] for p in atuais])
        registro["vpa_requests_alterados"] = sum(p["request_diferente_do_original"] for p in atuais)
        registro["vpa_admissoes_marcadas"] = sum(p["vpa_atualizado"] for p in atuais)
        estado_completo = registro["pods_running"] is not None and not (
            dep.get("replicas_prontas", 0) > len(atuais)
        )
        for chave in ("cpu_request_m", "mem_request_mib"):
            valores = [p[chave] for p in atuais if p[chave] is not None]
            registro[chave] = statistics.mean(valores) if estado_completo and valores else None
            registro[chave + "_min"] = min(valores) if estado_completo and valores else None
            registro[chave + "_max"] = max(valores) if estado_completo and valores else None
        for evento in amostra["eventos"] or []:
            ultimo = evento["ultimo"] or evento["primeiro"]
            if instante(ultimo) >= inicio_politica:
                eventos[evento["uid"]] = {"id": caso["id"], **evento}
        registros.append(registro)
    return registros, pods, list(eventos.values())


def media(registros, chave):
    valores = [r[chave] for r in registros if r[chave] is not None]
    return statistics.mean(valores) if valores else None


def resumo(caso, http, registros):
    grupo = [r for r in registros if r["fase"] == "medicao"]
    ativos = [r for r in registros if r["fase"] != "preparo"]
    uso_medido = {r["id_amostra_uso"]: r for r in registros if r["uso_na_medicao"]}.values()
    def primeira(chave):
        return next((round(r["segundo"], 2) for r in ativos if r[chave]), None)

    return {
        **{c: caso.get(c) for c in ("id", "app", "politica", "nivel", "grupo", "rps", "duracao",
                                      "repeticao_de", "gerador", "url", "aquecimento", "perfil_comparacao")},
        **http,
        "amostras_cluster": len(grupo),
        "amostras_cpu": sum(r["cpu_m"] is not None for r in uso_medido),
        "amostras_mem": sum(r["mem_mib"] is not None for r in uso_medido),
        "cpu_media_m": media(uso_medido, "cpu_m"), "mem_media_mib": media(uso_medido, "mem_mib"),
        "hpa_metrica_lida": any(r["hpa_ativo"] == "True" and r["hpa_utilizacao_pct"] is not None for r in ativos),
        "hpa_primeira_mudanca_s": next((round(r["segundo"], 2) for r in ativos if
                                       r["replicas_desejadas"] not in (None, caso["replicas_iniciais"])), None)
        if caso["politica"].startswith("hpa-") else None,
        "vpa_primeira_recomendacao_s": primeira("cpu_recomendado_m"),
        "vpa_primeiro_request_alterado_s": primeira("vpa_requests_alterados"),
        "vpa_primeira_admissao_marcada_s": primeira("vpa_admissoes_marcadas"),
    }


def salvar_csv(caminho, linhas):
    if linhas:
        with caminho.open("w", newline="", encoding="utf-8") as arquivo:
            campos = list(dict.fromkeys(chave for linha in linhas for chave in linha))
            escritor = csv.DictWriter(arquivo, fieldnames=campos)
            escritor.writeheader()
            escritor.writerows(linhas)


def figuras(saida, resumos, series):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
                         "axes.axisbelow": True, "grid.color": "#e5e7eb", "font.size": 10,
                         "figure.facecolor": "white", "text.color": "#172638", "svg.fonttype": "none"})

    for app in sorted({r["app"] for r in resumos}):
        dados = [r for r in resumos if r["app"] == app and r["grupo"] == "matriz"]
        if not dados:
            continue
        for nivel in NIVEIS:
            do_nivel = [r for r in dados if r["nivel"] == nivel]
            perfis = {r["perfil_comparacao"] for r in do_nivel if r["politica"] != "base"}
            if len(perfis) > 1:
                print(f"{app}/{nivel}: perfis diferentes. Consulte a coluna perfil_comparacao no CSV.")
                dados = [r for r in dados if r["nivel"] != nivel]
            elif any(r["politica"] == "base" and perfis and r["perfil_comparacao"] not in perfis for r in do_nivel):
                print(f"{app}/{nivel}: a base tem perfil diferente das políticas e é só referência. "
                      "Consulte a coluna perfil_comparacao no CSV.")
        if not dados:
            continue
        presentes = [p for p in ORDEM if any(r["politica"] == p for r in dados)]
        fig, eixos = plt.subplots(2, 3, figsize=(13.5, 7))
        fig.suptitle(f"{app} · comparação por demanda", x=.07, ha="left", fontsize=17, fontweight="bold")
        rotulos = [
            ("p95_ms", "Latência p95 (ms)"), ("vazao_rps", "Vazão bem-sucedida (req/s)"),
            ("erro_pct", "Erros entre finalizadas (%)"), ("cpu_media_m", "Uso médio total de CPU (mCPU)"),
            ("mem_media_mib", "Uso médio total de memória (MiB)"), ("entrega_pct", "Demanda enviada (%)"),
        ]
        for eixo, (chave, titulo) in zip(eixos.flat, rotulos):
            for i, politica in enumerate(presentes):
                x, y = [], []
                for linha in dados:
                    if linha["politica"] == politica and linha[chave] is not None:
                        x.append(NIVEIS.index(linha["nivel"]) + (i - (len(presentes) - 1) / 2) * .14)
                        y.append(linha[chave])
                eixo.scatter(x, y, color=CORES[politica], label=politica, s=48)
            eixo.set_title(titulo, loc="left", fontsize=11)
            eixo.set_xticks(range(len(NIVEIS)), ["Baixa", "Média", "Alta"])
            eixo.set_xlim(-.5, 2.5)
            eixo.set_ylim(bottom=0)
        handles, labels = eixos[0, 0].get_legend_handles_labels()
        fig.legend(handles, labels, ncol=len(presentes), loc="upper right", bbox_to_anchor=(.98, .98), frameon=False)
        taxas = " · ".join(f"{n}: {' / '.join(str(t) for t in sorted({r['rps'] for r in dados if r['nivel'] == n})) or 'sem medição'}"
                           for n in NIVEIS)
        fig.text(.07, .022, f"Demanda solicitada (req/s)  {taxas}     |     Cada ponto corresponde a uma rodada.", fontsize=9)
        fig.tight_layout(rect=(.04, .05, .98, .91))
        fig.savefig(saida / f"{app}-comparacao.svg")
        plt.close(fig)

    for resumo_ in resumos:
        id_ = resumo_["id"]
        dados = series[id_]
        if not dados:
            continue
        fig, eixos = plt.subplots(3, 2, figsize=(13.5, 9), sharex=True)
        fig.suptitle(f"{resumo_['app']} · {resumo_['politica']} · {resumo_['rps']} req/s",
                     x=.07, ha="left", fontsize=17, fontweight="bold")
        x = [r["segundo"] for r in dados]
        grupos = [
            (("replicas_desejadas", "Desejadas"), ("replicas_prontas", "Prontas")),
            (("hpa_utilizacao_pct", "HPA · utilização"),
             ("vpa_requests_alterados", "VPA · pods com requests alterados")),
            (("cpu_m", "Uso total"),),
            (("mem_mib", "Uso total"),),
            (("cpu_request_m", "Request médio por pod"), ("cpu_recomendado_m", "VPA · recomendado por pod")),
            (("mem_request_mib", "Request médio por pod"), ("mem_recomendada_mib", "VPA · recomendado por pod")),
        ]
        titulos = [
            "Réplicas", "Sinal do controlador (%)" if resumo_["politica"].startswith("hpa") else "Pods alterados",
            "Uso de CPU (mCPU)", "Uso de memória (MiB)", "Request de CPU (mCPU)", "Request de memória (MiB)",
        ]
        janela = (resumo_["aquecimento"], resumo_["aquecimento"] + resumo_["duracao"])
        for eixo, chaves, titulo in zip(eixos.flat, grupos, titulos):
            eixo.axvspan(*janela, color="#ecf3fb", zorder=0)
            eixo.set_title(titulo, loc="left", fontsize=11)
            tem_linha = False
            for (chave, legenda), cor in zip(chaves, ("#007c91", "#af550d")):
                y = [d[chave] if d[chave] is not None else math.nan for d in dados]
                if any(math.isfinite(v) for v in y):
                    linestyle = "--" if "recomendad" in chave else "-"
                    eixo.plot(x, y, marker=".", linestyle=linestyle, color=cor, label=legenda, drawstyle="steps-post")
                    tem_linha = True
                if chave in {"cpu_request_m", "mem_request_mib"}:
                    baixo = [d[chave + "_min"] if d[chave + "_min"] is not None else math.nan for d in dados]
                    alto = [d[chave + "_max"] if d[chave + "_max"] is not None else math.nan for d in dados]
                    eixo.fill_between(x, baixo, alto, alpha=.22, color=cor, step="post")
            if tem_linha:
                eixo.legend(loc="best", frameon=False, fontsize=9)
            else:
                eixo.text(.5, .5, "Sem amostras", transform=eixo.transAxes, ha="center")
            eixo.set_ylim(bottom=0)
        for eixo in eixos[-1]:
            eixo.set_xlabel("Segundos desde o início da carga")
        fig.text(.07, .02, f"{id_}     |     A área azul indica a janela de medição de latência e vazão.", fontsize=9)
        fig.tight_layout(rect=(.04, .05, .98, .93))
        fig.savefig(saida / f"{id_}-serie.svg")
        plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dados", type=Path, default=PASTA / "dados/runs")
    parser.add_argument("--saida", type=Path, default=PASTA / "graficos/gerados")
    parser.add_argument("--so-csv", action="store_true")
    args = parser.parse_args()
    resumos, series, todos_pods, todos_eventos = [], {}, [], []
    ignorados = []
    for caminho in sorted(args.dados.glob("*/cenario.json")):
        caso = json.loads(caminho.read_text())
        if caso["status"] != "completo":
            ignorados.append(f"{caso['id']} ({caso['status']})")
            continue
        try:
            inicio, http = carga(caminho.parent, caso)
            serie, pods, eventos = ler_cluster(caso, jsonl(caminho.parent / "cluster.jsonl"), inicio)
        except (OSError, EOFError, ValueError, KeyError) as erro:
            ignorados.append(f"{caso['id']} ({erro})")
            continue
        resumos.append(resumo(caso, http, serie))
        series[caso["id"]] = serie
        todos_pods.extend(pods)
        todos_eventos.extend(eventos)
    if ignorados:
        print("Rodadas incompletas excluídas da comparação: " + ", ".join(ignorados))
    if not resumos:
        parser.exit(2, "Nenhuma rodada completa para produzir resultados.\n")
    args.saida.mkdir(parents=True, exist_ok=True)
    salvar_csv(args.saida / "comparacao.csv", resumos)
    salvar_csv(args.saida / "serie-cluster.csv", [r for serie in series.values() for r in serie])
    salvar_csv(args.saida / "serie-pods.csv", todos_pods)
    salvar_csv(args.saida / "eventos.csv", todos_eventos)
    if not args.so_csv:
        figuras(args.saida, resumos, series)
    print(f"{len(resumos)} rodada(s) completa(s). Saída em {args.saida}")


if __name__ == "__main__":
    main()
