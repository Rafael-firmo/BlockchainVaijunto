# Consenso: uma votação (Paxos) para cada altura da cadeia.
# pedido -> promessa da maioria -> proposta -> assinatura da maioria = bloco fechado.
# Com 3 nós a maioria é 2: um pode cair. Duas maiorias sempre têm um nó em comum,
# e é ele que impede dois blocos diferentes na mesma altura.

import json
import os
import random
import time

SEM_CEDULA = [-1, -1]


# o voto fica no disco: se o nó cair e voltar, não pode esquecer o que prometeu
class Votante:
    def __init__(self, no, pasta):
        self.no = no
        self.caminho = os.path.join(pasta, "votos.json") if pasta else None
        self.altura, self.prometida, self.aceita = 0, SEM_CEDULA, None
        if self.caminho and os.path.exists(self.caminho):
            with open(self.caminho) as arquivo:
                salvo = json.load(arquivo)
            self.altura, self.prometida, self.aceita = salvo["altura"], salvo["prometida"], salvo["aceita"]

    def salvar(self):
        if not self.caminho:
            return
        temporario = self.caminho + ".tmp"
        with open(temporario, "w") as arquivo:
            json.dump({"altura": self.altura, "prometida": self.prometida, "aceita": self.aceita}, arquivo)
            arquivo.flush()
            os.fsync(arquivo.fileno())
        os.replace(temporario, self.caminho)

    def olhar_altura(self, altura):
        if altura != self.altura:
            self.altura, self.prometida, self.aceita = altura, SEM_CEDULA, None

    def receber_pedido(self, altura, cedula):
        with self.no.trava:
            if altura != self.no.cadeia.altura() + 1:
                return {"ok": False, "minha_altura": self.no.cadeia.altura()}
            self.olhar_altura(altura)
            if cedula <= self.prometida:
                return {"ok": False, "prometida": self.prometida}
            self.prometida = cedula
            self.salvar()
            return {"ok": True, "aceita": self.aceita}

    def receber_proposta(self, altura, cedula, bloco):
        with self.no.trava:
            if altura != self.no.cadeia.altura() + 1:
                return {"ok": False, "minha_altura": self.no.cadeia.altura()}
            self.olhar_altura(altura)
            if cedula < self.prometida:
                return {"ok": False, "prometida": self.prometida}
            problema, _ = self.no.cadeia.problema_no_bloco(bloco)
            if problema:
                return {"ok": False, "motivo": problema}
            self.prometida = cedula
            self.aceita = {"cedula": cedula, "bloco": bloco}
            self.salvar()
            return {"ok": True, "assinatura": self.no.chave.assinar(bloco["hash"])}


class Proponente:
    def __init__(self, no):
        self.no = no
        self.maior_rodada = 0

    def lembrar_rodadas(self, respostas):
        for resposta in respostas.values():
            prometida = resposta.get("prometida")
            if prometida:
                self.maior_rodada = max(self.maior_rodada, prometida[0])

    def tentar_fechar_bloco(self):
        no = self.no
        altura = no.cadeia.altura() + 1
        self.maior_rodada += 1
        cedula = [self.maior_rodada, no.indice]

        promessas = no.perguntar_a_todos("pedido", {"altura": altura, "cedula": cedula})
        self.lembrar_rodadas(promessas)
        sim = [r for r in promessas.values() if r.get("ok")]
        if len(sim) < no.cadeia.maioria:
            if any(r.get("minha_altura", 0) >= altura for r in promessas.values()):
                no.sincronizar()
            return False

        # se alguém já aceitou um bloco, a maioria pode ter fechado nele: repete o bloco
        ja_aceitos = [r["aceita"] for r in sim if r.get("aceita")]
        if ja_aceitos:
            bloco = max(ja_aceitos, key=lambda aceito: aceito["cedula"])["bloco"]
        else:
            bloco = no.montar_bloco()
        if bloco is None:
            return False

        votos = no.perguntar_a_todos("proposta", {"altura": altura, "cedula": cedula, "bloco": bloco})
        self.lembrar_rodadas(votos)
        assinaturas = {nome: r["assinatura"] for nome, r in votos.items() if r.get("ok")}
        if len(assinaturas) < no.cadeia.maioria:
            return False
        no.anunciar(dict(bloco, assinaturas=assinaturas))
        return True

    # cada altura tem um nó da vez; os outros só propõem se ele demorar (caiu)
    def rodar(self, espera_do_substituto):
        no = self.no
        while True:
            time.sleep(0.2)
            mais_antiga = no.chegada_da_pendente_mais_antiga()
            if mais_antiga is None:
                continue
            altura = no.cadeia.altura() + 1
            posicao_na_fila = (no.indice - altura) % len(no.cadeia.validadores)
            if time.monotonic() - mais_antiga < posicao_na_fila * espera_do_substituto:
                continue
            try:
                fechou = self.tentar_fechar_bloco()
            except Exception as erro:
                print(f"proponente: {erro!r}", flush=True)
                fechou = False
            if not fechou:
                time.sleep(random.uniform(0.1, 0.5))
