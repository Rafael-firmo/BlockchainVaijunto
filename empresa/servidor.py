# Servidor de uma empresa: /api para os clientes, /consorcio para as outras empresas.
# Assentos ficam no registro da empresa; dinheiro e reputacao ficam na blockchain.

import hashlib
import logging
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from flask import Flask, jsonify, request

from blockchain.chaves import assinatura_confere, endereco_valido
from blockchain.conexao import Recusada, SemBlockchain, abrir_transacao, ligar_blockchain
from clientes.carteira import em_creditos, em_reais, texto_do_cadastro
from empresa.armazem import Armazem
from empresa.grafo import buscar_itinerarios
from empresa.outras_empresas import NaoRespondeu, OutrasEmpresas
from empresa.relogio import Relogio
from empresa.reservas import Reservas
from empresa.validacao import (data_valida, e_numero, e_texto_preenchido, erro_na_carona,
                               erro_na_reserva, erro_no_pagamento_enviado, erro_no_preparo)

EMPRESA = os.environ.get("EMPRESA", "vaijunto")
PORTA = int(os.environ.get("PORTA", "5001"))
PASTA_DOS_DADOS = os.environ.get("DADOS", f"./dados/{EMPRESA}")
PERMITIR_INJECAO = os.environ.get("PERMITIR_INJECAO") == "1"
PRAZO_DA_BUSCA = 2.5
MAIOR_RECARGA = 1000

# travar, cancelar e desistir tem rota propria porque mexem nos assentos tambem
TIPOS_LIVRES = {"concluir", "registrar_ausencia", "avaliar", "denunciar", "transferir"}


def ler_enderecos(texto):
    enderecos = {}
    for pedaco in texto.split(","):
        pedaco = pedaco.strip()
        if not pedaco:
            continue
        nome, endereco = pedaco.split("=", 1)
        enderecos[nome.strip()] = endereco.strip().rstrip("/")
    return enderecos


def responder_erro(mensagem, codigo, **extra):
    return jsonify({"erro": mensagem, **extra}), codigo


def corpo_json():
    corpo = request.get_json(silent=True)
    return corpo if isinstance(corpo, dict) else {}


relogio = Relogio()
armazem = Armazem(EMPRESA, PASTA_DOS_DADOS)
relogio.ao_receber(armazem.maior_relogio)
outras = OutrasEmpresas(relogio, ler_enderecos(os.environ.get("PARES", "")))
blockchain = ligar_blockchain(EMPRESA)
reservas = Reservas(armazem, outras, relogio, blockchain)

app = Flask(__name__)


@app.errorhandler(SemBlockchain)
def blockchain_fora_do_ar(_):
    return responder_erro("nenhum no da blockchain respondeu", 503)


# relogio de Lamport em todo pedido
@app.before_request
def receber_relogio():
    relogio.ao_receber(request.headers.get("X-Relogio"))


@app.after_request
def devolver_relogio(resposta):
    resposta.headers["X-Relogio"] = str(relogio.atual())
    return resposta


# login e rotas dos clientes (/api)

sessoes = {}


def cifrar_senha(senha):
    return hashlib.sha256(senha.encode()).hexdigest()


def usuario_logado():
    token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    return sessoes.get(token)


# primeiro acesso: o usuario prova que tem a chave e a empresa liga a chave ao documento
def cadastrar_na_blockchain(usuario, endereco, documento, assinatura):
    if not e_texto_preenchido(documento):
        return "primeiro acesso: informe o seu documento (CPF)"
    if not assinatura_confere(endereco, texto_do_cadastro(usuario), assinatura):
        return "a assinatura do cadastro nao confere com a chave"
    try:
        blockchain.cadastrar(endereco, documento)
    except Recusada as recusa:
        return f"cadastro recusado: {recusa}"
    return None


