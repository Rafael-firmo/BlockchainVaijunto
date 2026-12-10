# Testes das reservas: sobem 3 nos e 3 empresas, derrubam algumas no meio e conferem as regras.
# uso: python -m testes.testes_reservas   (ou: python -m testes.testes_reservas cancela, so alguns)

import contextlib
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid

import requests

from blockchain.gerar_rede import gerar
from clientes.cliente import Erro
from testes import simulador

PASTA_DO_CODIGO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOMES = ["vaijunto", "empresab", "empresac"]


class Cluster:
    def __init__(self, porta_base, prazo_da_retencao=3):
        self.prazo_da_retencao = prazo_da_retencao
        self.pasta = tempfile.mkdtemp(prefix="consorcio-")
        self.rede = os.path.join(self.pasta, "rede")
        gerar(NOMES, self.rede)
        self.portas = {nome: porta_base + i for i, nome in enumerate(NOMES)}
        self.urls = {nome: f"http://127.0.0.1:{porta}" for nome, porta in self.portas.items()}
        self.urls_dos_nos = {nome: f"http://127.0.0.1:{porta_base + 50 + i}"
                             for i, nome in enumerate(NOMES)}
        self.processos = {}
        self.registros = []

    def lista_de_urls(self):
        return [self.urls[nome] for nome in NOMES]

    def rodar(self, chave, programa, ambiente):
        registro = open(os.path.join(self.pasta, f"{chave}.log"), "a")
        self.registros.append(registro)
        self.processos[chave] = subprocess.Popen(
            [sys.executable, "-m", programa], cwd=PASTA_DO_CODIGO, stdout=registro,
            stderr=subprocess.STDOUT, env=dict(os.environ, PYTHONUNBUFFERED="1", REDE=self.rede,
                                               **ambiente))

    def subir_no(self, nome):
        outros = ",".join(f"{n}={self.urls_dos_nos[n]}" for n in NOMES if n != nome)
        self.rodar(f"no_{nome}", "blockchain.no", {
            "EMPRESA": nome, "NOS": outros, "DADOS": self.dados_do_no(nome),
            "PORTA": self.urls_dos_nos[nome].rsplit(":", 1)[1]})
        esperar_ate(lambda: self.responde(self.urls_dos_nos[nome] + "/estado"), 15, f"no {nome} subir")

    def dados_do_no(self, nome):
        return os.path.join(self.pasta, f"no_{nome}")

    def subir(self, nome):
        outras = ",".join(f"{n}={self.urls[n]}" for n in NOMES if n != nome)
        meu_no_primeiro = [self.urls_dos_nos[nome]] + [self.urls_dos_nos[n] for n in NOMES if n != nome]
        self.rodar(nome, "empresa.servidor", {
            "EMPRESA": nome, "PORTA": str(self.portas[nome]), "PARES": outras,
            "BLOCKCHAIN": ",".join(meu_no_primeiro), "DADOS": os.path.join(self.pasta, nome),
            "PRAZO_RETENCAO": str(self.prazo_da_retencao), "PERMITIR_INJECAO": "1"})
        esperar_ate(lambda: self.esta_no_ar(nome), 30, f"{nome} subir")

    def responde(self, url):
        try:
            return requests.get(url, timeout=1).ok
        except requests.RequestException:
            return False

    def esta_no_ar(self, nome):
        return self.responde(self.urls[nome] + "/consorcio/auditoria")

    # derruba sem aviso, como uma queda de energia
    def matar(self, nome):
        processo = self.processos[nome]
        if processo.poll() is None:
            processo.send_signal(signal.SIGKILL)
        processo.wait()

    def matar_no(self, nome):
        self.matar(f"no_{nome}")

    def esta_vivo(self, nome):
        return self.processos[nome].poll() is None

    def auditoria(self, nome):
        try:
            return requests.get(self.urls[nome] + "/consorcio/auditoria", timeout=3).json()
        except requests.RequestException:
            return None

    def encerrar(self):
        for processo in self.processos.values():
            if processo.poll() is None:
                processo.kill()
                processo.wait()
        for registro in self.registros:
            registro.close()
        shutil.rmtree(self.pasta, ignore_errors=True)

    def subir_todas(self):
        for nome in NOMES:
            self.subir_no(nome)
        for nome in NOMES:
            self.subir(nome)


