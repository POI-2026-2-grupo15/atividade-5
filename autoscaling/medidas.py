"""Leitura das métricas brutas de carga."""
import gzip
import json
import math
import statistics
from collections import Counter


def percentil(valores, p):
    return sorted(valores)[max(0, math.ceil(len(valores) * p) - 1)] if valores else None


def jsonl(caminho):
    leitor = gzip.open if caminho.suffix == ".gz" else open
    with leitor(caminho, "rt", encoding="utf-8") as arquivo:
        for linha in arquivo:
            yield json.loads(linha)


def carga(pasta, caso):
    contagem = Counter()
    latencias = []
    inicio = None
    segundos = caso["duracao"]
    for linha in jsonl(pasta / "k6.jsonl.gz"):
        if linha["type"] != "Point":
            continue
        metrica, ponto = linha["metric"], linha["data"]
        if metrica == "cenario_inicio_ms":
            inicio = ponto["value"] / 1000
        if (ponto.get("tags") or {}).get("fase") != "medicao":
            continue
        if metrica == "cenario_enviadas":
            contagem["enviadas"] += ponto["value"]
        if metrica == "cenario_latencia_ms":
            contagem[ponto["tags"]["resultado"]] += 1
            latencias.append(ponto["value"])
    if inicio is None or not contagem["enviadas"]:
        raise ValueError("O k6 não registrou o início e o envio na medição")
    enviados = int(contagem["enviadas"])
    respostas = len(latencias)
    erros = respostas - contagem["ok"]
    demanda = caso["rps"] * segundos
    return inicio, {
        "programadas": demanda, "enviadas": enviados, "finalizadas": respostas,
        "nao_enviadas": max(0, demanda - enviados), "sem_resultado": max(0, enviados - respostas),
        "enviadas_rps": enviados / segundos, "vazao_rps": contagem["ok"] / segundos,
        "erro_pct": 100 * erros / respostas if respostas else None, "timeouts": contagem["timeout"],
        "timeouts_pct": 100 * contagem["timeout"] / respostas if respostas else None,
        "p50_ms": statistics.median(latencias) if latencias else None, "p95_ms": percentil(latencias, .95),
        "entrega_pct": 100 * enviados / demanda, "erros_http": contagem["http"],
        "erros_rede": contagem["rede"], "erros_contrato": contagem["contrato"],
    }
