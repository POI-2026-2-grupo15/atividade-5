#!/usr/bin/env bash
# Atualiza os destinos dos quatro listeners do grupo no poi-atividades.
# Pré-requisito: CLI do OpenStack autenticada, com o plugin Octavia.
exec python3 -u - <<'PY'
import ipaddress
import json
import subprocess
import sys

LB_ID = "57c2b14a-b746-4f34-8719-d0627e409609"
PREFIXO = "grupo-2-ahv"
# Sufixo do listener, protocolo, porta pública e porta de destino na VM.
ROTAS = (
    ("ssh", "TCP", 10001, 22),
    ("cpu", "HTTP", 10002, 30001),
    ("io", "HTTP", 10003, 30002),
    ("memory", "HTTP", 10004, 30003),
)


def consultar(*args):
    saida = subprocess.check_output(["openstack", *args, "-f", "json"], text=True)
    return json.loads(saida)


def configurar():
    vm = consultar("server", "show", f"{PREFIXO}-k8s-vm", "-c", "addresses")
    enderecos = [ipaddress.ip_address(ip) for ip in vm["addresses"]["provider"]]
    ips = [str(ip) for ip in enderecos if ip.version == 4]
    if len(ips) != 1:
        raise ValueError("Esperava um único IPv4 da VM na rede provider.")
    ip_vm = ips[0]

    listeners = consultar("loadbalancer", "listener", "list", "--loadbalancer", LB_ID)
    destinos = []
    # Valida os quatro caminhos antes de qualquer alteração no LB compartilhado.
    for app, protocolo, porta_publica, porta_vm in ROTAS:
        nome = f"{PREFIXO}-{app}"
        encontrados = [listener for listener in listeners if listener["name"] == nome]
        if len(encontrados) != 1:
            raise ValueError(f"Esperava um único listener {nome} no LB {LB_ID}.")
        listener = encontrados[0]
        pool_id = listener["default_pool_id"]
        if (listener["protocol"], listener["protocol_port"]) != (protocolo, porta_publica) or not pool_id:
            raise ValueError(f"Listener {nome} sem o protocolo, a porta ou o pool esperado.")

        pool = consultar("loadbalancer", "pool", "show", pool_id)
        if (pool["name"] != f"{nome}-pool"
                or pool["listeners"] != [{"id": listener["id"]}]
                or pool["loadbalancers"] != [{"id": LB_ID}]):
            raise ValueError(f"Pool {pool_id} deve servir exclusivamente ao listener {nome} no LB esperado.")

        membros = consultar("loadbalancer", "member", "list", pool_id)
        destino_atual = [
            membro for membro in membros
            if (membro["address"], membro["protocol_port"]) == (ip_vm, porta_vm)
        ]
        if any(membro["provisioning_status"] != "ACTIVE" for membro in destino_atual):
            raise ValueError(f"O destino {ip_vm}:{porta_vm} no pool {nome}-pool não está ACTIVE.")
        nome_membro = f"{PREFIXO}-k8s-{app}-member"
        antigos = [
            membro["id"] for membro in membros
            if membro["name"] == nome_membro and membro not in destino_atual
        ]
        destinos.append((porta_publica, porta_vm, pool_id, nome_membro, bool(destino_atual), antigos))

    for porta_publica, porta_vm, pool_id, nome_membro, ja_configurado, antigos in destinos:
        if not ja_configurado:
            novo = consultar(
                "loadbalancer", "member", "create", "--wait", "--name", nome_membro,
                "--address", ip_vm, "--protocol-port", str(porta_vm), "--subnet-id", "provider-sub", pool_id,
            )
            if novo["provisioning_status"] != "ACTIVE":
                raise ValueError(f"O novo membro {nome_membro} não ficou ACTIVE; mantive os destinos anteriores.")
        for membro_id in antigos:
            subprocess.run([
                "openstack", "loadbalancer", "member", "delete", "--wait", pool_id, membro_id,
            ], check=True)
        print(f"Porta {porta_publica} → {ip_vm}:{porta_vm}")


try:
    configurar()
except (OSError, subprocess.CalledProcessError, ValueError, KeyError, TypeError) as erro:
    sys.exit(f"Erro ao configurar o Load Balancer: {erro}")
PY
