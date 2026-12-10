# Reservas: o 2PC do P2, agora cobrando na blockchain antes de decidir.

import os
import time
import uuid

from blockchain.conexao import Recusada, SemBlockchain, abrir_transacao
from clientes.carteira import em_creditos, horario_da_partida
from empresa.armazem import ABORT, COMMIT, ESPERA_MAX_NA_FILA, PENDENTE
from empresa.outras_empresas import NaoRespondeu

PRAZO_DO_PREPARO = ESPERA_MAX_NA_FILA + 3.0
PRAZO_DO_AVISO = 2.0
PAUSA_ENTRE_RONDAS = 0.5


def agrupar_por_empresa(itens):
    grupos = {}
    for item in itens:
        so_o_trecho = {"id_carona": item["id_carona"], "posicao": item["posicao"]}
        grupos.setdefault(item["empresa"], []).append(so_o_trecho)
    return grupos


def identificar_trecho(item):
    return (item["empresa"], item["id_carona"], item["posicao"])


def montar_reserva(id_reserva, passageiro, itens, resumos, codigo):
    trechos = [resumos[identificar_trecho(item)] for item in itens]
    return {
        "id": id_reserva,
        "passageiro": passageiro,
        "trechos": trechos,
        "preco_total": sum(t["preco"] for t in trechos),
        "codigo_pagamento": codigo,
        "situacao": "CONFIRMADA",
    }


# o que o passageiro assinou precisa bater com os trechos que as donas seguraram
def erro_no_pagamento(autor, tipo, dados, endereco_do_passageiro, codigo, reserva):
    trechos = reserva["trechos"]
    if autor != endereco_do_passageiro:
        return "o pagamento nao foi assinado por voce"
    if tipo != "travar" or dados.get("codigo") != codigo:
        return "o pagamento nao e desta reserva"
    if dados.get("motoristas") != [t["endereco_motorista"] for t in trechos]:
        return "o pagamento nao vai para os motoristas destes trechos"
    if dados.get("valores") != [em_creditos(t["preco"]) for t in trechos]:
        return "o valor pago nao confere com o preco dos trechos"
    if dados.get("trechos") != [{"empresa": t["empresa"], "origem": t["origem"],
                                 "destino": t["destino"]} for t in trechos]:
        return "o itinerario do pagamento nao confere com os trechos"
    partida = min(horario_da_partida(t["data"], t["horario"]) for t in trechos)
    if dados.get("partida") != partida:
        return "o horario de partida do pagamento nao confere"
    return None


# derruba o servidor de proposito, para os testes de falha
def derrubar_se_pedido(injecao, momento_atual):
    if injecao == momento_atual:
        os._exit(1)


