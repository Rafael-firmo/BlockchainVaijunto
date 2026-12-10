# Testes da blockchain: dinheiro, assinaturas, cancelamentos, reputacao e os nos.
# uso: python -m testes.testes_blockchain

import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta

import requests

from blockchain.adulterar import adulterar
from blockchain.cadeia import conteudo_do_bloco
from blockchain.chaves import Chave, nova_transacao, resumo
from blockchain.conexao import Blockchain, Recusada
from clientes.carteira import FUSO_DO_CONSORCIO, pagamento_do_itinerario
from clientes.cliente import Cliente, Erro, trechos_para_reservar
from testes import simulador
from testes.testes_reservas import (NOMES, PASTA_DO_CODIGO, cancelar_carona, cancelar_reserva,
                                    entrar, esperar_ate, exigir_regras, id_da_carona_de,
                                    itinerario_com, nome_novo, reservar, rodar_testes, saldo,
                                    tres_empresas)


def no_direto(cluster, nome="empresac"):
    """A blockchain sem passar por nenhuma empresa."""
    return Blockchain(cluster.urls_dos_nos[nome])


def deve_falhar(acao, trecho_da_mensagem):
    try:
        acao()
    except (Erro, Recusada) as erro:
        assert trecho_da_mensagem in str(erro), f"esperava '{trecho_da_mensagem}', veio '{erro}'"
        return
    raise AssertionError(f"deveria ter falhado com '{trecho_da_mensagem}'")


def daqui_a(minutos):
    momento = datetime.now(FUSO_DO_CONSORCIO) + timedelta(minutes=minutos)
    return momento.strftime("%d/%m/%Y"), momento.strftime("%H:%M")


def carteira_de(url, usuario):
    return entrar(url, usuario).pedir("GET", "/api/carteira")


def reserva_da_carona(motorista, codigo):
    for reserva in motorista.pedir("GET", f"/api/caronas/{id_da_carona_de(motorista)}/reservas")["reservas"]:
        if reserva["codigo"] == codigo:
            return reserva
    raise AssertionError("reserva nao encontrada na carona")


def ultimos_hashes(cluster):
    hashes = {}
    for nome, url in cluster.urls_dos_nos.items():
        try:
            hashes[nome] = requests.get(url + "/estado", timeout=2).json()["ultimo_hash"]
        except requests.RequestException:
            hashes[nome] = None
    return hashes


def todos_os_nos_iguais(cluster):
    hashes = ultimos_hashes(cluster)
    return None not in hashes.values() and len(set(hashes.values())) == 1


def log_do_no(cluster, nome):
    with open(os.path.join(cluster.pasta, f"no_{nome}.log")) as arquivo:
        return arquivo.read()


# dois pagamentos ao mesmo tempo com saldo para um só: a rede aceita um
def teste_gasto_duplo():
    with tres_empresas(6000, assentos=5) as cluster:
        ana = entrar(cluster.urls["vaijunto"], nome_novo("ana"), recarga=95)
        itinerarios = simulador.buscar_itinerarios(ana, "Salvador", "Montes Claros")["itinerarios"]
        resultados = []

        def pedir(trechos):
            resultados.append(reservar(ana, trechos))

        threads = [threading.Thread(target=pedir, args=(it["trechos"],)) for it in itinerarios[:2]]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        aceitos = [r for codigo, r in resultados if codigo == 201]
        assert len(aceitos) == 1, resultados
        recusado = [r for codigo, r in resultados if codigo != 201][0]
        assert "saldo insuficiente" in recusado["erro"], recusado
        assert saldo(ana) == 95 - aceitos[0]["preco_total"]
        exigir_regras(cluster)


