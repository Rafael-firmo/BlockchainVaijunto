"""Auditoria sem as empresas: baixa a cadeia de um nó, confere tudo aqui e compara com os outros nós.

uso (na pasta do projeto, com BLOCKCHAIN=http://IP:7001,http://IP_B:7001,http://IP_C:7001):
  python -m blockchain.auditoria cadeia
  python -m blockchain.auditoria usuario ENDERECO
  python -m blockchain.auditoria reserva CODIGO
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import requests

from blockchain.cadeia import Cadeia
from blockchain.regras import Estado

PASTA_DA_REDE = os.environ.get("REDE", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "rede"))


def em_reais(creditos):
    return creditos / 100


# o contêiner roda em UTC; os horários aparecem no fuso do consórcio
FUSO = timezone(timedelta(hours=-3))


def quando(segundos):
    return datetime.fromtimestamp(segundos, FUSO).strftime("%d/%m/%Y %H:%M:%S")


def quem(cadeia, endereco):
    for nome, endereco_da_empresa in cadeia.validadores.items():
        if endereco_da_empresa == endereco:
            return f"empresa {nome}"
    return f"{endereco[:12]}..."


# o saldo nao fica guardado: refaz a cadeia e anota cada mudanca desse endereco
def historico_do_saldo(cadeia, endereco):
    estado = Estado(cadeia.validadores.values())
    movimentacoes = []
    for bloco in cadeia.blocos:
        for transacao in bloco["transacoes"]:
            antes = estado.saldo.get(endereco, 0)
            estado.aplicar(transacao, bloco["horario"])
            depois = estado.saldo.get(endereco, 0)
            if depois != antes:
                movimentacoes.append({
                    "bloco": bloco["altura"], "horario": bloco["horario"],
                    "tipo": transacao["tipo"], "autor": transacao["autor"],
                    "variacao": depois - antes, "saldo": depois,
                })
    return movimentacoes


def baixar_e_conferir(url, genesis):
    cadeia = Cadeia(genesis)
    while True:
        blocos = requests.get(url + "/blocos", params={"desde": cadeia.altura() + 1},
                              timeout=10).json()["blocos"]
        if not blocos:
            return cadeia, None
        for bloco in blocos:
            problema = cadeia.acrescentar(bloco)
            if problema:
                return cadeia, f"bloco {bloco.get('altura')}: {problema}"


def comparar_com_os_nos(urls, cadeia):
    resultado = {}
    for url in urls:
        try:
            estado = requests.get(url + "/estado", timeout=3).json()
        except (requests.RequestException, ValueError):
            resultado[url] = "fora do ar"
            continue
        if estado["altura"] < cadeia.altura():
            resultado[url] = f"atrasado (bloco {estado['altura']})"
            continue
        bloco = requests.get(url + "/blocos", params={"desde": cadeia.altura()}, timeout=3).json()["blocos"]
        mesmo_hash = cadeia.altura() == 0 or (bloco and bloco[0]["hash"] == cadeia.ultimo_hash())
        resultado[url] = "igual" if mesmo_hash else "HISTORIA DIFERENTE"
    return resultado


def mostrar_cadeia(urls, cadeia, origem, problema):
    print(f"cadeia baixada de {origem}: {cadeia.altura()} blocos conferidos aqui")
    if problema:
        print(f"ATENCAO: {origem} mandou um bloco invalido ({problema})")
    else:
        print("todos os blocos com elo, hash, assinaturas da maioria e transacoes validas")
    print("o mesmo ultimo bloco nos nos:")
    for url, resultado in comparar_com_os_nos(urls, cadeia).items():
        print(f"  {url}: {resultado}")


def mostrar_usuario(cadeia, endereco):
    estado = cadeia.estado
    reputacao = estado.reputacao(endereco)
    print(f"usuario {endereco}")
    print(f"  cadastrado: {'sim' if estado.cadastrado(endereco) else 'nao'}")
    print(f"  saldo: R$ {em_reais(estado.saldo.get(endereco, 0)):.2f}")
    media = reputacao["media"] if reputacao["media"] is not None else "sem notas"
    print(f"  nota media: {media} ({reputacao['avaliacoes']} avaliacoes)")
    print(f"  ausencias: {reputacao['ausencias']}  cancelamentos tardios: "
          f"{reputacao['cancelamentos_tardios']}  denuncias: {reputacao['denuncias']}")
    for ocorrencia in reputacao["ocorrencias"]:
        print(f"    {quando(ocorrencia['horario'])} {ocorrencia['tipo']} por "
              f"{ocorrencia['autor'][:12]}...: {ocorrencia['texto']}")
    print("  historico do saldo:")
    for passo in historico_do_saldo(cadeia, endereco):
        print(f"    bloco {passo['bloco']} ({quando(passo['horario'])}): {passo['tipo']:<20} "
              f"{em_reais(passo['variacao']):+9.2f}  saldo {em_reais(passo['saldo']):9.2f}  "
              f"(assinado por {quem(cadeia, passo['autor'])})")
    print("  reservas:")
    for codigo in estado.reservas_de.get(endereco, []):
        reserva = estado.reserva(codigo)
        rota = " -> ".join([reserva["motoristas"][0]["origem"]]
                           + [m["destino"] for m in reserva["motoristas"]])
        print(f"    {codigo}  {rota}  {reserva['situacao']}  R$ {em_reais(reserva['total']):.2f}")


def mostrar_reserva(cadeia, codigo):
    reserva = cadeia.estado.reserva(codigo)
    print(f"reserva {codigo}: {reserva['situacao']}")
    if "passageiro" in reserva:
        print(f"  passageiro: {reserva['passageiro']}")
        print(f"  partida: {quando(reserva['partida'])}  total: R$ {em_reais(reserva['total']):.2f}")
        print("  itinerario:")
        for trecho in reserva["motoristas"]:
            print(f"    {trecho['origem']} -> {trecho['destino']} ({trecho['empresa']}), "
                  f"motorista {trecho['endereco'][:12]}...: R$ {em_reais(trecho['valor']):.2f}"
                  f"{'  (concluiu)' if trecho['concluiu'] else ''}")
    print("  historico (quem assinou cada passo):")
    for bloco in cadeia.blocos:
        for transacao in bloco["transacoes"]:
            if transacao["dados"].get("codigo") == codigo:
                print(f"    bloco {bloco['altura']} ({quando(bloco['horario'])}): "
                      f"{transacao['tipo']} assinado por {quem(cadeia, transacao['autor'])}")


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("cadeia", "usuario", "reserva"):
        sys.exit(__doc__)
    urls = [u.strip().rstrip("/") for u in os.environ.get("BLOCKCHAIN", "").split(",") if u.strip()]
    if not urls:
        sys.exit("configure BLOCKCHAIN com o endereco dos nos")
    with open(os.path.join(PASTA_DA_REDE, "genesis.json")) as arquivo:
        genesis = json.load(arquivo)

    for origem in urls:
        try:
            cadeia, problema = baixar_e_conferir(origem, genesis)
            break
        except (requests.RequestException, ValueError, KeyError):
            continue
    else:
        sys.exit("nenhum no respondeu")

    comando = sys.argv[1]
    if comando == "cadeia":
        mostrar_cadeia(urls, cadeia, origem, problema)
    elif len(sys.argv) < 3:
        sys.exit(__doc__)
    elif comando == "usuario":
        mostrar_usuario(cadeia, sys.argv[2])
    else:
        mostrar_reserva(cadeia, sys.argv[2])


if __name__ == "__main__":
    main()