class Reservas:
    def __init__(self, armazem, outras, relogio, blockchain):
        self.armazem = armazem
        self.outras = outras
        self.relogio = relogio
        self.blockchain = blockchain
        self.empresa = armazem.empresa

    def anotar(self, texto):
        print(f"[{self.empresa}] {texto}", flush=True)

    def criar_id_reserva(self):
        momento = self.relogio.ao_enviar()
        return momento, f"{momento:08d}-{self.empresa}-{uuid.uuid4().hex[:6]}"

    def reservar(self, passageiro, itens, pagamento, injecao=None):
        momento, id_reserva = self.criar_id_reserva()
        codigo = pagamento["codigo"]
        prioridade = [momento, self.empresa]
        trechos_por_empresa = agrupar_por_empresa(itens)
        participantes = sorted(trechos_por_empresa)
        self.armazem.iniciar_coordenacao(id_reserva, passageiro, itens, participantes)

        resumos = {}
        motivo_da_recusa = None
        alguma_fora_do_ar = False

        # fase 1: segurar os assentos (um erro inesperado vira recusa)
        reserva = None
        try:
            for empresa in participantes:
                deu_certo, resposta, alguma_fora_do_ar = self.pedir_preparo(
                    empresa, id_reserva, prioridade, trechos_por_empresa[empresa], codigo)
                if not deu_certo:
                    motivo_da_recusa = resposta
                    break
                for resumo in resposta:
                    resumos[identificar_trecho(resumo)] = resumo
            if motivo_da_recusa is None:
                reserva = montar_reserva(id_reserva, passageiro, itens, resumos, codigo)
        except Exception as erro:
            self.anotar(f"erro na fase 1 da reserva {id_reserva}: {erro!r}")
            motivo_da_recusa = "erro inesperado ao segurar os assentos"

        # cobranca: o valor vai para a custodia na blockchain
        if motivo_da_recusa is None:
            derrubar_se_pedido(injecao, "antes_do_pagamento")
            motivo_da_recusa = self.cobrar(id_reserva, passageiro, reserva, pagamento)

        # decisao: COMMIT so se o pagamento entrou num bloco
        if motivo_da_recusa is None:
            derrubar_se_pedido(injecao, "apos_pagamento")
            decisao = self.armazem.decidir(id_reserva, COMMIT, reserva)
        else:
            decisao = self.armazem.decidir(id_reserva, ABORT, None)

        # fase 2
        derrubar_se_pedido(injecao, "apos_decisao")
        self.avisar_empresas(id_reserva, participantes)

        if decisao == COMMIT:
            return True, reserva, False
        return False, motivo_da_recusa or "reserva cancelada", alguma_fora_do_ar

    def cobrar(self, id_reserva, passageiro, reserva, pagamento):
        try:
            autor, tipo, dados = abrir_transacao(pagamento["transacao"])
        except Recusada as recusa:
            return str(recusa)
        problema = erro_no_pagamento(autor, tipo, dados, self.armazem.endereco_de(passageiro),
                                     pagamento["codigo"], reserva)
        if problema:
            return problema

        self.armazem.anotar_pagamento(id_reserva, pagamento["codigo"], reserva)
        try:
            self.blockchain.enviar(pagamento["transacao"])
        except Recusada as recusa:
            return f"pagamento recusado: {recusa}"
        except Exception as erro:
            self.anotar(f"pagamento da reserva {id_reserva} sem confirmacao: {erro!r}")
            return self.resolver_pagamento(pagamento["codigo"])
        return None

    # nao se sabe se o pagamento entrou: a empresa anula o codigo e o que entrar
    # primeiro na blockchain decide. Devolve None se o pagamento valeu
    def resolver_pagamento(self, codigo):
        while True:
            try:
                situacao = self.blockchain.reserva(codigo)["situacao"]
                if situacao == "ANULADA":
                    return "o pagamento nao chegou a entrar na blockchain"
                if situacao != "INEXISTENTE":
                    return None
                self.blockchain.anular(codigo)
            except (Recusada, SemBlockchain):
                time.sleep(1)

    def pedir_preparo(self, empresa, id_reserva, prioridade, trechos, codigo):
        if empresa == self.empresa:
            deu_certo, resposta = self.armazem.preparar(
                id_reserva, prioridade, self.empresa, trechos, codigo)
            return deu_certo, resposta, False

        corpo = {"prioridade": prioridade, "coordenadora": self.empresa, "trechos": trechos,
                 "codigo": codigo}
        try:
            codigo, resposta = self.outras.pedir(
                empresa, "POST", f"/consorcio/reservas/{id_reserva}/preparar", corpo,
                prazo=PRAZO_DO_PREPARO)
        except NaoRespondeu:
            return False, f"a empresa {empresa} nao respondeu", True

        if codigo == 200:
            return True, resposta["trechos"], False
        return False, resposta.get("erro", f"{empresa} recusou"), False

    def avisar_empresas(self, id_reserva, empresas):
        for empresa in empresas:
            self.avisar_uma_empresa(id_reserva, empresa)

    def avisar_uma_empresa(self, id_reserva, empresa):
        acao = self.armazem.aviso_a_entregar(id_reserva)
        if acao is None:
            return

        if empresa == self.empresa:
            self.fazer_aqui(id_reserva, acao)
        else:
            try:
                codigo, _ = self.outras.pedir(
                    empresa, "POST", f"/consorcio/reservas/{id_reserva}/{acao}",
                    prazo=PRAZO_DO_AVISO)
            except NaoRespondeu:
                return
            if codigo >= 500:
                return
            if codigo == 409:
                self.anotar(f"AVISO: {empresa} nao aceitou {acao} na reserva {id_reserva}")

        self.armazem.marcar_avisada(id_reserva, empresa, acao)

    def fazer_aqui(self, id_reserva, acao):
        if acao == "confirmar":
            self.armazem.confirmar(id_reserva)
        elif acao == "abortar":
            self.armazem.abortar(id_reserva)
        elif acao == "cancelar":
            self.armazem.cancelar_assentos(id_reserva)

    # cancelamentos
    def enviar_assinada(self, transacao, endereco, tipo_esperado, codigos_aceitos):
        try:
            autor, tipo, dados = abrir_transacao(transacao)
        except Recusada as recusa:
            return str(recusa)
        if autor != endereco:
            return "a transacao nao foi assinada por voce"
        if tipo != tipo_esperado or dados.get("codigo") not in codigos_aceitos:
            return f"a transacao nao e um '{tipo_esperado}' desta reserva"
        try:
            self.blockchain.enviar(transacao)
        except Recusada as recusa:
            return f"a blockchain recusou: {recusa}"
        except SemBlockchain:
            return "a blockchain nao respondeu"
        return None

    # primeiro o dinheiro, depois os assentos
    def cancelar_pelo_passageiro(self, id_reserva, passageiro, transacao):
        coordenacao = self.armazem.reserva_coordenada(id_reserva)
        if (coordenacao is None or coordenacao["passageiro"] != passageiro
                or coordenacao["decisao"] != COMMIT or coordenacao["cancelada"]):
            return "reserva nao encontrada"
        codigo = coordenacao["reserva"]["codigo_pagamento"]
        situacao = self.blockchain.reserva(codigo)["situacao"]
        if situacao == "PAGA":
            return "a viagem ja foi concluida e paga"
        if situacao == "TRAVADA":
            problema = self.enviar_assinada(transacao, self.armazem.endereco_de(passageiro),
                                            "cancelar", {codigo})
            if problema:
                return problema
        return self.cancelar_reserva(id_reserva, passageiro=passageiro)

    def cancelar_reserva(self, id_reserva, passageiro=None, motivo=None):
        problema = self.armazem.cancelar_coordenacao(id_reserva, passageiro, motivo)
        if problema:
            return problema
        self.anotar(f"reserva {id_reserva} cancelada ({motivo or 'pelo passageiro'})")
        self.avisar_empresas(id_reserva, self.armazem.quem_participa(id_reserva))
        return None

    def reservas_da_carona(self, id_carona):
        return [dict(self.blockchain.reserva(r["codigo_pagamento"]), id_reserva=r["id_reserva"])
                for r in self.armazem.reservas_da_carona(id_carona)]

    def cancelar_carona(self, id_carona, motorista, desistencias):
        if not self.armazem.e_carona_de(id_carona, motorista):
            return "carona nao encontrada"
        travadas = {r["codigo"] for r in self.reservas_da_carona(id_carona)
                    if r["situacao"] == "TRAVADA"}
        for transacao in desistencias:
            problema = self.enviar_assinada(transacao, self.armazem.endereco_de(motorista),
                                            "desistir", travadas)
            if problema:
                return problema
        if any(r["situacao"] == "TRAVADA" for r in self.reservas_da_carona(id_carona)):
            return "falta assinar a desistencia de alguma reserva dessa carona"

        problema = self.armazem.cancelar_carona(id_carona, motorista)
        if problema:
            return problema
        self.anotar(f"carona {id_carona} cancelada pelo motorista {motorista}")
        self.avisar_coordenadoras()
        return None

    def avisar_coordenadoras(self):
        for id_reserva, coordenadora, carona in self.armazem.reservas_sem_carona():
            motivo = f"o motorista cancelou a carona {carona}"
            if coordenadora == self.empresa:
                self.cancelar_reserva(id_reserva, motivo=motivo)
                continue
            try:
                self.outras.pedir(
                    coordenadora, "POST", f"/consorcio/reservas/{id_reserva}/carona_cancelada",
                    {"motivo": motivo}, prazo=PRAZO_DO_AVISO)
            except NaoRespondeu:
                pass

    # recuperacao e tarefas de fundo

    # reserva sem decisao vira ABORT; se o pagamento foi enviado, a blockchain decide
    def abortar_sem_decisao(self):
        for id_reserva in self.armazem.sem_decisao():
            self.armazem.decidir(id_reserva, ABORT, None)

    def decidir_pelo_pagamento(self):
        for id_reserva, pagamento in self.armazem.pagamentos_sem_decisao():
            motivo = self.resolver_pagamento(pagamento["codigo"])
            if motivo is None:
                self.armazem.decidir(id_reserva, COMMIT, pagamento["reserva"])
            else:
                self.armazem.decidir(id_reserva, ABORT, None)
            self.avisar_empresas(id_reserva, self.armazem.quem_participa(id_reserva))

    def repetir_para_sempre(self, nome, tarefa):
        while True:
            try:
                tarefa()
            except Exception as erro:
                self.anotar(f"{nome}: {erro}")
            time.sleep(PAUSA_ENTRE_RONDAS)

    def rodar_entregador(self):
        self.repetir_para_sempre("entregador", self.reenviar_avisos)

    def reenviar_avisos(self):
        for id_reserva, faltam in self.armazem.avisos_pendentes():
            self.avisar_empresas(id_reserva, faltam)
        self.avisar_coordenadoras()

    def rodar_vigia(self):
        self.repetir_para_sempre("vigia", self.vigiar)

    def vigiar(self):
        for reserva in self.armazem.retencoes_vencidas():
            id_reserva = reserva["id_reserva"]
            decisao = self.perguntar_decisao(id_reserva, reserva["coordenadora"])
            if decisao == COMMIT:
                self.armazem.confirmar(id_reserva)
            elif decisao == ABORT:
                self.armazem.abortar(id_reserva)
            else:
                self.armazem.adiar_vencimento(id_reserva)

    def perguntar_decisao(self, id_reserva, coordenadora):
        if coordenadora == self.empresa:
            return self.armazem.decisao_da_reserva(id_reserva)
        try:
            codigo, resposta = self.outras.pedir(
                coordenadora, "GET", f"/consorcio/reservas/{id_reserva}/decisao",
                prazo=PRAZO_DO_AVISO)
        except NaoRespondeu:
            return None
        if codigo != 200:
            return None
        return resposta.get("decisao", PENDENTE)
