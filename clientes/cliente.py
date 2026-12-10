# Base dos clientes de terminal.

import os
from datetime import datetime

import requests

from clientes.carteira import (FUSO_DO_CONSORCIO, Carteira, em_creditos, senha_para_o_servidor,
                              texto_do_cadastro)

URL_PADRAO = os.environ.get("EMPRESA_URL", "http://127.0.0.1:5001")


class Erro(Exception):
    def __init__(self, mensagem, codigo=None, dados=None):
        super().__init__(mensagem)
        self.codigo = codigo
        self.dados = dados or {}


class Cliente:
    def __init__(self, url=URL_PADRAO):
        self.url = url.rstrip("/")
        self.token = None
        self.carteira = None

    def pedir(self, metodo, caminho, corpo=None, params=None, cabecalhos=None):
        cabecalhos = dict(cabecalhos or {})
        if self.token:
            cabecalhos["Authorization"] = f"Bearer {self.token}"
        try:
            resposta = requests.request(metodo, self.url + caminho, json=corpo,
                                        params=params, headers=cabecalhos, timeout=90)
        except requests.RequestException:
            raise Erro(f"nao consegui falar com {self.url}")
        try:
            dados = resposta.json()
        except ValueError:
            dados = {}
        if resposta.status_code >= 400:
            raise Erro(dados.get("erro", f"erro {resposta.status_code}"),
                       resposta.status_code, dados)
        return dados

    def entrar(self, usuario, senha, documento=None):
        self.carteira = Carteira(usuario, senha)
        corpo = {"usuario": usuario, "senha": senha_para_o_servidor(usuario, senha),
                 "endereco": self.carteira.endereco}
        if documento:
            corpo["documento"] = documento
            corpo["assinatura"] = self.carteira.assinar_texto(texto_do_cadastro(usuario))
        dados = self.pedir("POST", "/api/login", corpo)
        self.token = dados["token"]
        return dados

    def assinar(self, tipo, dados):
        return self.carteira.assinar(tipo, dados)

    def mandar(self, tipo, dados):
        transacao = self.carteira.assinar(tipo, dados)
        return self.pedir("POST", "/api/blockchain/transacao", {"transacao": transacao})


def trechos_para_reservar(trechos_do_itinerario):
    return [{"empresa": t["empresa"], "id_carona": t["id_carona"], "posicao": t["posicao"]}
            for t in trechos_do_itinerario]


def escolher(lista, pergunta):
    escolha = input(pergunta).strip()
    if not escolha.isdigit() or not 1 <= int(escolha) <= len(lista):
        return None
    return lista[int(escolha) - 1]


def ler_nota():
    nota = input("nota de 1 a 5: ").strip()
    return int(nota) if nota in {"1", "2", "3", "4", "5"} else None


def descrever_reputacao(reputacao):
    if reputacao is None:
        return "reputacao indisponivel"
    media = f"nota {reputacao['media']:.1f}" if reputacao["media"] is not None else "sem notas"
    return (f"{media} ({reputacao['avaliacoes']} aval.), {reputacao['ausencias']} ausencia(s), "
            f"{reputacao['cancelamentos_tardios']} cancel. tardio(s), "
            f"{reputacao['denuncias']} denuncia(s)")


def ver_carteira(conexao):
    dados = conexao.pedir("GET", "/api/carteira")
    print(f"  endereco: {dados['endereco']}")
    print(f"  saldo: R$ {dados['saldo']:.2f}")
    print(f"  reputacao: {descrever_reputacao(dados['reputacao'])}")
    for ocorrencia in dados["reputacao"]["ocorrencias"]:
        quando = datetime.fromtimestamp(ocorrencia["horario"], FUSO_DO_CONSORCIO).strftime("%d/%m %H:%M")
        nota = f" nota {ocorrencia['nota']}" if ocorrencia["tipo"] == "avaliacao" else ""
        print(f"    {quando} {ocorrencia['tipo']}{nota}: {ocorrencia['texto']}")


def recarregar(conexao):
    try:
        valor = float(input("valor da recarga em R$: ").replace(",", "."))
    except ValueError:
        print("  valor invalido")
        return
    dados = conexao.pedir("POST", "/api/recarga", {"valor": valor})
    print(f"  saldo agora: R$ {dados['saldo']:.2f}")


def transferir(conexao):
    para = input("endereco de quem recebe: ").strip().lower()
    try:
        valor = float(input("valor em R$: ").replace(",", "."))
    except ValueError:
        print("  valor invalido")
        return
    conexao.mandar("transferir", {"para": para, "valor": em_creditos(valor)})
    print("  transferencia registrada na blockchain")


def ver_avisos(conexao):
    avisos = conexao.pedir("GET", "/api/avisos")["avisos"]
    if not avisos:
        print("  nenhum aviso")
    for aviso in avisos:
        print(f"  * {aviso}")


def entrar_pelo_terminal(conexao):
    while True:
        usuario = input("usuario: ").strip()
        senha = input("senha: ").strip()
        try:
            dados = conexao.entrar(usuario, senha)
        except Erro as erro:
            if not erro.dados.get("primeiro_acesso"):
                print(f"  {erro}\n")
                continue
            documento = input("primeiro acesso nesta empresa. documento (CPF): ").strip()
            try:
                dados = conexao.entrar(usuario, senha, documento)
            except Erro as erro:
                print(f"  {erro}\n")
                continue
        print(f"entrou na empresa {dados['empresa']}\n")
        return


def rodar_menu(conexao, opcoes):
    while True:
        print()
        for numero, (texto, _) in enumerate(opcoes, 1):
            print(f"  {numero}) {texto}")
        print("  0) sair")

        escolha = input("> ").strip()
        if escolha == "0":
            return
        if not escolha.isdigit() or not 1 <= int(escolha) <= len(opcoes):
            continue

        _, funcao = opcoes[int(escolha) - 1]
        try:
            funcao(conexao)
        except Erro as erro:
            print(f"  {erro}")
            if erro.codigo == 401:
                print("  o servidor reiniciou, entre de novo")
                entrar_pelo_terminal(conexao)


def iniciar_cliente(opcoes):
    conexao = Cliente()
    entrar_pelo_terminal(conexao)
    rodar_menu(conexao, opcoes + [("carteira e reputacao", ver_carteira),
                                  ("recarregar creditos", recarregar),
                                  ("transferir creditos", transferir),
                                  ("avisos", ver_avisos)])
