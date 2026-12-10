# Nó da blockchain. Cada empresa roda o seu, num contêiner separado.
# uso: EMPRESA=vaijunto NOS=empresab=http://IP_B:7001,empresac=http://IP_C:7001 python -m blockchain.no

import json
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests
from flask import Flask, jsonify, request

from blockchain.cadeia import Cadeia
from blockchain.chaves import Chave, hash_da_transacao
from blockchain.consenso import Proponente, Votante
from blockchain.regras import Recusada

PRAZO_ENTRE_NOS = 1.5
ESPERA_DO_SUBSTITUTO = 2.0
PAUSA_DA_SINCRONIA = 0.5
PAUSA_DA_VIGIA = 3.0
MAX_TRANSACOES_POR_BLOCO = 200


def ler_enderecos(texto):
    enderecos = {}
    for pedaco in texto.split(","):
        if pedaco.strip():
            nome, url = pedaco.split("=", 1)
            enderecos[nome.strip()] = url.strip().rstrip("/")
    return enderecos


class No:
    def __init__(self, empresa, pasta_da_rede, outros, pasta_dos_dados=None):
        with open(os.path.join(pasta_da_rede, "genesis.json")) as arquivo:
            genesis = json.load(arquivo)
        self.nome = empresa
        self.chave = Chave.do_arquivo(os.path.join(pasta_da_rede, "chaves", f"{empresa}.key"))
        self.cadeia = Cadeia(genesis, pasta_dos_dados)
        self.trava = self.cadeia.trava
        self.indice = [e["nome"] for e in genesis["empresas"]].index(empresa)
        self.outros = outros
        self.pendentes = {}
        self.recusadas = {}
        self.votante = Votante(self, pasta_dos_dados)
        self.proponente = Proponente(self)
        self.grupo = ThreadPoolExecutor(max_workers=8)

    def anotar(self, texto):
        print(f"[no {self.nome}] {texto}", flush=True)

    # confere junto com as pendentes: um gasto duplo já para aqui
    def receber_transacao(self, transacao, repassar=True):
        try:
            codigo = hash_da_transacao(transacao)
        except (KeyError, TypeError):
            return "transacao mal formada", None
        with self.trava:
            if codigo in self.cadeia.onde_esta or codigo in self.pendentes:
                return None, codigo
            estado = self.cadeia.estado.copia()
            agora = max(int(time.time()), self.cadeia.ultimo_horario())
            try:
                for pendente in self.pendentes.values():
                    estado.aplicar(pendente["transacao"], agora)
                estado.aplicar(transacao, agora)
            except Recusada as recusa:
                self.recusadas[codigo] = str(recusa)
                return str(recusa), codigo
            self.pendentes[codigo] = {"transacao": transacao, "chegou": time.monotonic()}
        if repassar:
            for url in self.outros.values():
                self.grupo.submit(self.enviar, url, "/transacoes?repasse=1", transacao)
        return None, codigo

    def situacao_da_transacao(self, codigo):
        with self.trava:
            if codigo in self.cadeia.onde_esta:
                return {"situacao": "incluida", "bloco": self.cadeia.onde_esta[codigo]}
            if codigo in self.pendentes:
                return {"situacao": "pendente"}
            if codigo in self.recusadas:
                return {"situacao": "recusada", "motivo": self.recusadas[codigo]}
            return {"situacao": "desconhecida"}

    def chegada_da_pendente_mais_antiga(self):
        with self.trava:
            return min((p["chegou"] for p in self.pendentes.values()), default=None)

    # uma pendente pode ter ficado inválida (ex.: o saldo foi gasto por outra)
    def limpar_pendentes(self):
        with self.trava:
            estado = self.cadeia.estado.copia()
            agora = max(int(time.time()), self.cadeia.ultimo_horario())
            for codigo, pendente in list(self.pendentes.items()):
                if codigo in self.cadeia.onde_esta:
                    del self.pendentes[codigo]
                    continue
                try:
                    estado.aplicar(pendente["transacao"], agora)
                except Recusada as recusa:
                    self.recusadas[codigo] = str(recusa)
                    del self.pendentes[codigo]

    def montar_bloco(self):
        with self.trava:
            estado = self.cadeia.estado.copia()
            agora = max(int(time.time()), self.cadeia.ultimo_horario())
            escolhidas = []
            for codigo, pendente in list(self.pendentes.items())[:MAX_TRANSACOES_POR_BLOCO]:
                try:
                    estado.aplicar(pendente["transacao"], agora)
                    escolhidas.append(pendente["transacao"])
                except Recusada as recusa:
                    self.recusadas[codigo] = str(recusa)
                    del self.pendentes[codigo]
            if not escolhidas:
                return None
            return self.cadeia.novo_bloco(self.nome, escolhidas)

    def enviar(self, url, caminho, corpo):
        try:
            return requests.post(url + caminho, json=corpo, timeout=PRAZO_ENTRE_NOS).json()
        except (requests.RequestException, ValueError):
            return {}

    def perguntar_a_todos(self, pergunta, corpo):
        if pergunta == "pedido":
            local = lambda: self.votante.receber_pedido(corpo["altura"], corpo["cedula"])
        else:
            local = lambda: self.votante.receber_proposta(corpo["altura"], corpo["cedula"], corpo["bloco"])
        futuros = {nome: self.grupo.submit(self.enviar, url, f"/consenso/{pergunta}", corpo)
                   for nome, url in self.outros.items()}
        respostas = {self.nome: local()}
        for nome, futuro in futuros.items():
            respostas[nome] = futuro.result()
        return respostas

    def anunciar(self, bloco):
        self.receber_bloco_fechado(bloco)
        for url in self.outros.values():
            self.grupo.submit(self.enviar, url, "/consenso/fechado", bloco)

    def receber_bloco_fechado(self, bloco):
        with self.trava:
            if bloco.get("altura", 0) <= self.cadeia.altura():
                return None
            problema = self.cadeia.acrescentar(bloco)
        if problema:
            return problema
        self.limpar_pendentes()
        self.anotar(f"bloco {bloco['altura']} fechado ({len(bloco['transacoes'])} transacoes)")
        return None

    def sincronizar(self):
        for nome, url in self.outros.items():
            try:
                estado = requests.get(url + "/estado", timeout=PRAZO_ENTRE_NOS).json()
                while estado["altura"] > self.cadeia.altura():
                    resposta = requests.get(url + "/blocos", timeout=PRAZO_ENTRE_NOS * 2,
                                            params={"desde": self.cadeia.altura() + 1}).json()
                    if not resposta["blocos"]:
                        break
                    for bloco in resposta["blocos"]:
                        problema = self.receber_bloco_fechado(bloco)
                        if problema:
                            self.anotar(f"o no {nome} mandou um bloco invalido ({problema}); ignorado")
                            raise ValueError(problema)
                pendentes = requests.get(url + "/pendentes", timeout=PRAZO_ENTRE_NOS).json()
                for transacao in pendentes["transacoes"]:
                    self.receber_transacao(transacao, repassar=False)
            except (requests.RequestException, ValueError, KeyError):
                continue

    def repetir(self, nome, tarefa, pausa):
        while True:
            try:
                tarefa()
            except Exception as erro:
                self.anotar(f"{nome}: {erro!r}")
            time.sleep(pausa)

    def iniciar_tarefas(self):
        tarefas = [
            lambda: self.repetir("sincronia", self.sincronizar, PAUSA_DA_SINCRONIA),
            lambda: self.repetir("vigia", self.cadeia.vigiar_arquivo, PAUSA_DA_VIGIA),
            lambda: self.proponente.rodar(ESPERA_DO_SUBSTITUTO),
        ]
        for tarefa in tarefas:
            threading.Thread(target=tarefa, daemon=True).start()


