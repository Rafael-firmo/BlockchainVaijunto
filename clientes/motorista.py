# Cliente do motorista.

from clientes import cliente


def ler_lista(pergunta):
    return [parte.strip() for parte in input(pergunta).split(",") if parte.strip()]


def publicar_carona(conexao):
    rota = ler_lista("rota (cidades separadas por virgula): ")
    data = input("data (DD/MM/AAAA): ").strip()
    horario = input("horario (HH:MM): ").strip()
    try:
        assentos = int(input("assentos: "))
        precos = [float(p) for p in ler_lista("preco de cada trecho (separados por virgula): ")]
    except ValueError:
        print("  numero invalido")
        return

    dados = conexao.pedir("POST", "/api/caronas", {
        "rota": rota, "data": data, "horario": horario,
        "assentos": assentos, "precos": precos,
    })
    print(f"  carona publicada: {dados['id']}")


def listar_minhas_caronas(conexao):
    caronas = conexao.pedir("GET", "/api/caronas")["caronas"]
    if not caronas:
        print("  voce nao tem caronas")
    for numero, carona in enumerate(caronas, 1):
        print(f"  [{numero}] {' -> '.join(carona['rota'])}  {carona['data']} {carona['horario']}")
        for trecho in carona["trechos"]:
            print(f"        {trecho['origem']} -> {trecho['destino']}: "
                  f"{trecho['livres']}/{trecho['assentos']} livres, R$ {trecho['preco']:.2f}")
    return caronas


def escolher_carona(conexao):
    caronas = listar_minhas_caronas(conexao)
    if not caronas:
        return None
    return cliente.escolher(caronas, "qual carona? (enter para voltar): ")


def ja_concluiu(reserva, meu_endereco):
    return any(m["endereco"] == meu_endereco and m["concluiu"] for m in reserva["motoristas"])


def listar_passageiros(conexao):
    carona = escolher_carona(conexao)
    if carona is None:
        return None, []
    reservas = conexao.pedir("GET", f"/api/caronas/{carona['id']}/reservas")["reservas"]
    if not reservas:
        print("  nenhum passageiro nessa carona")
    for numero, reserva in enumerate(reservas, 1):
        reputacao = conexao.pedir("GET", f"/api/reputacao/{reserva['passageiro']}")
        print(f"  [{numero}] passageiro {reserva['passageiro'][:10]}...  "
              f"pagamento: {reserva['situacao']}")
        print(f"        {cliente.descrever_reputacao(reputacao)}")
    return carona, reservas


# s = concluir, n = ausencia; o dinheiro so sai quando todos os motoristas concluem
def concluir_viagem(conexao):
    _, reservas = listar_passageiros(conexao)
    for reserva in reservas:
        if reserva["situacao"] != "TRAVADA" or ja_concluiu(reserva, conexao.carteira.endereco):
            continue
        embarcou = input(f"  {reserva['passageiro'][:10]}... embarcou? (s/n): ").strip().lower()
        funcao = "concluir" if embarcou == "s" else "registrar_ausencia"
        try:
            conexao.mandar(funcao, {"codigo": reserva["codigo"]})
            print("    registrado na blockchain")
        except cliente.Erro as erro:
            print(f"    {erro}")


def cancelar_carona(conexao):
    carona, reservas = listar_passageiros(conexao)
    if carona is None:
        return
    ativas = [r for r in reservas if r["situacao"] == "TRAVADA"]
    if ativas:
        print(f"  {len(ativas)} passageiro(s) recebem o valor de volta. "
              "com menos de 24 h, fica um cancelamento tardio na sua reputacao")
    if input("  confirmar? (s/n): ").strip().lower() != "s":
        return
    desistencias = [conexao.assinar("desistir", {"codigo": r["codigo"]}) for r in ativas]
    resposta = conexao.pedir("POST", f"/api/caronas/{carona['id']}/cancelar",
                             {"desistencias": desistencias})
    print(f"  {resposta['mensagem']}")


def escolher_passageiro(conexao):
    _, reservas = listar_passageiros(conexao)
    if not reservas:
        return None
    return cliente.escolher(reservas, "qual passageiro? (enter para voltar): ")


def avaliar_passageiro(conexao):
    reserva = escolher_passageiro(conexao)
    if reserva is None:
        return
    nota = cliente.ler_nota()
    if nota is None:
        print("  nota invalida")
        return
    comentario = input("comentario: ").strip()[:160]
    conexao.mandar("avaliar", {"codigo": reserva["codigo"], "avaliado": reserva["passageiro"],
                               "nota": nota, "comentario": comentario})
    print("  avaliacao registrada na blockchain")


def denunciar_passageiro(conexao):
    reserva = escolher_passageiro(conexao)
    if reserva is None:
        return
    texto = input("o que aconteceu: ").strip()[:160]
    conexao.mandar("denunciar", {"codigo": reserva["codigo"], "acusado": reserva["passageiro"],
                                 "texto": texto})
    print("  denuncia registrada na blockchain")


if __name__ == "__main__":
    cliente.iniciar_cliente([
        ("publicar carona", publicar_carona),
        ("minhas caronas", listar_minhas_caronas),
        ("passageiros de uma carona", listar_passageiros),
        ("concluir viagem", concluir_viagem),
        ("cancelar carona", cancelar_carona),
        ("avaliar passageiro", avaliar_passageiro),
        ("denunciar passageiro", denunciar_passageiro),
    ])