@app.post("/api/login")
def login():
    corpo = corpo_json()
    usuario = corpo.get("usuario")
    senha = corpo.get("senha")
    endereco = corpo.get("endereco")
    if not e_texto_preenchido(usuario) or not e_texto_preenchido(senha) or not endereco_valido(endereco):
        return responder_erro("informe usuario, senha e endereco", 400)

    if not armazem.conhece(usuario):
        problema = cadastrar_na_blockchain(usuario, endereco, corpo.get("documento"),
                                           corpo.get("assinatura"))
        if problema:
            return responder_erro(problema, 400, primeiro_acesso=True)
    if not armazem.autenticar(usuario, cifrar_senha(senha), endereco):
        return responder_erro("senha incorreta", 401)
    if armazem.endereco_de(usuario) != endereco:
        return responder_erro("essa chave nao e a deste usuario", 401)

    token = uuid.uuid4().hex
    sessoes[token] = usuario
    return jsonify({"token": token, "usuario": usuario, "empresa": EMPRESA,
                    "endereco": endereco})


@app.get("/api/avisos")
def meus_avisos():
    usuario = usuario_logado()
    if usuario is None:
        return responder_erro("faca login antes", 401)
    return jsonify({"avisos": armazem.avisos_de(usuario)})


@app.get("/api/carteira")
def minha_carteira():
    usuario = usuario_logado()
    if usuario is None:
        return responder_erro("faca login antes", 401)
    endereco = armazem.endereco_de(usuario)
    return jsonify({
        "endereco": endereco,
        "saldo": em_reais(blockchain.saldo(endereco)),
        "reputacao": blockchain.reputacao(endereco),
    })


# o pagamento em dinheiro e simulado
@app.post("/api/recarga")
def recarregar():
    usuario = usuario_logado()
    if usuario is None:
        return responder_erro("faca login antes", 401)
    valor = corpo_json().get("valor")
    if not e_numero(valor) or not 0 < valor <= MAIOR_RECARGA:
        return responder_erro(f"a recarga vai de R$ 0,01 a R$ {MAIOR_RECARGA}", 400)
    endereco = armazem.endereco_de(usuario)
    blockchain.emitir(endereco, em_creditos(valor))
    return jsonify({"saldo": em_reais(blockchain.saldo(endereco))})


@app.get("/api/reputacao/<endereco>")
def reputacao(endereco):
    if not endereco_valido(endereco):
        return responder_erro("endereco invalido", 400)
    return jsonify(blockchain.reputacao(endereco))


@app.post("/api/blockchain/transacao")
def repassar_transacao():
    usuario = usuario_logado()
    if usuario is None:
        return responder_erro("faca login antes", 401)
    transacao = corpo_json().get("transacao")
    try:
        autor, tipo, _ = abrir_transacao(transacao)
    except Recusada as recusa:
        return responder_erro(str(recusa), 400)
    if autor != armazem.endereco_de(usuario):
        return responder_erro("a transacao nao foi assinada por voce", 403)
    if tipo not in TIPOS_LIVRES:
        return responder_erro(f"'{tipo}' tem rota propria na API", 400)
    try:
        bloco = blockchain.enviar(transacao)
    except Recusada as recusa:
        return responder_erro(f"a blockchain recusou: {recusa}", 409)
    return jsonify({"mensagem": "registrado na blockchain", "bloco": bloco})


@app.post("/api/caronas")
def publicar_carona():
    usuario = usuario_logado()
    if usuario is None:
        return responder_erro("faca login antes", 401)

    corpo = corpo_json()
    problema = erro_na_carona(corpo)
    if problema:
        return responder_erro(problema, 400)
    id_carona = str(uuid.uuid4())
    armazem.publicar_carona(id_carona, usuario, corpo["rota"], corpo["data"],
                            corpo["horario"], corpo["assentos"], corpo["precos"])
    return jsonify({"id": id_carona, "empresa": EMPRESA}), 201


@app.get("/api/caronas")
def minhas_caronas():
    usuario = usuario_logado()
    if usuario is None:
        return responder_erro("faca login antes", 401)
    return jsonify({"caronas": armazem.caronas_do_motorista(usuario)})