def teste_ninguem_age_no_lugar_de_outro():
    with tres_empresas(6010, assentos=5) as cluster:
        url = cluster.urls["vaijunto"]
        ana = entrar(url, nome_novo("ana"), recarga=200)
        bia = entrar(url, nome_novo("bia"), recarga=200)
        trechos = itinerario_com(ana, NOMES)

        # pagamento com valor menor do que o preco: a empresa recusa e solta os assentos
        barato = [dict(t, preco=1) for t in trechos]
        corpo = {"trechos": trechos_para_reservar(trechos),
                 "pagamento": pagamento_do_itinerario(ana.carteira, barato)}
        deve_falhar(lambda: ana.pedir("POST", "/api/reservas", corpo), "valor pago nao confere")

        # pagamento com o itinerario trocado: tambem recusado
        trocado = [dict(t, destino="Recife") for t in trechos]
        corpo = {"trechos": trechos_para_reservar(trechos),
                 "pagamento": pagamento_do_itinerario(ana.carteira, trocado)}
        deve_falhar(lambda: ana.pedir("POST", "/api/reservas", corpo), "itinerario do pagamento")

        codigo, reserva = reservar(ana, trechos)
        assert codigo == 201, reserva
        da_ana = {"codigo": reserva["codigo_pagamento"]}

        # bia assina um cancelamento da reserva da ana e manda direto num no
        deve_falhar(lambda: no_direto(cluster).enviar(bia.assinar("cancelar", da_ana)),
                    "so o passageiro cancela")

        # bia tenta usar a sessao da ana com a assinatura dela
        falsa = bia.assinar("transferir", {"para": ana.carteira.endereco, "valor": 1})
        deve_falhar(lambda: ana.pedir("POST", "/api/blockchain/transacao", {"transacao": falsa}),
                    "nao foi assinada por voce")

        # transacao da ana alterada no caminho: a assinatura deixa de bater
        alterada = ana.assinar("transferir", {"para": bia.carteira.endereco, "valor": 10})
        alterada["dados"]["valor"] = 10000
        deve_falhar(lambda: ana.pedir("POST", "/api/blockchain/transacao", {"transacao": alterada}),
                    "assinatura invalida")
        deve_falhar(lambda: no_direto(cluster).enviar(alterada), "assinatura invalida")

        # a mesma transacao enviada duas vezes so conta uma
        transferencia = ana.assinar("transferir", {"para": bia.carteira.endereco, "valor": 1000})
        ana.pedir("POST", "/api/blockchain/transacao", {"transacao": transferencia})
        ana.pedir("POST", "/api/blockchain/transacao", {"transacao": transferencia})
        assert saldo(bia) == 210

        exigir_regras(cluster)


def teste_cancelar_com_antecedencia_devolve_tudo():
    with tres_empresas(6020, assentos=5) as cluster:
        ana = entrar(cluster.urls["vaijunto"], nome_novo("ana"), recarga=200)
        codigo, reserva = reservar(ana, itinerario_com(ana, NOMES))
        assert codigo == 201, reserva
        assert saldo(ana) == 200 - reserva["preco_total"]

        cancelar_reserva(ana, reserva)
        carteira = ana.pedir("GET", "/api/carteira")
        assert carteira["saldo"] == 200
        assert carteira["reputacao"]["cancelamentos_tardios"] == 0
        exigir_regras(cluster)

    # menos de 24 h: metade para os motoristas e cancelamento tardio na reputacao
def teste_cancelamento_tardio():
    data, horario = daqui_a(180)
    with tres_empresas(6030, assentos=5, data=data, horario=horario) as cluster:
        urls = cluster.urls
        motoristas = [("vaijunto", "motorista0"), ("empresab", "motorista1"),
                      ("empresac", "motorista2")]
        antes = {m: carteira_de(urls[e], m)["saldo"] for e, m in motoristas}

        nome_da_ana = nome_novo("ana")
        ana = entrar(urls["vaijunto"], nome_da_ana, recarga=200)
        codigo, reserva = reservar(ana, itinerario_com(ana, NOMES, data=data))
        assert codigo == 201, reserva

        cancelar_reserva(ana, reserva)
        carteira = ana.pedir("GET", "/api/carteira")
        assert carteira["saldo"] == 200 - reserva["preco_total"] / 2
        assert carteira["reputacao"]["cancelamentos_tardios"] == 1
        for (empresa, motorista), trecho in zip(motoristas, reserva["trechos"]):
            ganho = carteira_de(urls[empresa], motorista)["saldo"] - antes[motorista]
            assert abs(ganho - trecho["preco"] / 2) < 0.01, (motorista, ganho)

        # a reputacao vai junto para outra empresa (mesmo usuario e senha = mesma chave)
        na_b = entrar(urls["empresab"], nome_da_ana).pedir("GET", "/api/carteira")
        assert na_b["endereco"] == carteira["endereco"]
        assert na_b["reputacao"]["cancelamentos_tardios"] == 1

        # e nao da para fugir dela com outro usuario e o mesmo documento
        deve_falhar(lambda: Cliente(urls["empresab"]).entrar(
            nome_novo("ana-nova"), "outra senha", f"documento de {nome_da_ana}"),
            "documento ja tem cadastro")

    # motorista desiste em cima da hora: passageiro recebe tudo, motorista ganha cancelamento tardio
        bia = entrar(urls["vaijunto"], nome_novo("bia"), recarga=200)
        assert reservar(bia, itinerario_com(bia, NOMES, data=data))[0] == 201
        motorista1 = entrar(urls["empresab"], "motorista1")
        cancelar_carona(motorista1, id_da_carona_de(motorista1))
        assert saldo(bia) == 200
        reputacao = motorista1.pedir("GET", "/api/carteira")["reputacao"]
        assert reputacao["cancelamentos_tardios"] == 1
        exigir_regras(cluster)

    # o valor so sai quando todos os motoristas concluem; depois cada um avalia uma vez
