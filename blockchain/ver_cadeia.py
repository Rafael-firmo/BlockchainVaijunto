"""Mostra a blockchain como ela está guardada na pasta de um nó.

uso: python -m blockchain.ver_cadeia PASTA_DOS_DADOS_DO_NO [NUMERO_DO_BLOCO]

Sem número: o conteúdo da pasta e um resumo de cada bloco. Com número: o bloco inteiro,
como está no arquivo.
"""

import json
import os
import sys
from datetime import datetime, timedelta, timezone

FUSO = timezone(timedelta(hours=-3))


def nome_de(nomes, endereco):
    return nomes.get(endereco, f"{endereco[:12]}...")


def ler_blocos(caminho):
    with open(caminho, encoding="utf-8") as arquivo:
        return [json.loads(linha) for linha in arquivo if linha.strip()]


def mostrar_pasta(pasta):
    print(f"pasta {pasta}:")
    for nome in sorted(os.listdir(pasta)):
        print(f"  {nome:<16} {os.path.getsize(os.path.join(pasta, nome)):>8} bytes")
    print()


def mostrar_resumo(blocos, nomes):
    for bloco in blocos:
        horario = datetime.fromtimestamp(bloco["horario"], FUSO).strftime("%d/%m %H:%M:%S")
        print(f"bloco {bloco['altura']}  {horario}  proposto por {bloco['proponente']}")
        print(f"  hash     {bloco['hash']}")
        print(f"  anterior {bloco['anterior']}")
        print(f"  assinado por: {', '.join(sorted(bloco['assinaturas']))}")
        for transacao in bloco["transacoes"]:
            print(f"  - {transacao['tipo']:<18} por {nome_de(nomes, transacao['autor'])}")
    print(f"\n{len(blocos)} blocos. Para ver um inteiro: python -m blockchain.ver_cadeia PASTA NUMERO")


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    pasta = sys.argv[1]
    caminho = os.path.join(pasta, "cadeia.jsonl")
    if not os.path.exists(caminho):
        sys.exit(f"{caminho} nao existe: o no ainda nao gravou nenhum bloco")
    blocos = ler_blocos(caminho)

    if len(sys.argv) > 2:
        numero = int(sys.argv[2])
        if not 1 <= numero <= len(blocos):
            sys.exit(f"nao existe o bloco {numero}; a cadeia tem {len(blocos)}")
        print(json.dumps(blocos[numero - 1], indent=2, ensure_ascii=False))
        return

    mostrar_pasta(pasta)
    mostrar_resumo(blocos, nomes_das_empresas())


def nomes_das_empresas():
    caminho = os.path.join(os.environ.get("REDE", "rede"), "genesis.json")
    try:
        with open(caminho, encoding="utf-8") as arquivo:
            genesis = json.load(arquivo)
    except OSError:
        return {}
    return {empresa["endereco"]: f"empresa {empresa['nome']}" for empresa in genesis["empresas"]}


if __name__ == "__main__":
    main()