@app.get("/api/caronas/<id_carona>/reservas")
def reservas_da_carona(id_carona):
    usuario = usuario_logado()
    if usuario is None:
        return responder_erro("faca login antes", 401)
    if not armazem.e_carona_de(id_carona, usuario):
        return responder_erro("carona nao encontrada", 404)
    return jsonify({"reservas": reservas.reservas_da_carona(id_carona)})


@app.post("/api/caronas/<id_carona>/cancelar")
def cancelar_carona(id_carona):
    usuario = usuario_logado()
    if usuario is None:
        return responder_erro("faca login antes", 401)

    desistencias = corpo_json().get("desistencias", [])
    if not isinstance(desistencias, list):
        return responder_erro("desistencias deve ser uma lista de transacoes", 400)
    problema = reservas.cancelar_carona(id_carona, usuario, desistencias)
    if problema:
        return responder_erro(problema, 409)
    return jsonify({"mensagem": "carona cancelada. os passageiros receberam o valor de volta"})


def pedir_trechos_a(empresa, data):
    try:
        codigo, resposta = outras.pedir(empresa, "GET", "/consorcio/trechos",
                                        params={"data": data}, prazo=PRAZO_DA_BUSCA)
    except NaoRespondeu:
        return None
    return resposta.get("trechos") if codigo == 200 else None


def juntar_trechos(data):
    trechos = armazem.trechos_com_vaga(data)
    empresas_fora_do_ar = []
    nomes = outras.nomes()
    if not nomes:
        return trechos, empresas_fora_do_ar
    with ThreadPoolExecutor(max_workers=len(nomes)) as grupo:
        respostas = grupo.map(lambda empresa: pedir_trechos_a(empresa, data), nomes)
    for empresa, trechos_dela in zip(nomes, respostas):
        if trechos_dela is None:
            empresas_fora_do_ar.append(empresa)
        else:
            trechos.extend(trechos_dela)
    return trechos, empresas_fora_do_ar


def resumo_da_reputacao(endereco):
    try:
        completa = blockchain.reputacao(endereco)
    except Exception:
        return None
    completa.pop("ocorrencias")
    return completa


def juntar_reputacoes(trechos):
    enderecos = {t["endereco_motorista"] for t in trechos if t.get("endereco_motorista")}
    return {endereco: resumo_da_reputacao(endereco) for endereco in enderecos}


@app.get("/api/itinerarios")
def buscar():
    if usuario_logado() is None:
        return responder_erro("faca login antes", 401)

    origem = request.args.get("origem")
    destino = request.args.get("destino")
    data = request.args.get("data")
    if not origem or not destino or not data:
        return responder_erro("informe origem, destino e data", 400)
    if not data_valida(data):
        return responder_erro("data invalida, use DD/MM/AAAA", 400)

    trechos, empresas_fora_do_ar = juntar_trechos(data)
    caminhos = buscar_itinerarios(trechos, origem, destino)
    reputacoes = juntar_reputacoes([t for caminho in caminhos for t in caminho])
    itinerarios = []
    for caminho in caminhos:
        for trecho in caminho:
            trecho["reputacao_motorista"] = reputacoes.get(trecho.get("endereco_motorista"))
        itinerarios.append({
            "trechos": caminho,
            "preco_total": sum(t["preco"] for t in caminho),
            "conexoes": len(caminho),
        })
    return jsonify({"itinerarios": itinerarios, "empresas_fora_do_ar": empresas_fora_do_ar})


@app.post("/api/reservas")
def reservar():
    usuario = usuario_logado()
    if usuario is None:
        return responder_erro("faca login antes", 401)

    corpo = corpo_json()
    trechos = corpo.get("trechos")
    pagamento = corpo.get("pagamento")
    problema = (erro_na_reserva(trechos, set(outras.nomes()) | {EMPRESA})
                or erro_no_pagamento_enviado(pagamento))
    if problema:
        return responder_erro(problema, 400)

    injecao = request.headers.get("X-Injetar") if PERMITIR_INJECAO else None
    deu_certo, resultado, alguma_fora_do_ar = reservas.reservar(usuario, trechos, pagamento,
                                                                 injecao)
    if deu_certo:
        return jsonify(resultado), 201
    return responder_erro(resultado, 503 if alguma_fora_do_ar else 409)