@contextlib.contextmanager
def tres_empresas(porta_base, assentos, data=simulador.DATA, horario="08:00"):
    cluster = Cluster(porta_base)
    try:
        cluster.subir_todas()
        simulador.publicar_exemplos(cluster.lista_de_urls(), assentos, data, horario)
        yield cluster
    finally:
        cluster.encerrar()


# a blockchain guarda tudo entre rodadas: cada teste usa passageiros novos
def nome_novo(base):
    return f"{base}-{uuid.uuid4().hex[:6]}"


def esperar_ate(condicao, limite, descricao):
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        if condicao():
            return
        time.sleep(0.2)
    raise AssertionError(f"nao aconteceu em {limite}s: {descricao}")


def entrar(url, usuario, recarga=None):
    conexao = simulador.entrar(url, usuario)
    if recarga:
        simulador.recarregar(conexao, recarga)
    return conexao


def itinerario_com(conexao, empresas, origem="Salvador", destino="Montes Claros",
                   data=simulador.DATA):
    busca = simulador.buscar_itinerarios(conexao, origem, destino, data)
    for itinerario in busca["itinerarios"]:
        if {t["empresa"] for t in itinerario["trechos"]} == set(empresas):
            return itinerario["trechos"]
    raise AssertionError(f"nenhum itinerario com {empresas}")


def reservar(conexao, trechos, injecao=None):
    return simulador.reservar(conexao, trechos, injecao)


def reservar_e_derrubar(cluster, nome, conexao, trechos, momento):
    try:
        reservar(conexao, trechos, momento)
    except Erro:
        pass
    esperar_ate(lambda: not cluster.esta_vivo(nome), 10, f"{nome} cair")


def saldo(conexao):
    return conexao.pedir("GET", "/api/carteira")["saldo"]


def reservas_de(url, usuario):
    return entrar(url, usuario).pedir("GET", "/api/reservas")["reservas"]


def avisos_de(url, usuario):
    return entrar(url, usuario).pedir("GET", "/api/avisos")["avisos"]


def cancelar_reserva(conexao, reserva):
    transacao = conexao.assinar("cancelar", {"codigo": reserva["codigo_pagamento"]})
    return conexao.pedir("POST", f"/api/reservas/{reserva['id']}/cancelar",
                         {"transacao": transacao})


def id_da_carona_de(conexao):
    return conexao.pedir("GET", "/api/caronas")["caronas"][0]["id"]


def cancelar_carona(conexao, id_carona):
    reservas = conexao.pedir("GET", f"/api/caronas/{id_carona}/reservas")["reservas"]
    desistencias = [conexao.assinar("desistir", {"codigo": r["codigo"]})
                    for r in reservas if r["situacao"] == "TRAVADA"]
    return conexao.pedir("POST", f"/api/caronas/{id_carona}/cancelar",
                         {"desistencias": desistencias})


def assentos_retidos_em(cluster, nome):
    auditoria = cluster.auditoria(nome)
    if auditoria is None:
        return -1
    return sum(trecho["retidos"] for trecho in auditoria["trechos"])


def estados_das_reservas(cluster, nome):
    return list(cluster.auditoria(nome)["reservas_recebidas"].values())


def o_que_falta_terminar(cluster):
    for nome in NOMES:
        auditoria = cluster.auditoria(nome)
        if auditoria is None:
            return f"{nome} fora do ar"
        if any(trecho["retidos"] for trecho in auditoria["trechos"]):
            return f"{nome} ainda tem assento retido"
        if "PREPARADO" in auditoria["reservas_recebidas"].values():
            return f"{nome} ainda tem reserva so preparada"
        for id_reserva, c in auditoria["reservas_coordenadas"].items():
            if c["decisao"] is None or c["falta_avisar"]:
                return f"{nome} ainda nao entregou a decisao de {id_reserva}"
    return None


def esperar_calmaria(cluster, limite=90):
    fim = time.monotonic() + limite
    falta = None
    while time.monotonic() < fim:
        falta = o_que_falta_terminar(cluster)
        if falta is None:
            return
        time.sleep(0.5)
    raise AssertionError(f"nao se acalmou em {limite}s: {falta}")


