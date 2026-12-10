# Como o servidor da empresa usa a blockchain.

import hashlib
import os
import time

import requests

from blockchain.chaves import Chave, nova_transacao, transacao_assinada_pelo_autor

PRAZO_DO_NO = 3
ESPERA_PELO_BLOCO = 20


class Recusada(Exception):
    pass


class SemBlockchain(Exception):
    pass


# na blockchain fica só o resumo do documento, nunca o documento
def resumo_do_documento(documento):
    return hashlib.sha256(documento.strip().encode()).hexdigest()


class Blockchain:
    def __init__(self, urls, chave_da_empresa=None):
        self.urls = [u.strip().rstrip("/") for u in urls.split(",") if u.strip()]
        self.chave = chave_da_empresa

# o primeiro nó da lista é o da própria empresa; se ele cair, tenta os outros

    def pedir(self, metodo, caminho, corpo=None):
        for url in self.urls:
            try:
                resposta = requests.request(metodo, url + caminho, json=corpo, timeout=PRAZO_DO_NO)
                return resposta.status_code, resposta.json()
            except (requests.RequestException, ValueError):
                continue
        raise SemBlockchain("nenhum no da blockchain respondeu")

    def enviar(self, transacao):
        """Manda uma transação e espera ela entrar num bloco. Devolve o número do bloco."""
        codigo, resposta = self.pedir("POST", "/transacoes", transacao)
        if codigo == 409:
            raise Recusada(resposta["erro"])
        if codigo != 202:
            raise Recusada(resposta.get("erro", "transacao recusada pelo no"))
        return self.esperar(resposta["hash"])

    def esperar(self, codigo):
        limite = time.monotonic() + ESPERA_PELO_BLOCO
        while time.monotonic() < limite:
            _, situacao = self.pedir("GET", f"/transacoes/{codigo}")
            if situacao["situacao"] == "incluida":
                return situacao["bloco"]
            if situacao["situacao"] == "recusada":
                raise Recusada(situacao["motivo"])
            time.sleep(0.1)
        raise SemBlockchain("a transacao nao entrou em nenhum bloco a tempo")

    def como_empresa(self, tipo, dados):
        return self.enviar(nova_transacao(self.chave, tipo, dados))

    def cadastrar(self, endereco, documento):
        resumo = resumo_do_documento(documento)
        if self.usuario(endereco)["documento"] == resumo:
            return
        self.como_empresa("cadastrar", {"usuario": endereco, "documento": resumo})

    def emitir(self, endereco, creditos):
        self.como_empresa("emitir", {"para": endereco, "valor": creditos})

    def anular(self, codigo):
        self.como_empresa("anular", {"codigo": codigo})

    def usuario(self, endereco):
        return self.pedir("GET", f"/usuario/{endereco}")[1]

    def saldo(self, endereco):
        return self.usuario(endereco)["saldo"]

    def reputacao(self, endereco):
        return self.usuario(endereco)["reputacao"]

    def reserva(self, codigo):
        return self.pedir("GET", f"/reserva/{codigo}")[1]

    def situacao_dos_nos(self):
        situacao = {}
        for url in self.urls:
            try:
                situacao[url] = requests.get(url + "/estado", timeout=PRAZO_DO_NO).json()
            except (requests.RequestException, ValueError):
                situacao[url] = "fora do ar"
        return situacao


def abrir_transacao(transacao):
    """Confere a assinatura e devolve (autor, tipo, dados)."""
    if not isinstance(transacao, dict) or not transacao_assinada_pelo_autor(transacao):
        raise Recusada("transacao com assinatura invalida")
    if not isinstance(transacao["dados"], dict):
        raise Recusada("transacao mal formada")
    return transacao["autor"], transacao["tipo"], transacao["dados"]


# BLOCKCHAIN: os nós que a empresa usa, o dela primeiro (ex.: http://IP:7001,http://IP_B:7001)
def ligar_blockchain(empresa):
    urls = os.environ.get("BLOCKCHAIN", "")
    if not urls.strip():
        raise SystemExit("configure BLOCKCHAIN com o endereco de pelo menos um no")
    pasta = os.environ.get("REDE", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "rede"))
    return Blockchain(urls, Chave.do_arquivo(os.path.join(pasta, "chaves", f"{empresa}.key")))
