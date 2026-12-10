# Regras do consórcio: o que cada transação faz com saldos, reservas e reputação.
# Todos os nós aplicam as mesmas transações na mesma ordem e chegam ao mesmo estado.
# 1 crédito = R$ 0,01.

import copy

from blockchain.chaves import endereco_valido, hash_da_transacao, transacao_assinada_pelo_autor

PRAZO_SEM_MULTA = 24 * 3600
MULTA_PERCENTUAL = 50
MAX_TRECHOS = 4
MAX_TEXTO = 160

TRAVADA = "TRAVADA"
PAGA = "PAGA"
CANCELADA = "CANCELADA"


class Recusada(Exception):
    pass


def exigir(condicao, motivo):
    if not condicao:
        raise Recusada(motivo)


def e_inteiro(valor):
    return isinstance(valor, int) and not isinstance(valor, bool)


def e_texto(valor):
    return isinstance(valor, str) and len(valor) <= MAX_TEXTO


def e_trecho(trecho):
    return (isinstance(trecho, dict) and set(trecho) == {"empresa", "origem", "destino"}
            and all(e_texto(valor) and valor for valor in trecho.values()))


class Estado:
    def __init__(self, empresas):
        self.empresas = set(empresas)
        self.documento_de = {}
        self.dono_do_documento = {}
        self.saldo = {}
        self.reservas = {}
        self.anulados = set()
        self.reservas_de = {}
        self.ocorrencias = {}
        self.ja_avaliou = set()
        self.transacoes_vistas = set()

    def copia(self):
        return copy.deepcopy(self)

    # cada regra confere tudo antes de mudar o estado: recusada não deixa nada pela metade
    def aplicar(self, transacao, agora):
        exigir(transacao_assinada_pelo_autor(transacao), "assinatura invalida")
        codigo = hash_da_transacao(transacao)
        exigir(codigo not in self.transacoes_vistas, "transacao repetida")
        regra = getattr(self, "regra_" + str(transacao["tipo"]), None)
        exigir(regra is not None, "tipo de transacao desconhecido")
        dados = transacao["dados"]
        exigir(isinstance(dados, dict), "dados mal formados")
        try:
            regra(transacao["autor"], dados, agora)
        except (KeyError, TypeError, ValueError):
            raise Recusada("dados mal formados")
        self.transacoes_vistas.add(codigo)

    # cadastro e créditos (só empresas)
    def regra_cadastrar(self, autor, dados, agora):
        usuario, documento = dados["usuario"], dados["documento"]
        exigir(autor in self.empresas, "so empresas do consorcio cadastram")
        exigir(endereco_valido(usuario), "endereco invalido")
        if self.documento_de.get(usuario) == documento:
            return
        exigir(usuario not in self.documento_de, "esta chave ja tem outro documento")
        exigir(documento not in self.dono_do_documento,
               "esse documento ja tem cadastro com outra chave")
        self.documento_de[usuario] = documento
        self.dono_do_documento[documento] = usuario

    def regra_emitir(self, autor, dados, agora):
        para, valor = dados["para"], dados["valor"]
        exigir(autor in self.empresas, "so empresas do consorcio emitem creditos")
        exigir(self.cadastrado(para), "usuario sem cadastro")
        exigir(e_inteiro(valor) and valor > 0, "valor invalido")
        self.creditar(para, valor)

    def regra_transferir(self, autor, dados, agora):
        para, valor = dados["para"], dados["valor"]
        exigir(self.cadastrado(para), "destino sem cadastro")
        exigir(e_inteiro(valor) and valor > 0, "valor invalido")
        exigir(self.saldo.get(autor, 0) >= valor, "saldo insuficiente")
        self.saldo[autor] -= valor
        self.creditar(para, valor)

    # reserva: custódia, pagamento e cancelamento
    def regra_travar(self, autor, dados, agora):
        codigo, partida = dados["codigo"], dados["partida"]
        motoristas, valores, trechos = dados["motoristas"], dados["valores"], dados["trechos"]
        exigir(isinstance(codigo, str) and codigo, "codigo invalido")
        exigir(codigo not in self.reservas, "codigo de reserva ja usado")
        exigir(codigo not in self.anulados, "esse pagamento foi anulado pela empresa")
        exigir(isinstance(motoristas, list) and isinstance(valores, list) and isinstance(trechos, list)
               and 0 < len(motoristas) == len(valores) == len(trechos) <= MAX_TRECHOS,
               "trechos mal formados")
        exigir(all(e_trecho(trecho) for trecho in trechos), "trechos mal formados")
        exigir(e_inteiro(partida) and partida > agora, "a viagem ja partiu")
        exigir(self.cadastrado(autor), "passageiro sem cadastro")
        for motorista, valor in zip(motoristas, valores):
            exigir(self.cadastrado(motorista), "motorista sem cadastro")
            exigir(motorista != autor, "o passageiro nao pode ser o motorista")
            exigir(e_inteiro(valor) and valor >= 0, "valor invalido")
        total = sum(valores)
        exigir(self.saldo.get(autor, 0) >= total, "saldo insuficiente")

        self.saldo[autor] -= total
        self.reservas[codigo] = {
            "passageiro": autor, "total": total, "partida": partida, "situacao": TRAVADA,
            "motoristas": [dict(trecho, endereco=m, valor=v, concluiu=False)
                           for m, v, trecho in zip(motoristas, valores, trechos)],
        }
        for participante in {autor, *motoristas}:
            self.reservas_de.setdefault(participante, []).append(codigo)

    # a empresa caiu sem saber se o pagamento entrou: o que entrar primeiro num
    # bloco, o pagamento ou o anular, vale
    def regra_anular(self, autor, dados, agora):
        codigo = dados["codigo"]
        exigir(autor in self.empresas, "so empresas do consorcio anulam pagamentos")
        exigir(codigo not in self.reservas, "esse pagamento ja entrou")
        self.anulados.add(codigo)

    def regra_concluir(self, autor, dados, agora):
        self.concluir_trecho(dados["codigo"], autor, agora)

    def regra_registrar_ausencia(self, autor, dados, agora):
        codigo = dados["codigo"]
        self.concluir_trecho(codigo, autor, agora)
        self.registrar(self.reservas[codigo]["passageiro"], "ausencia", autor, codigo,
                       0, "passageiro nao apareceu no embarque", agora)

    def regra_cancelar(self, autor, dados, agora):
        codigo = dados["codigo"]
        reserva = self.reserva_ativa(codigo)
        exigir(reserva["passageiro"] == autor, "so o passageiro cancela a propria reserva")
        exigir(agora < reserva["partida"], "a viagem ja partiu")
        exigir(not self.algum_motorista_concluiu(reserva), "um motorista ja concluiu essa viagem")

        retido = 0
        if reserva["partida"] - agora < PRAZO_SEM_MULTA:
            retido = reserva["total"] * MULTA_PERCENTUAL // 100
            self.registrar(autor, "cancelamento tardio", autor, codigo, 0,
                           "cancelou com menos de 24 h", agora)
        pago = self.dividir_entre_motoristas(reserva, retido)
        self.creditar(autor, reserva["total"] - pago)
        reserva["situacao"] = CANCELADA

    def regra_desistir(self, autor, dados, agora):
        codigo = dados["codigo"]
        reserva = self.reserva_ativa(codigo)
        exigir(autor in self.motoristas_da(reserva), "voce nao dirige nessa reserva")
        exigir(not self.algum_motorista_concluiu(reserva), "um motorista ja concluiu essa viagem")
        if reserva["partida"] - agora < PRAZO_SEM_MULTA:
            self.registrar(autor, "cancelamento tardio", autor, codigo, 0,
                           "motorista cancelou com menos de 24 h", agora)
        self.creditar(reserva["passageiro"], reserva["total"])
        reserva["situacao"] = CANCELADA

    # reputação
    def regra_avaliar(self, autor, dados, agora):
        codigo, avaliado = dados["codigo"], dados["avaliado"]
        nota, comentario = dados["nota"], dados["comentario"]
        reserva = self.reservas.get(codigo)
        exigir(reserva is not None and reserva["situacao"] == PAGA,
               "so da para avaliar depois da viagem paga")
        exigir(e_inteiro(nota) and 1 <= nota <= 5, "a nota vai de 1 a 5")
        exigir(e_texto(comentario), "comentario longo demais")
        exigir(self.participou(reserva, autor), "voce nao participou dessa viagem")
        exigir(self.participou(reserva, avaliado), "o avaliado nao participou dessa viagem")
        exigir(avaliado != autor, "ninguem avalia a si mesmo")
        exigir((codigo, autor, avaliado) not in self.ja_avaliou,
               "voce ja avaliou essa pessoa nessa viagem")
        self.ja_avaliou.add((codigo, autor, avaliado))
        self.registrar(avaliado, "avaliacao", autor, codigo, nota, comentario, agora)

    def regra_denunciar(self, autor, dados, agora):
        codigo, acusado, texto = dados["codigo"], dados["acusado"], dados["texto"]
        reserva = self.reservas.get(codigo)
        exigir(reserva is not None, "reserva inexistente")
        exigir(e_texto(texto), "texto longo demais")
        exigir(self.participou(reserva, autor), "voce nao participou dessa viagem")
        exigir(self.participou(reserva, acusado), "o acusado nao participou dessa viagem")
        exigir(acusado != autor, "ninguem denuncia a si mesmo")
        self.registrar(acusado, "denuncia", autor, codigo, 0, texto, agora)

    def cadastrado(self, endereco):
        return endereco in self.documento_de

    def creditar(self, endereco, valor):
        self.saldo[endereco] = self.saldo.get(endereco, 0) + valor

    def reserva_ativa(self, codigo):
        reserva = self.reservas.get(codigo)
        exigir(reserva is not None and reserva["situacao"] == TRAVADA, "a reserva nao esta ativa")
        return reserva

    def motoristas_da(self, reserva):
        return [m["endereco"] for m in reserva["motoristas"]]

    def algum_motorista_concluiu(self, reserva):
        return any(m["concluiu"] for m in reserva["motoristas"])

    def participou(self, reserva, endereco):
        return endereco == reserva["passageiro"] or endereco in self.motoristas_da(reserva)

    def registrar(self, usuario, tipo, autor, codigo, nota, texto, agora):
        self.ocorrencias.setdefault(usuario, []).append({
            "tipo": tipo, "autor": autor, "reserva": codigo,
            "nota": nota, "texto": texto, "horario": agora,
        })

    # tudo ou nada: o dinheiro só sai quando todos os motoristas concluíram
    def concluir_trecho(self, codigo, motorista, agora):
        reserva = self.reserva_ativa(codigo)
        meus_trechos = [m for m in reserva["motoristas"] if m["endereco"] == motorista]
        exigir(meus_trechos, "voce nao dirige nessa reserva")
        exigir(not meus_trechos[0]["concluiu"], "voce ja concluiu essa viagem")
        for trecho in meus_trechos:
            trecho["concluiu"] = True
        if all(m["concluiu"] for m in reserva["motoristas"]):
            self.dividir_entre_motoristas(reserva, reserva["total"])
            reserva["situacao"] = PAGA

    # proporcional ao valor de cada trecho; devolve quanto foi pago
    def dividir_entre_motoristas(self, reserva, quantia):
        if quantia == 0 or reserva["total"] == 0:
            return 0
        pago = 0
        for trecho in reserva["motoristas"]:
            parte = trecho["valor"] * quantia // reserva["total"]
            self.creditar(trecho["endereco"], parte)
            pago += parte
        return pago

    def reputacao(self, endereco):
        ocorrencias = self.ocorrencias.get(endereco, [])
        notas = [o["nota"] for o in ocorrencias if o["tipo"] == "avaliacao"]
        return {
            "endereco": endereco,
            "media": round(sum(notas) / len(notas), 2) if notas else None,
            "avaliacoes": len(notas),
            "ausencias": sum(o["tipo"] == "ausencia" for o in ocorrencias),
            "cancelamentos_tardios": sum(o["tipo"] == "cancelamento tardio" for o in ocorrencias),
            "denuncias": sum(o["tipo"] == "denuncia" for o in ocorrencias),
            "ocorrencias": ocorrencias,
        }

    def reserva(self, codigo):
        if codigo in self.anulados:
            return {"codigo": codigo, "situacao": "ANULADA"}
        if codigo not in self.reservas:
            return {"codigo": codigo, "situacao": "INEXISTENTE"}
        return dict(copy.deepcopy(self.reservas[codigo]), codigo=codigo)
