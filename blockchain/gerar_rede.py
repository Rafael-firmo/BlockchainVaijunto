"""Cria a rede do consórcio: o genesis.json (público) e uma chave por empresa.

uso (na pasta do projeto): python -m blockchain.gerar_rede vaijunto empresab empresac
"""
import json
import os
import sys
import time

from blockchain.chaves import Chave

PASTA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "rede")


def gerar(nomes, pasta=PASTA):
    os.makedirs(os.path.join(pasta, "chaves"), exist_ok=True)
    empresas = []
    for nome in nomes:
        chave = Chave.nova()
        chave.salvar(os.path.join(pasta, "chaves", f"{nome}.key"))
        empresas.append({"nome": nome, "endereco": chave.endereco})
    genesis = {"rede": "consorcio VaiJunto", "criada_em": int(time.time()), "empresas": empresas}
    with open(os.path.join(pasta, "genesis.json"), "w") as arquivo:
        json.dump(genesis, arquivo, indent=1)


if __name__ == "__main__":
    if len(sys.argv) < 4:
        sys.exit("uso: python -m blockchain.gerar_rede EMPRESA1 EMPRESA2 EMPRESA3 ...")
    gerar(sys.argv[1:])
    print(f"rede criada com {len(sys.argv) - 1} empresas. copie a pasta rede/ para os outros PCs")