def violacoes(cluster):
    auditorias = {nome: cluster.auditoria(nome) for nome in NOMES}
    erros = []
    vendidos_pelas_reservas = {}

    for auditoria in auditorias.values():
        for id_reserva, c in auditoria["reservas_coordenadas"].items():
            estados = {p: auditorias[p]["reservas_recebidas"].get(id_reserva)
                       for p in c["participantes"]}
            if c["decisao"] == "COMMIT" and c["cancelada"]:
                for participante, estado in estados.items():
                    if estado != "CANCELADO":
                        erros.append(f"reserva {id_reserva} cancelada, "
                                     f"mas {participante} esta {estado}")
            elif c["decisao"] == "COMMIT":
                for item in c["itens"]:
                    trecho_id = (item["empresa"], item["id_carona"], item["posicao"])
                    vendidos_pelas_reservas[trecho_id] = vendidos_pelas_reservas.get(trecho_id, 0) + 1
                for participante, estado in estados.items():
                    if estado != "CONFIRMADO":
                        erros.append(f"reserva {id_reserva} confirmada, "
                                     f"mas {participante} esta {estado}")
            elif c["decisao"] == "ABORT":
                for participante, estado in estados.items():
                    if estado == "CONFIRMADO":
                        erros.append(f"reserva {id_reserva} abortada, "
                                     f"mas {participante} confirmou")

    for nome, auditoria in auditorias.items():
        for trecho in auditoria["trechos"]:
            trecho_id = (nome, trecho["id_carona"], trecho["posicao"])
            vendidos = trecho["assentos"] - trecho["livres"]
            esperados = vendidos_pelas_reservas.get(trecho_id, 0)
            if trecho["livres"] < 0:
                erros.append(f"{trecho_id} com assentos negativos")
            if vendidos != esperados:
                erros.append(f"{trecho_id}: {vendidos} assentos vendidos, {esperados} reservas")
            if trecho["retidos"]:
                erros.append(f"{trecho_id} com {trecho['retidos']} assento(s) retido(s)")
    return erros


def exigir_regras(cluster):
    esperar_calmaria(cluster)
    erros = violacoes(cluster)
    if erros:
        raise AssertionError("regras violadas:\n  " + "\n  ".join(erros[:10]))


def rodar_carga_em_fundo(cluster, passageiros, duracao, semente):
    estatisticas = simulador.Estatisticas()
    parar = threading.Event()
    carga = threading.Thread(target=simulador.rodar_simulacao, daemon=True, kwargs={
        "urls": cluster.lista_de_urls(), "passageiros": passageiros,
        "duracao": duracao, "parar": parar, "semente": semente,
        "estatisticas": estatisticas,
    })
    carga.start()
    return estatisticas, parar, carga


def encerrar_carga(estatisticas, parar, carga):
    parar.set()
    carga.join(timeout=120)
    print("      " + estatisticas.resumo().replace("\n", "\n      "))


def teste_reserva_entre_tres_empresas():
    with tres_empresas(5900, assentos=5) as cluster:
        url = cluster.urls["vaijunto"]
        ana = nome_novo("ana")
        conexao = entrar(url, ana, recarga=200)
        trechos = itinerario_com(conexao, NOMES)

        codigo, reserva = reservar(conexao, trechos)
        assert codigo == 201, reserva
        assert len(reserva["trechos"]) == 3
        assert saldo(conexao) == 200 - reserva["preco_total"]
        assert [r["pagamento"] for r in reservas_de(url, ana)] == ["TRAVADA"]

        exigir_regras(cluster)
        for nome in NOMES:
            assert estados_das_reservas(cluster, nome) == ["CONFIRMADO"]