def teste_viagem_completa_e_reputacao():
    data, horario = daqui_a(60)
    with tres_empresas(6040, assentos=5, data=data, horario=horario) as cluster:
        urls = cluster.urls
        motoristas = [entrar(urls["vaijunto"], "motorista0"), entrar(urls["empresab"], "motorista1"),
                      entrar(urls["empresac"], "motorista2")]

        ana = entrar(urls["vaijunto"], nome_novo("ana"), recarga=200)
        caio = entrar(urls["empresac"], nome_novo("caio"), recarga=200)
        _, reserva_da_ana = reservar(ana, itinerario_com(ana, NOMES, data=data))
        _, reserva_do_caio = reservar(caio, itinerario_com(caio, NOMES, data=data))
        da_ana = {"codigo": reserva_da_ana["codigo_pagamento"]}
        do_caio = {"codigo": reserva_do_caio["codigo_pagamento"]}

        nota_cedo = dict(da_ana, avaliado=motoristas[0].carteira.endereco, nota=5, comentario="")
        deve_falhar(lambda: ana.mandar("avaliar", nota_cedo), "depois da viagem paga")

        motoristas[0].mandar("concluir", da_ana)
        # com a viagem ja concluida por um motorista, ninguem cancela mais
        deve_falhar(lambda: cancelar_reserva(ana, reserva_da_ana), "ja concluiu")
        deve_falhar(lambda: no_direto(cluster).enviar(motoristas[2].assinar("desistir", da_ana)),
                    "ja concluiu")
        motoristas[1].mandar("concluir", da_ana)
        assert saldo(motoristas[0]) == 0, "pagou antes de todos concluirem"
        assert reserva_da_carona(motoristas[0], da_ana["codigo"])["situacao"] == "TRAVADA"
        motoristas[2].mandar("concluir", da_ana)
        for motorista, trecho in zip(motoristas, reserva_da_ana["trechos"]):
            assert saldo(motorista) == trecho["preco"]

        # o caio nao apareceu: a viagem dele e paga, mas fica a ausencia
        motoristas[0].mandar("registrar_ausencia", do_caio)
        motoristas[1].mandar("concluir", do_caio)
        motoristas[2].mandar("concluir", do_caio)
        assert caio.pedir("GET", "/api/carteira")["reputacao"]["ausencias"] == 1

        avaliacao = dict(da_ana, avaliado=motoristas[0].carteira.endereco, nota=5, comentario="pontual")
        ana.mandar("avaliar", avaliacao)
        deve_falhar(lambda: ana.mandar("avaliar", dict(avaliacao, nota=1)), "ja avaliou")
        intrometido = dict(da_ana, avaliado=ana.carteira.endereco, nota=1, comentario="")
        deve_falhar(lambda: caio.mandar("avaliar", intrometido), "nao participou")
        motoristas[0].mandar("avaliar", dict(da_ana, avaliado=ana.carteira.endereco, nota=4, comentario=""))

        # qualquer empresa ve a mesma reputacao
        endereco = motoristas[0].carteira.endereco
        vista_da_b = motoristas[1].pedir("GET", f"/api/reputacao/{endereco}")
        vista_da_c = caio.pedir("GET", f"/api/reputacao/{endereco}")
        assert vista_da_b == vista_da_c
        assert vista_da_b["avaliacoes"] == 1 and vista_da_b["media"] == 5
        assert ana.pedir("GET", "/api/carteira")["reputacao"]["media"] == 4
        exigir_regras(cluster)


def teste_no_cai_e_a_rede_continua():
    with tres_empresas(6060, assentos=5) as cluster:
        cluster.matar_no("empresac")
        # a empresac perdeu o proprio no e passa a usar os outros
        ana = entrar(cluster.urls["empresac"], nome_novo("ana"), recarga=200)
        assert reservar(ana, itinerario_com(ana, NOMES))[0] == 201
        bia = entrar(cluster.urls["vaijunto"], nome_novo("bia"), recarga=200)
        assert reservar(bia, itinerario_com(bia, NOMES))[0] == 201

        cluster.subir_no("empresac")
        esperar_ate(lambda: todos_os_nos_iguais(cluster), 15, "o no voltar e alcancar os outros")
        exigir_regras(cluster)