# rotas HTTP do nó
def criar_app(no):
    app = Flask(__name__)

    @app.post("/transacoes")
    def nova_transacao():
        transacao = request.get_json(silent=True)
        if not isinstance(transacao, dict):
            return jsonify({"erro": "transacao mal formada"}), 400
        problema, codigo = no.receber_transacao(transacao, repassar=not request.args.get("repasse"))
        if problema:
            return jsonify({"erro": problema, "hash": codigo}), 409
        return jsonify({"hash": codigo, **no.situacao_da_transacao(codigo)}), 202

    @app.get("/transacoes/<codigo>")
    def ver_transacao(codigo):
        return jsonify(no.situacao_da_transacao(codigo))

    @app.get("/pendentes")
    def pendentes():
        with no.trava:
            return jsonify({"transacoes": [p["transacao"] for p in no.pendentes.values()]})

    @app.get("/blocos")
    def blocos():
        desde = request.args.get("desde", "1")
        if not desde.isdigit():
            return jsonify({"erro": "desde invalido"}), 400
        return jsonify({"blocos": no.cadeia.blocos_desde(int(desde))})

    @app.get("/estado")
    def estado():
        with no.trava:
            return jsonify({"empresa": no.nome, "altura": no.cadeia.altura(),
                            "ultimo_hash": no.cadeia.ultimo_hash(), "pendentes": len(no.pendentes)})

    @app.get("/usuario/<endereco>")
    def usuario(endereco):
        with no.trava:
            estado = no.cadeia.estado
            return jsonify({
                "endereco": endereco,
                "documento": estado.documento_de.get(endereco),
                "saldo": estado.saldo.get(endereco, 0),
                "reputacao": estado.reputacao(endereco),
                "reservas": list(estado.reservas_de.get(endereco, [])),
            })

    @app.get("/reserva/<codigo>")
    def reserva(codigo):
        with no.trava:
            return jsonify(no.cadeia.estado.reserva(codigo))

    @app.post("/consenso/pedido")
    def pedido():
        corpo = request.get_json(silent=True) or {}
        return jsonify(no.votante.receber_pedido(corpo.get("altura"), corpo.get("cedula")))

    @app.post("/consenso/proposta")
    def proposta():
        corpo = request.get_json(silent=True) or {}
        return jsonify(no.votante.receber_proposta(corpo.get("altura"), corpo.get("cedula"),
                                                   corpo.get("bloco")))

    @app.post("/consenso/fechado")
    def fechado():
        bloco = request.get_json(silent=True)
        if not isinstance(bloco, dict):
            return jsonify({"erro": "bloco mal formado"}), 400
        problema = no.receber_bloco_fechado(bloco)
        if problema:
            no.anotar(f"bloco recusado: {problema}")
            return jsonify({"erro": problema}), 409
        return jsonify({"ok": True})

    return app


if __name__ == "__main__":
    empresa = os.environ.get("EMPRESA", "vaijunto")
    no = No(empresa, os.environ.get("REDE", "rede"), ler_enderecos(os.environ.get("NOS", "")),
            os.environ.get("DADOS", f"./dados/no_{empresa}"))
    # sem uma linha por pedido HTTP, senão a sincronia esconde o que importa
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    no.iniciar_tarefas()
    no.anotar(f"altura {no.cadeia.altura()}, outros nos: {list(no.outros)}")
    criar_app(no).run(host="0.0.0.0", port=int(os.environ.get("PORTA", "7001")), threaded=True)
