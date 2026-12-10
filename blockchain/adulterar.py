"""Adultera a cópia da cadeia guardada por um nó, para a demonstração.

uso: python -m blockchain.adulterar PASTA_DOS_DADOS_DO_NO

Aumenta a primeira emissão de créditos e recalcula os hashes. O que não dá para
refazer são as assinaturas das outras empresas.
"""
import json
import os
import sys

from blockchain.cadeia import conteudo_do_bloco
from blockchain.chaves import em_texto, resumo


def adulterar(pasta):
    caminho = os.path.join(pasta, "cadeia.jsonl")
    with open(caminho, encoding="utf-8") as arquivo:
        blocos = [json.loads(linha) for linha in arquivo if linha.strip()]

    alvo = next((b for b in blocos for t in b["transacoes"] if t["tipo"] == "emitir"), None)
    if alvo is None:
        sys.exit("nenhuma emissao de creditos na cadeia ainda")
    emissao = next(t for t in alvo["transacoes"] if t["tipo"] == "emitir")
    emissao["dados"]["valor"] *= 1000
    print(f"bloco {alvo['altura']}: emissao alterada para {emissao['dados']['valor']} creditos")

    for posicao in range(alvo["altura"] - 1, len(blocos)):
        if posicao > 0:
            blocos[posicao]["anterior"] = blocos[posicao - 1]["hash"]
        blocos[posicao]["hash"] = resumo(conteudo_do_bloco(blocos[posicao]))

    with open(caminho, "w", encoding="utf-8") as arquivo:
        arquivo.write("".join(em_texto(bloco) + "\n" for bloco in blocos))
    print(f"hashes recalculados do bloco {alvo['altura']} ao {len(blocos)}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("uso: python -m blockchain.adulterar PASTA_DOS_DADOS_DO_NO")
    adulterar(sys.argv[1])
