# Carteira do usuário. A chave nasce e fica no computador dele: nem a empresa assina no seu lugar.

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from blockchain.chaves import Chave, nova_transacao

FUSO_DO_CONSORCIO = timezone(timedelta(hours=-3))
CREDITOS_POR_REAL = 100


def em_creditos(reais):
    return round(reais * CREDITOS_POR_REAL)


def em_reais(creditos):
    return creditos / CREDITOS_POR_REAL


def horario_da_partida(data, horario):
    momento = datetime.strptime(f"{data} {horario}", "%d/%m/%Y %H:%M")
    return int(momento.replace(tzinfo=FUSO_DO_CONSORCIO).timestamp())


# só um resumo: com a senha o servidor poderia recriar a chave do usuário
def senha_para_o_servidor(usuario, senha):
    return hashlib.sha256(f"login:{usuario}:{senha}".encode()).hexdigest()


def texto_do_cadastro(usuario):
    return f"VaiJunto: cadastro de {usuario}"


# mesmo usuário e senha = mesma chave em qualquer computador (por isso a senha precisa ser forte)
def chave_do_usuario(usuario, senha):
    semente = hashlib.scrypt(senha.encode(), salt=f"vaijunto:{usuario}".encode(),
                             n=2 ** 14, r=8, p=1, dklen=32)
    return Chave(semente)


class Carteira:
    def __init__(self, usuario, senha):
        self.chave = chave_do_usuario(usuario, senha)
        self.endereco = self.chave.endereco

    def assinar(self, tipo, dados):
        return nova_transacao(self.chave, tipo, dados)

    def assinar_texto(self, texto):
        return self.chave.assinar(texto)


def pagamento_do_itinerario(carteira, trechos):
    codigo = secrets.token_hex(16)
    transacao = carteira.assinar("travar", {
        "codigo": codigo,
        "motoristas": [t["endereco_motorista"] for t in trechos],
        "valores": [em_creditos(t["preco"]) for t in trechos],
        "partida": min(horario_da_partida(t["data"], t["horario"]) for t in trechos),
        "trechos": [{"empresa": t["empresa"], "origem": t["origem"], "destino": t["destino"]}
                    for t in trechos],
    })
    return {"codigo": codigo, "transacao": transacao}
