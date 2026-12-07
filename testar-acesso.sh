#!/usr/bin/env bash
# Testa as três aplicações pelo IP público do load balancer poi-atividades.
set -euo pipefail
LB=${LB:-150.165.85.77}
command -v python3 >/dev/null || { echo "Instale o Python 3 para verificar as respostas JSON." >&2; exit 1; }
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
falhas=0

verificar_json() {
  local url=$1 esperado=$2 resposta
  shift 2
  resposta=$(curl -fsS --connect-timeout 5 --max-time 15 "$@" "$url") || return 1
  printf '%s\n' "$resposta"
  python3 -c '
import json
import sys

url, esperado = sys.argv[1:]
try:
    resposta = json.load(sys.stdin)
    if not isinstance(resposta, dict):
        raise ValueError("esperava um objeto JSON")
    for chave, valor in json.loads(esperado).items():
        obtido = resposta.get(chave)
        if type(obtido) is not type(valor) or obtido != valor:
            raise ValueError(f"{chave}: esperado {valor!r}, recebido {obtido!r}")
except ValueError as erro:
    sys.exit(f"{url}: {erro}")
' "$url" "$esperado" <<< "$resposta"
}

testar_aplicacao() {
  local nome=$1 porta=$2 health=$3 rota=$4 esperado=$5 falhou=0
  shift 5
  local base="http://$LB:$porta"
  printf '== %s (porta %s)\n' "$nome" "$porta"
  if [[ "$health" == "sim" ]]; then
    verificar_json "$base/health" '{"status":"ok"}' || falhou=1
  fi
  verificar_json "$base/$rota" "$esperado" "$@" || falhou=1
  if (( falhou )); then
    printf 'FALHOU: %s\n' "$nome" >&2
    falhas=$((falhas + 1))
  else
    printf 'OK: %s\n' "$nome"
  fi
}

printf 'id,name,email,description\n1,Ana,ana@ex.com,a\n2,Bia,bia@ex.com,b\n' > "$TMP/a.csv"
printf 'id,name,email,description\n2,Bia,bia@ex.com,b\n3,Caio,caio@ex.com,c\n' > "$TMP/b.csv"

testar_aplicacao CPU-bound 10002 sim benchmark \
  '{"algorithm":"sha256","iterations":2,"total_processed_mb":2,"digest":"159967700b653cc4d21e8ceadd5e20c9be037fc839730b65b4343c967241fe95"}' \
  -H 'Content-Type: application/json' -d '{"data_size_mb":1,"iterations":2}'
testar_aplicacao IO-bound 10003 sim io '{"size_kb":1024,"verified":true}' \
  -H 'Content-Type: application/json' -d '{"size_kb":1024}'
testar_aplicacao Memory-bound 10004 nao memory-test \
  '{"files_processed":2,"records_received":4,"unique_records":3,"replaced_occurrences":1}' \
  -F "files=@$TMP/a.csv" -F "files=@$TMP/b.csv"

(( falhas == 0 ))