@app.get("/api/reservas")
def minhas_reservas():
    usuario = usuario_logado()
    if usuario is None:
        return responder_erro("faca login antes", 401)
    lista = []
    for reserva in armazem.reservas_ativas(usuario):
        na_blockchain = blockchain.reserva(reserva["codigo_pagamento"])
        lista.append(dict(reserva, pagamento=na_blockchain["situacao"]))
    return jsonify({"reservas": lista})


@app.post("/api/reservas/<id_reserva>/cancelar")
def cancelar_reserva(id_reserva):
    usuario = usuario_logado()
    if usuario is None:
        return responder_erro("faca login antes", 401)

    transacao = corpo_json().get("transacao")
    problema = reservas.cancelar_pelo_passageiro(id_reserva, usuario, transacao)
    if problema:
        return responder_erro(problema, 409)
    return jsonify({"mensagem": "reserva cancelada. os motoristas serao avisados"})


# rotas entre empresas (/consorcio)
@app.get("/consorcio/trechos")
def enviar_trechos():
    data = request.args.get("data", "")
    if not data_valida(data):
        return responder_erro("data invalida", 400)
    return jsonify({"empresa": EMPRESA, "trechos": armazem.trechos_com_vaga(data)})


@app.post("/consorcio/reservas/<id_reserva>/preparar")
def preparar(id_reserva):
    corpo = corpo_json()
    problema = erro_no_preparo(corpo)
    if problema:
        return responder_erro(problema, 400)
    deu_certo, resposta = armazem.preparar(id_reserva, corpo["prioridade"],
                                           corpo["coordenadora"], corpo["trechos"],
                                           corpo.get("codigo"))
    if not deu_certo:
        return responder_erro(resposta, 409)
    return jsonify({"estado": "PREPARADO", "trechos": resposta})


@app.post("/consorcio/reservas/<id_reserva>/confirmar")
def confirmar(id_reserva):
    if not armazem.confirmar(id_reserva):
        return responder_erro("a reserva nao esta preparada aqui", 409)
    return jsonify({"estado": "CONFIRMADO"})


@app.post("/consorcio/reservas/<id_reserva>/abortar")
def abortar(id_reserva):
    if not armazem.abortar(id_reserva):
        return responder_erro("a reserva ja foi confirmada aqui", 409)
    return jsonify({"estado": "ABORTADO"})


@app.post("/consorcio/reservas/<id_reserva>/cancelar")
def cancelar_assentos(id_reserva):
    armazem.cancelar_assentos(id_reserva)
    return jsonify({"estado": "CANCELADO"})


@app.post("/consorcio/reservas/<id_reserva>/carona_cancelada")
def carona_cancelada(id_reserva):
    reservas.cancelar_reserva(id_reserva, motivo=corpo_json().get("motivo"))
    return jsonify({"ok": True})


@app.get("/consorcio/reservas/<id_reserva>/decisao")
def decisao(id_reserva):
    return jsonify({"decisao": armazem.decisao_da_reserva(id_reserva)})


@app.get("/consorcio/auditoria")
def auditoria():
    return jsonify(armazem.auditoria())


@app.get("/consorcio/blockchain")
def saude_da_blockchain():
    return jsonify(blockchain.situacao_dos_nos())


def iniciar_servidor():
    reservas.abortar_sem_decisao()
    threading.Thread(target=reservas.decidir_pelo_pagamento, daemon=True).start()
    threading.Thread(target=reservas.rodar_entregador, daemon=True).start()
    threading.Thread(target=reservas.rodar_vigia, daemon=True).start()
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    print(f"empresa {EMPRESA} na porta {PORTA}, outras: {outras.nomes()}", flush=True)
    app.run(host="0.0.0.0", port=PORTA, threaded=True)


if __name__ == "__main__":
    iniciar_servidor()
