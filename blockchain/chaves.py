# Hash, chaves e assinaturas. Usado pelos nós, pelas empresas e pelos clientes.

import hashlib
import json
import secrets

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


# o mesmo dado vira sempre o mesmo texto em qualquer nó, senão o hash muda
def em_texto(dados):
    return json.dumps(dados, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def resumo(dados):
    return hashlib.sha256(em_texto(dados).encode()).hexdigest()


# Ed25519: a chave privada assina; a pública, em hex, é o endereço na blockchain
class Chave:
    def __init__(self, semente):
        self.privada = Ed25519PrivateKey.from_private_bytes(semente)
        publica = self.privada.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.endereco = publica.hex()

    @classmethod
    def nova(cls):
        return cls(secrets.token_bytes(32))

    @classmethod
    def do_arquivo(cls, caminho):
        with open(caminho) as arquivo:
            return cls(bytes.fromhex(arquivo.read().strip()))

    def salvar(self, caminho):
        semente = self.privada.private_bytes_raw().hex()
        with open(caminho, "w") as arquivo:
            arquivo.write(semente)

    def assinar(self, texto):
        return self.privada.sign(texto.encode()).hex()


def assinatura_confere(endereco, texto, assinatura):
    try:
        publica = Ed25519PublicKey.from_public_bytes(bytes.fromhex(endereco))
        publica.verify(bytes.fromhex(assinatura), texto.encode())
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


def endereco_valido(texto):
    return isinstance(texto, str) and len(texto) == 64 and all(c in "0123456789abcdef" for c in texto)


def nova_transacao(chave, tipo, dados):
    corpo = {"tipo": tipo, "dados": dados, "autor": chave.endereco, "unico": secrets.token_hex(8)}
    return dict(corpo, assinatura=chave.assinar(em_texto(corpo)))


def corpo_da_transacao(transacao):
    return {campo: transacao[campo] for campo in ("tipo", "dados", "autor", "unico")}


def hash_da_transacao(transacao):
    return resumo(corpo_da_transacao(transacao))


def transacao_assinada_pelo_autor(transacao):
    try:
        corpo = corpo_da_transacao(transacao)
        return assinatura_confere(transacao["autor"], em_texto(corpo), transacao["assinatura"])
    except (KeyError, TypeError):
        return False
