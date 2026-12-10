# Cadeia de blocos de um nó: conferir, guardar em disco e montar o estado.
# Um bloco vale se aponta para o anterior, o hash bate com o conteúdo, tem a
# assinatura da maioria das empresas e todas as transações passam nas regras.

import json
import os
import threading
import time

from blockchain.chaves import assinatura_confere, em_texto, hash_da_transacao, resumo
from blockchain.regras import Estado, Recusada

# os relógios dos PCs nunca batem exato: até 5 min de diferença passa
TOLERANCIA_DO_RELOGIO = 300


def conteudo_do_bloco(bloco):
    return {campo: bloco[campo]
            for campo in ("altura", "anterior", "horario", "proponente", "transacoes")}


class Cadeia:
    def __init__(self, genesis, pasta=None):
        self.genesis = genesis
        self.validadores = {e["nome"]: e["endereco"] for e in genesis["empresas"]}
        self.maioria = len(self.validadores) // 2 + 1
        self.trava = threading.RLock()
        self.blocos = []
        self.estado = Estado(self.validadores.values())
        self.onde_esta = {}
        self.caminho = os.path.join(pasta, "cadeia.jsonl") if pasta else None
        if self.caminho:
            os.makedirs(pasta, exist_ok=True)
            self.carregar_do_disco()

    def altura(self):
        return len(self.blocos)

    def ultimo_hash(self):
        return self.blocos[-1]["hash"] if self.blocos else resumo(self.genesis)

    def ultimo_horario(self):
        return self.blocos[-1]["horario"] if self.blocos else 0

    def problema_no_bloco(self, bloco):
        """Devolve (problema, estado depois do bloco). Problema None = bloco bom."""
        try:
            if bloco["altura"] != self.altura() + 1:
                return f"altura {bloco['altura']}, esperava {self.altura() + 1}", None
            if bloco["anterior"] != self.ultimo_hash():
                return "nao aponta para o ultimo bloco da cadeia", None
            if resumo(conteudo_do_bloco(bloco)) != bloco["hash"]:
                return "o hash nao bate com o conteudo", None
            if bloco["horario"] < self.ultimo_horario():
                return "horario anterior ao do bloco de antes", None
            if bloco["horario"] > time.time() + TOLERANCIA_DO_RELOGIO:
                return "horario no futuro", None
            if not bloco["transacoes"]:
                return "bloco vazio", None
            estado = self.estado.copia()
            for posicao, transacao in enumerate(bloco["transacoes"]):
                estado.aplicar(transacao, bloco["horario"])
        except Recusada as recusa:
            return f"transacao {posicao + 1} invalida: {recusa}", None
        except (KeyError, TypeError, AttributeError):
            return "bloco mal formado", None
        return None, estado

    def assinaturas_validas(self, bloco):
        assinaturas = bloco.get("assinaturas")
        if not isinstance(assinaturas, dict):
            return 0
        return sum(1 for nome, assinatura in assinaturas.items()
                   if nome in self.validadores
                   and assinatura_confere(self.validadores[nome], bloco["hash"], assinatura))

    def problema_no_bloco_fechado(self, bloco):
        problema, estado = self.problema_no_bloco(bloco)
        if problema:
            return problema, None
        if self.assinaturas_validas(bloco) < self.maioria:
            return "sem a assinatura da maioria das empresas", None
        return None, estado

    def acrescentar(self, bloco, gravar=True):
        with self.trava:
            problema, estado = self.problema_no_bloco_fechado(bloco)
            if problema:
                return problema
            self.blocos.append(bloco)
            self.estado = estado
            for transacao in bloco["transacoes"]:
                self.onde_esta[hash_da_transacao(transacao)] = bloco["altura"]
            if gravar and self.caminho:
                with open(self.caminho, "a", encoding="utf-8") as arquivo:
                    arquivo.write(em_texto(bloco) + "\n")
                    arquivo.flush()
                    os.fsync(arquivo.fileno())
            return None

    def novo_bloco(self, proponente, transacoes):
        bloco = {
            "altura": self.altura() + 1,
            "anterior": self.ultimo_hash(),
            "horario": max(int(time.time()), self.ultimo_horario()),
            "proponente": proponente,
            "transacoes": transacoes,
        }
        bloco["hash"] = resumo(bloco)
        return bloco

    def blocos_desde(self, altura, quantidade=200):
        with self.trava:
            return self.blocos[max(altura, 1) - 1:max(altura, 1) - 1 + quantidade]


# ao subir, não confia no próprio arquivo: descarta a partir do primeiro bloco ruim
    def carregar_do_disco(self):
        if not os.path.exists(self.caminho):
            return
        with open(self.caminho, encoding="utf-8") as arquivo:
            linhas = [linha for linha in arquivo.read().splitlines() if linha.strip()]
        for numero, linha in enumerate(linhas, 1):
            try:
                bloco = json.loads(linha)
            except ValueError:
                problema = "linha ilegivel"
            else:
                problema = self.acrescentar(bloco, gravar=False)
            if problema:
                print(f"historico local adulterado no bloco {numero} ({problema}); "
                      f"descartando a partir dele e buscando nos outros nos", flush=True)
                self.regravar_arquivo()
                return

    def regravar_arquivo(self):
        with self.trava:
            temporario = self.caminho + ".tmp"
            with open(temporario, "w", encoding="utf-8") as arquivo:
                for bloco in self.blocos:
                    arquivo.write(em_texto(bloco) + "\n")
                arquivo.flush()
                os.fsync(arquivo.fileno())
            os.replace(temporario, self.caminho)

# com o nó rodando: se o arquivo mudou, volta a ser o que está na memória (já conferida)
    def vigiar_arquivo(self):
        with self.trava:
            esperado = "".join(em_texto(bloco) + "\n" for bloco in self.blocos)
            try:
                with open(self.caminho, encoding="utf-8") as arquivo:
                    no_disco = arquivo.read()
            except FileNotFoundError:
                no_disco = ""
            if no_disco == esperado:
                return False
            print("o arquivo da cadeia foi alterado com o no rodando; restaurado", flush=True)
            self.regravar_arquivo()
            return True
