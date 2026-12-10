# Simulador de passageiros (carga). Cada um tem carteira e paga pela blockchain.
# uso: python -m testes.simulador --empresas URL1,URL2,URL3 --semear 5000 --passageiros 30 --duracao 20

import argparse
import random
import threading
import time
from datetime import date, timedelta

from clientes.carteira import pagamento_do_itinerario
from clientes.cliente import Cliente, Erro, trechos_para_reservar

DATA = (date.today() + timedelta(days=10)).strftime("%d/%m/%Y")
SENHA = "senha-do-simulador"
RECARGA = 1000
RESERVOU = "reservou"

TRAJETOS = [
    ("Salvador", "Montes Claros"),
    ("Salvador", "Vitoria da Conquista"),
    ("Feira de Santana", "Montes Claros"),
    ("Salvador", "Feira de Santana"),
    ("Feira de Santana", "Vitoria da Conquista"),
    ("Vitoria da Conquista", "Montes Claros"),
]

RESULTADO_POR_CODIGO = {
    201: RESERVOU,
    409: "recusada (sem vaga, disputa ou saldo)",
    503: "recusada (empresa fora do ar)",
}


def entrar(url, usuario, senha=SENHA):
    conexao = Cliente(url)
    conexao.entrar(usuario, senha, documento=f"documento de {usuario}")
    return conexao


def recarregar(conexao, valor=RECARGA):
    return conexao.pedir("POST", "/api/recarga", {"valor": valor})["saldo"]


def buscar_itinerarios(conexao, origem, destino, data=DATA):
    return conexao.pedir("GET", "/api/itinerarios",
                         params={"origem": origem, "destino": destino, "data": data})


def reservar(conexao, trechos_do_itinerario, injecao=None):
    """Assina o pagamento e pede a reserva. Devolve (codigo HTTP, resposta)."""
    pagamento = pagamento_do_itinerario(conexao.carteira, trechos_do_itinerario)
    corpo = {"trechos": trechos_para_reservar(trechos_do_itinerario), "pagamento": pagamento}
    cabecalhos = {"X-Injetar": injecao} if injecao else None
    try:
        return 201, conexao.pedir("POST", "/api/reservas", corpo, cabecalhos=cabecalhos)
    except Erro as erro:
        if erro.codigo is None:
            raise
        return erro.codigo, erro.dados


def publicar_exemplos(urls, assentos, data=DATA, horario="08:00"):
    caronas = [
        (urls[0], ["Salvador", "Feira de Santana"], [20]),
        (urls[1], ["Feira de Santana", "Vitoria da Conquista"], [35]),
        (urls[2], ["Vitoria da Conquista", "Montes Claros"], [40]),
        (urls[2], ["Feira de Santana", "Vitoria da Conquista"], [30]),
    ]
    for numero, (url, rota, precos) in enumerate(caronas):
        conexao = entrar(url, f"motorista{numero}")
        conexao.pedir("POST", "/api/caronas", {
            "rota": rota, "data": data, "horario": horario,
            "assentos": assentos, "precos": precos,
        })


class Estatisticas:
    def __init__(self):
        self.trava = threading.Lock()
        self.contagem = {}
        self.duracoes = []

    def registrar(self, resultado, segundos):
        with self.trava:
            self.contagem[resultado] = self.contagem.get(resultado, 0) + 1
            if segundos is not None:
                self.duracoes.append(segundos)

    def quantas(self, resultado):
        with self.trava:
            return self.contagem.get(resultado, 0)

    def resumo(self):
        with self.trava:
            contagem = dict(self.contagem)
            duracoes = list(self.duracoes)
        linhas = [f"tentativas de reserva: {sum(contagem.values())}"]
        for nome in sorted(contagem):
            linhas.append(f"  {nome}: {contagem[nome]}")
        if duracoes:
            media = sum(duracoes) / len(duracoes)
            linhas.append(f"tempo de uma reserva: media {media * 1000:.0f} ms, "
                          f"maximo {max(duracoes) * 1000:.0f} ms")
        return "\n".join(linhas)


def uma_busca_e_reserva(conexao, aleatorio):
    origem, destino = aleatorio.choice(TRAJETOS)
    itinerarios = buscar_itinerarios(conexao, origem, destino)["itinerarios"]
    if not itinerarios:
        return "sem itinerario", None

    escolhido = aleatorio.choice(itinerarios[:2])
    inicio = time.monotonic()
    codigo, resposta = reservar(conexao, escolhido["trechos"])
    if "saldo insuficiente" in resposta.get("erro", ""):
        recarregar(conexao)
    resultado = RESULTADO_POR_CODIGO.get(codigo, f"erro {codigo}")
    return resultado, time.monotonic() - inicio


def passageiro_virtual(numero, urls, estatisticas, parar, aleatorio):
    url = urls[numero % len(urls)]
    conexao = None
    while not parar.is_set():
        try:
            if conexao is None:
                conexao = entrar(url, f"passageiro{numero}")
                recarregar(conexao)
            resultado, segundos = uma_busca_e_reserva(conexao, aleatorio)
        except Erro:
            resultado, segundos = "empresa de origem inalcancavel", None
            conexao = None
            time.sleep(0.2)
        estatisticas.registrar(resultado, segundos)
        parar.wait(aleatorio.uniform(0.0, 0.05))


def rodar_simulacao(urls, passageiros, duracao, parar=None, semente=1, estatisticas=None):
    parar = parar or threading.Event()
    estatisticas = estatisticas or Estatisticas()
    threads = []
    for numero in range(passageiros):
        aleatorio = random.Random(semente * 1000 + numero)
        thread = threading.Thread(target=passageiro_virtual, daemon=True,
                                  args=(numero, urls, estatisticas, parar, aleatorio))
        thread.start()
        threads.append(thread)

    parar.wait(duracao)
    parar.set()
    for thread in threads:
        thread.join(timeout=95)
    return estatisticas


def main():
    analisador = argparse.ArgumentParser(description="simulador de passageiros do consorcio")
    analisador.add_argument("--empresas", required=True, help="URLs separadas por virgula")
    analisador.add_argument("--passageiros", type=int, default=20)
    analisador.add_argument("--duracao", type=float, default=15)
    analisador.add_argument("--semear", type=int, default=0, help="publica caronas com N assentos")
    argumentos = analisador.parse_args()

    urls = [u.strip().rstrip("/") for u in argumentos.empresas.split(",")]
    if argumentos.semear:
        if len(urls) < 3:
            raise SystemExit("--semear precisa de 3 empresas")
        publicar_exemplos(urls, argumentos.semear)
        print(f"caronas publicadas com {argumentos.semear} assentos para {DATA}")

    print(f"{argumentos.passageiros} passageiros por {argumentos.duracao:.0f}s...")
    print(rodar_simulacao(urls, argumentos.passageiros, argumentos.duracao).resumo())


if __name__ == "__main__":
    main()