def teste_ultimo_assento_disputado_por_varias_empresas():
    with tres_empresas(5910, assentos=1) as cluster:
        disputantes = 12
        resultados = []
        largada = threading.Barrier(disputantes)

        def tentar(numero):
            url = cluster.lista_de_urls()[numero % 3]
            conexao = entrar(url, nome_novo(f"p{numero}"), recarga=200)
            itinerarios = simulador.buscar_itinerarios(
                conexao, "Salvador", "Montes Claros")["itinerarios"]
            escolhido = itinerarios[numero % len(itinerarios)]
            largada.wait(timeout=120)
            resultados.append(reservar(conexao, escolhido["trechos"])[0])

        threads = [threading.Thread(target=tentar, args=(n,)) for n in range(disputantes)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert resultados.count(201) == 1, f"deveria haver 1 vencedor: {sorted(resultados)}"
        assert resultados.count(409) == disputantes - 1, sorted(resultados)
        exigir_regras(cluster)


def teste_coordenadora_cai_antes_do_pagamento():
    with tres_empresas(5920, assentos=5) as cluster:
        url_a = cluster.urls["vaijunto"]
        ana = nome_novo("ana")
        conexao = entrar(url_a, ana, recarga=200)
        trechos = itinerario_com(conexao, NOMES)

        reservar_e_derrubar(cluster, "vaijunto", conexao, trechos, "antes_do_pagamento")
        esperar_ate(lambda: assentos_retidos_em(cluster, "empresab") == 1
                    and assentos_retidos_em(cluster, "empresac") >= 1,
                    10, "B e C segurarem o assento")

        url_c = cluster.urls["empresac"]
        bia = entrar(url_c, nome_novo("bia"), recarga=200)
        trechos_c = itinerario_com(bia, ["empresac"], "Vitoria da Conquista", "Montes Claros")
        assert reservar(bia, trechos_c)[0] == 201

        cluster.subir("vaijunto")
        exigir_regras(cluster)
        assert reservas_de(url_a, ana) == []
        assert saldo(entrar(url_a, ana)) == 200, "o dinheiro saiu sem a reserva existir"


# o pagamento entrou e a empresa caiu antes de decidir: ao voltar, confirma pela blockchain
def teste_coordenadora_cai_depois_do_pagamento():
    with tres_empresas(5925, assentos=5) as cluster:
        url_a = cluster.urls["vaijunto"]
        ana = nome_novo("ana")
        conexao = entrar(url_a, ana, recarga=200)
        trechos = itinerario_com(conexao, NOMES)

        reservar_e_derrubar(cluster, "vaijunto", conexao, trechos, "apos_pagamento")
        cluster.subir("vaijunto")
        exigir_regras(cluster)

        reservas = reservas_de(url_a, ana)
        assert len(reservas) == 1 and reservas[0]["pagamento"] == "TRAVADA", reservas
        for nome in NOMES:
            assert estados_das_reservas(cluster, nome) == ["CONFIRMADO"]


def teste_coordenadora_cai_depois_da_decisao():
    with tres_empresas(5930, assentos=5) as cluster:
        url_a = cluster.urls["vaijunto"]
        ana = nome_novo("ana")
        conexao = entrar(url_a, ana, recarga=200)
        trechos = itinerario_com(conexao, NOMES)

        reservar_e_derrubar(cluster, "vaijunto", conexao, trechos, "apos_decisao")
        assert assentos_retidos_em(cluster, "empresab") == 1

        cluster.subir("vaijunto")
        exigir_regras(cluster)
        assert len(reservas_de(url_a, ana)) == 1
        for nome in NOMES:
            assert estados_das_reservas(cluster, nome) == ["CONFIRMADO"]


def teste_carga_com_queda_de_participante():
    with tres_empresas(5940, assentos=5000) as cluster:
        estatisticas, parar, carga = rodar_carga_em_fundo(
            cluster, passageiros=24, duracao=30, semente=7)

        time.sleep(10)
        cluster.matar("empresab")
        antes = estatisticas.quantas(simulador.RESERVOU)
        time.sleep(8)
        durante = estatisticas.quantas(simulador.RESERVOU)
        cluster.subir("empresab")
        time.sleep(8)
        encerrar_carga(estatisticas, parar, carga)

        assert durante > antes, "as outras empresas pararam de reservar enquanto B estava fora"
        assert estatisticas.quantas(simulador.RESERVOU) > durante, \
            "nada foi reservado depois que B voltou"
        exigir_regras(cluster)


def teste_carga_com_queda_da_coordenadora_no_meio():
    with tres_empresas(5950, assentos=5000) as cluster:
        estatisticas, parar, carga = rodar_carga_em_fundo(
            cluster, passageiros=24, duracao=25, semente=11)

        time.sleep(6)
        for nome in ["vaijunto", "empresac"]:
            time.sleep(3)
            cluster.matar(nome)
            time.sleep(2)
            cluster.subir(nome)
        time.sleep(3)
        encerrar_carga(estatisticas, parar, carga)

        exigir_regras(cluster)


# motorista0: vaijunto, motorista1: empresab, motorista2: empresac
def teste_passageiro_cancela_reserva():
    with tres_empresas(5960, assentos=5) as cluster:
        url = cluster.urls["vaijunto"]
        conexao = entrar(url, nome_novo("ana"), recarga=200)
        codigo, reserva = reservar(conexao, itinerario_com(conexao, NOMES))
        assert codigo == 201, reserva

        cancelar_reserva(conexao, reserva)
        assert conexao.pedir("GET", "/api/reservas")["reservas"] == []
        try:
            cancelar_reserva(conexao, reserva)
            raise AssertionError("cancelou a mesma reserva duas vezes")
        except Erro as erro:
            assert erro.codigo == 409

        exigir_regras(cluster)
        for nome in NOMES:
            assert estados_das_reservas(cluster, nome) == ["CANCELADO"]
            assert all(t["livres"] == 5 for t in cluster.auditoria(nome)["trechos"])

        for nome, motorista in [("vaijunto", "motorista0"), ("empresab", "motorista1"),
                                ("empresac", "motorista2")]:
            avisos = avisos_de(cluster.urls[nome], motorista)
            assert len(avisos) == 1 and "cancelou" in avisos[0], avisos


def teste_motorista_cancela_carona():
    with tres_empresas(5970, assentos=5) as cluster:
        url_a = cluster.urls["vaijunto"]
        url_b = cluster.urls["empresab"]
        ana = nome_novo("ana")
        conexao = entrar(url_a, ana, recarga=200)
        assert reservar(conexao, itinerario_com(conexao, NOMES))[0] == 201

        motorista1 = entrar(url_b, "motorista1")
        id_carona = id_da_carona_de(motorista1)
        cancelar_carona(motorista1, id_carona)

        esperar_ate(lambda: reservas_de(url_a, ana) == [], 10, "a reserva da ana sumir")
        exigir_regras(cluster)
        assert saldo(conexao) == 200, "a ana nao recebeu o valor de volta"

        avisos_da_ana = avisos_de(url_a, ana)
        assert len(avisos_da_ana) == 1 and "motorista cancelou" in avisos_da_ana[0], avisos_da_ana
        assert len(avisos_de(url_a, "motorista0")) == 1
        assert len(avisos_de(cluster.urls["empresac"], "motorista2")) == 1
        assert avisos_de(url_b, "motorista1") == []

        busca = simulador.buscar_itinerarios(conexao, "Salvador", "Montes Claros")
        for itinerario in busca["itinerarios"]:
            assert all(t["id_carona"] != id_carona for t in itinerario["trechos"])
        assert motorista1.pedir("GET", "/api/caronas")["caronas"] == []


def teste_carona_cancelada_com_coordenadora_fora_do_ar():
    with tres_empresas(5980, assentos=5) as cluster:
        url_a = cluster.urls["vaijunto"]
        url_b = cluster.urls["empresab"]
        ana = nome_novo("ana")
        conexao = entrar(url_a, ana, recarga=200)
        assert reservar(conexao, itinerario_com(conexao, NOMES))[0] == 201

        cluster.matar("vaijunto")
        motorista1 = entrar(url_b, "motorista1")
        cancelar_carona(motorista1, id_da_carona_de(motorista1))

        cluster.subir("vaijunto")
        esperar_ate(lambda: reservas_de(url_a, ana) == [], 15, "a reserva da ana sumir")
        exigir_regras(cluster)
        assert len(avisos_de(url_a, ana)) == 1


def rodar_testes(espaco):
    so_estes = sys.argv[1:]
    testes = [(nome, funcao) for nome, funcao in sorted(espaco.items())
              if nome.startswith("teste_") and callable(funcao)
              and (not so_estes or any(parte in nome for parte in so_estes))]
    falhas = 0
    for nome, funcao in testes:
        inicio = time.monotonic()
        try:
            funcao()
            print(f"PASSOU  {nome}  ({time.monotonic() - inicio:.1f}s)", flush=True)
        except Exception:
            falhas += 1
            print(f"FALHOU  {nome}", flush=True)
            traceback.print_exc()
    print(f"\n{len(testes) - falhas}/{len(testes)} testes passaram")
    sys.exit(1 if falhas else 0)


if __name__ == "__main__":
    rodar_testes(globals())