def teste_no_adulterado_e_recusado():
    with tres_empresas(6070, assentos=5) as cluster:
        ana = entrar(cluster.urls["vaijunto"], nome_novo("ana"), recarga=200)
        pasta_da_b = cluster.dados_do_no("empresab")

    # parado e adulterado: ao voltar, descarta os blocos falsos e busca os verdadeiros
        cluster.matar_no("empresab")
        adulterar(pasta_da_b)
        assert reservar(ana, itinerario_com(ana, NOMES))[0] == 201
        cluster.subir_no("empresab")
        esperar_ate(lambda: todos_os_nos_iguais(cluster), 15, "o no adulterado se corrigir")
        assert "historico local adulterado" in log_do_no(cluster, "empresab")

        # adulterado com o no rodando: ele percebe e restaura o arquivo
        adulterar(pasta_da_b)
        esperar_ate(lambda: "foi alterado com o no rodando" in log_do_no(cluster, "empresab"),
                    10, "o no perceber a adulteracao")

    # a empresab tenta empurrar sozinha um bloco que a enriquece: falta a maioria
        chave_da_b = Chave.do_arquivo(os.path.join(cluster.rede, "chaves", "empresab.key"))
        url_da_c = cluster.urls_dos_nos["empresac"]
        estado = requests.get(url_da_c + "/estado", timeout=2).json()
        bloco = {"altura": estado["altura"] + 1, "anterior": estado["ultimo_hash"],
                 "horario": int(time.time()), "proponente": "empresab",
                 "transacoes": [nova_transacao(chave_da_b, "emitir",
                                               {"para": ana.carteira.endereco, "valor": 10 ** 9})]}
        bloco["hash"] = resumo(conteudo_do_bloco(bloco))
        bloco["assinaturas"] = {"empresab": chave_da_b.assinar(bloco["hash"])}
        resposta = requests.post(url_da_c + "/consenso/fechado", json=bloco, timeout=2)
        assert resposta.status_code == 409 and "maioria" in resposta.json()["erro"], resposta.text
        assert saldo(ana) < 1000
        exigir_regras(cluster)

    # o auditor nao usa nenhum servidor de empresa
def teste_auditoria_sem_as_empresas():
    with tres_empresas(6080, assentos=5) as cluster:
        ana = entrar(cluster.urls["vaijunto"], nome_novo("ana"), recarga=200)
        bia = entrar(cluster.urls["vaijunto"], nome_novo("bia"), recarga=10)
        _, reserva = reservar(ana, itinerario_com(ana, NOMES))
        ana.mandar("transferir", {"para": bia.carteira.endereco, "valor": 500})
        for nome in NOMES:
            cluster.matar(nome)

        def auditar(*argumentos):
            ambiente = dict(os.environ, REDE=cluster.rede,
                            BLOCKCHAIN=",".join(cluster.urls_dos_nos.values()))
            return subprocess.run([sys.executable, "-m", "blockchain.auditoria", *argumentos], cwd=PASTA_DO_CODIGO,
                                  env=ambiente, capture_output=True, text=True, check=True).stdout

        relatorio = auditar("cadeia")
        assert "assinaturas da maioria" in relatorio and "DIFERENTE" not in relatorio, relatorio

        usuario = auditar("usuario", ana.carteira.endereco)
        assert f"saldo: R$ {200 - reserva['preco_total'] - 5:.2f}" in usuario, usuario
        linhas = [linha for linha in usuario.splitlines() if "bloco" in linha and "saldo" in linha]
        assert [linha.split(":", 3)[3].split()[0] for linha in linhas] == \
            ["emitir", "travar", "transferir"], usuario
        assert "+200.00" in linhas[0] and "assinado por empresa vaijunto" in linhas[0], usuario

        historico = auditar("reserva", reserva["codigo_pagamento"])
        assert "Salvador -> Feira de Santana (vaijunto)" in historico, historico
        assert "Vitoria da Conquista -> Montes Claros (empresac)" in historico, historico
        assert f"travar assinado por {ana.carteira.endereco[:12]}" in historico, historico


if __name__ == "__main__":
    rodar_testes(globals())
