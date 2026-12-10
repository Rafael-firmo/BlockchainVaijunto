# Cliente do passageiro.

import time

from clientes import cliente
from clientes.carteira import horario_da_partida, pagamento_do_itinerario


def mostrar_itinerario(numero, itinerario):
    print(f"  [{numero}] R$ {itinerario['preco_total']:.2f}, {itinerario['conexoes']} trecho(s)")
    for trecho in itinerario["trechos"]:
        print(f"        {trecho['origem']} -> {trecho['destino']}  "
              f"({trecho['empresa']}, {trecho['horario']}, {trecho['livres']} livres)")
        print(f"          motorista: {cliente.descrever_reputacao(trecho['reputacao_motorista'])}")


def buscar_e_reservar(conexao):
    origem = input("origem: ").strip()
    destino = input("destino: ").strip()
    data = input("data (DD/MM/AAAA): ").strip()
    resultado = conexao.pedir("GET", "/api/itinerarios",
                              params={"origem": origem, "destino": destino, "data": data})

    if resultado["empresas_fora_do_ar"]:
        print(f"  aviso: sem resposta de {', '.join(resultado['empresas_fora_do_ar'])}")
    itinerarios = resultado["itinerarios"]
    if not itinerarios:
        print("  nenhum itinerario encontrado")
        return
    for numero, itinerario in enumerate(itinerarios, 1):
        mostrar_itinerario(numero, itinerario)

    escolhido = cliente.escolher(itinerarios, "reservar qual? (enter para voltar): ")
    if escolhido is None:
        return
    pagamento = pagamento_do_itinerario(conexao.carteira, escolhido["trechos"])
    corpo = {"trechos": cliente.trechos_para_reservar(escolhido["trechos"]),
             "pagamento": pagamento}
    reserva = conexao.pedir("POST", "/api/reservas", corpo)
    print(f"  reserva confirmada: {reserva['id']}  total R$ {reserva['preco_total']:.2f}")


def listar_minhas_reservas(conexao):
    reservas = conexao.pedir("GET", "/api/reservas")["reservas"]
    if not reservas:
        print("  nenhuma reserva")
    for numero, reserva in enumerate(reservas, 1):
        print(f"  [{numero}] {reserva['id']}  R$ {reserva['preco_total']:.2f}  "
              f"pagamento: {reserva['pagamento']}")
        print(f"        codigo na blockchain: {reserva['codigo_pagamento']}")
        for trecho in reserva["trechos"]:
            print(f"        {trecho['origem']} -> {trecho['destino']}  "
                  f"({trecho['empresa']}, {trecho['data']} {trecho['horario']})")
    return reservas


def cancelar_reserva(conexao):
    reservas = listar_minhas_reservas(conexao)
    if not reservas:
        return
    reserva = cliente.escolher(reservas, "cancelar qual? (enter para voltar): ")
    if reserva is None:
        return
    partida = min(horario_da_partida(t["data"], t["horario"]) for t in reserva["trechos"])
    if partida - time.time() < 24 * 3600:
        print("  falta menos de 24 h para a partida: metade do valor fica com os motoristas")
    else:
        print("  falta mais de 24 h para a partida: o valor volta inteiro")
    if input("  confirmar? (s/n): ").strip().lower() != "s":
        return
    transacao = conexao.assinar("cancelar", {"codigo": reserva["codigo_pagamento"]})
    resposta = conexao.pedir("POST", f"/api/reservas/{reserva['id']}/cancelar",
                             {"transacao": transacao})
    print(f"  {resposta['mensagem']}")


def escolher_motorista(conexao):
    reservas = listar_minhas_reservas(conexao)
    if not reservas:
        return None, None
    reserva = cliente.escolher(reservas, "qual reserva? (enter para voltar): ")
    if reserva is None:
        return None, None
    trechos = reserva["trechos"]
    for numero, trecho in enumerate(trechos, 1):
        print(f"  [{numero}] motorista do trecho {trecho['origem']} -> {trecho['destino']}")
    trecho = cliente.escolher(trechos, "qual motorista? ")
    if trecho is None:
        return None, None
    return reserva, trecho["endereco_motorista"]


def avaliar_motorista(conexao):
    reserva, motorista = escolher_motorista(conexao)
    if reserva is None:
        return
    nota = cliente.ler_nota()
    if nota is None:
        print("  nota invalida")
        return
    comentario = input("comentario: ").strip()[:160]
    conexao.mandar("avaliar", {"codigo": reserva["codigo_pagamento"], "avaliado": motorista,
                               "nota": nota, "comentario": comentario})
    print("  avaliacao registrada na blockchain")


def denunciar_motorista(conexao):
    reserva, motorista = escolher_motorista(conexao)
    if reserva is None:
        return
    texto = input("o que aconteceu: ").strip()[:160]
    conexao.mandar("denunciar", {"codigo": reserva["codigo_pagamento"], "acusado": motorista,
                                 "texto": texto})
    print("  denuncia registrada na blockchain")


if __name__ == "__main__":
    cliente.iniciar_cliente([
        ("buscar e reservar", buscar_e_reservar),
        ("minhas reservas", listar_minhas_reservas),
        ("cancelar reserva", cancelar_reserva),
        ("avaliar motorista", avaliar_motorista),
        ("denunciar motorista", denunciar_motorista),
    ])
