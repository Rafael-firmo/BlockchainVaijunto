# API REST do consórcio

Cada empresa serve duas APIs na mesma porta (padrão 5001):

- `/api/...` para os clientes da própria empresa (motorista e passageiro)
- `/consorcio/...` para as outras empresas

Corpo e resposta sempre em JSON. Datas em `DD/MM/AAAA`, horários em `HH:MM`
(horário de Brasília, UTC-3).

Assentos ficam nos servidores das empresas, como no Problema 2. Dinheiro e
reputação ficam na blockchain: as empresas só repassam transações que o próprio
usuário assinou, e conferem o que foi assinado antes de repassar.

Toda requisição e toda resposta carrega o cabeçalho `X-Relogio` com o valor do
relógio lógico de Lamport de quem enviou. Quem recebe faz
`relogio = max(relogio, recebido) + 1`.

![diagrama de sequência](diagrama_sequencia.png)

## Identificador da reserva

Cada reserva tem um `id_reserva` criado pela empresa que recebeu o pedido do
passageiro (a coordenadora daquela reserva):
`<relogio>-<empresa>-<6 hex>`, por exemplo `00000011-vaijunto-7a0e14`. As outras
empresas só conhecem o `id_reserva` e os trechos. O nome do passageiro nunca sai
da empresa dele.

---

## API entre empresas (`/consorcio`)

| Método | Recurso | Para quê |
|---|---|---|
| GET | `/consorcio/trechos?data=` | trechos com vaga numa data |
| POST | `/consorcio/reservas/{id}/preparar` | segurar assentos (fase 1) |
| POST | `/consorcio/reservas/{id}/confirmar` | decisão COMMIT (fase 2) |
| POST | `/consorcio/reservas/{id}/abortar` | decisão ABORT (fase 2) |
| POST | `/consorcio/reservas/{id}/cancelar` | a reserva confirmada foi cancelada: devolver os assentos |
| POST | `/consorcio/reservas/{id}/carona_cancelada` | a dona de um trecho avisa a coordenadora que o motorista cancelou a carona |
| GET | `/consorcio/reservas/{id}/decisao` | a coordenadora diz como a reserva terminou |
| GET | `/consorcio/auditoria` | fotografia do estado (testes) |
| GET | `/consorcio/blockchain` | situação dos nós que a empresa usa |

### GET /consorcio/trechos?data=10/12/2026

Resposta `200`:

```json
{
  "empresa": "empresab",
  "trechos": [
    {"empresa": "empresab", "id_carona": "c2d6...", "posicao": 0,
     "origem": "Feira de Santana", "destino": "Vitoria da Conquista",
     "data": "10/12/2026", "horario": "08:00", "preco": 35.0,
     "assentos": 4, "livres": 3, "retidos": 1}
  ]
}
```

`livres` são os assentos ainda não confirmados. `retidos` são os que estão
segurados por reservas em andamento. Erro `400` se a data for inválida.

### POST /consorcio/reservas/{id}/preparar

Pede à empresa que segure um assento em cada trecho listado. Ou segura todos os
trechos pedidos a esta empresa, ou nenhum.

```json
{
  "prioridade": [17, "vaijunto"],
  "coordenadora": "vaijunto",
  "codigo": "4b0e...",
  "trechos": [{"id_carona": "c2d6...", "posicao": 0}]
}
```

- `prioridade`: `[relogio de Lamport, empresa]` do pedido. Define quem passa primeiro em disputa.
- `coordenadora`: a quem perguntar como a reserva terminou, se a decisão demorar.
- `codigo`: o código do pagamento na blockchain. A dona do trecho guarda, para o
  motorista poder concluir a viagem ou desistir dela depois.

Respostas:

| Código | Quando | Corpo |
|---|---|---|
| 200 | segurado (ou já estava segurado: repetir é inofensivo) | `{"estado": "PREPARADO", "trechos": [{empresa, id_carona, posicao, origem, destino, data, preco}]}` |
| 400 | corpo mal formado (prioridade, coordenadora ou trechos) | `{"erro": "..."}` |
| 409 | sem vaga, trecho muito disputado, carona cancelada, ou a reserva já foi abortada | `{"erro": "..."}` |

### POST /consorcio/reservas/{id}/confirmar

Sem corpo. O assento segurado vira vendido.

| Código | Quando | Corpo |
|---|---|---|
| 200 | confirmado (repetir é inofensivo) | `{"estado": "CONFIRMADO"}` |
| 409 | esta empresa não tem essa reserva preparada, ou ela foi abortada | `{"erro": "..."}` |

### POST /consorcio/reservas/{id}/abortar

Sem corpo. Solta o assento segurado. Se a reserva nunca chegou aqui, deixa uma
marca para recusar um pedido de `preparar` que chegue atrasado.

| Código | Quando | Corpo |
|---|---|---|
| 200 | abortado (repetir é inofensivo) | `{"estado": "ABORTADO"}` |
| 409 | a reserva já foi confirmada aqui | `{"erro": "..."}` |

### POST /consorcio/reservas/{id}/cancelar

Sem corpo. Enviada pela coordenadora quando a reserva confirmada é cancelada
(pelo passageiro ou por causa de uma carona cancelada). O assento volta a ficar
livre e o motorista do trecho recebe um aviso. Repetir é inofensivo.

`200 {"estado": "CANCELADO"}`

### POST /consorcio/reservas/{id}/carona_cancelada

Enviada pela empresa dona da carona cancelada para a coordenadora de cada
reserva confirmada que usava essa carona. A coordenadora cancela a reserva
inteira, avisa o passageiro e manda `cancelar` às demais empresas.

```json
{"motivo": "o motorista cancelou a carona Feira de Santana -> Vitoria da Conquista em 10/12/2026 as 08:00"}
```

`200 {"ok": true}`, também quando a reserva já estava cancelada. A dona da
carona repete o aviso até receber o `cancelar` de volta.

### GET /consorcio/reservas/{id}/decisao

Respondida pela empresa que coordenou a reserva, quando uma dona de trecho
ficou com o assento segurado além do prazo.

| Código | Corpo |
|---|---|
| 200 | `{"decisao": "COMMIT"}`, `{"decisao": "ABORT"}` ou `{"decisao": "PENDENTE"}` (ainda trabalhando) |

Uma reserva que a coordenadora desconhece é respondida como `ABORT`.

---

## API para os clientes (`/api`)

Depois do login, enviar `Authorization: Bearer <token>`. O token fica só na
memória do servidor: se ele reiniciar, o cliente faz login de novo (`401`).

| Método | Recurso | Quem usa | Para quê |
|---|---|---|---|
| POST | `/api/login` | todos | entra (cadastra no primeiro acesso) |
| GET | `/api/carteira` | todos | endereço, saldo e reputação |
| POST | `/api/recarga` | todos | compra créditos da empresa |
| GET | `/api/reputacao/{endereco}` | todos | reputação de qualquer usuário |
| POST | `/api/blockchain/transacao` | todos | repassa uma transação assinada (concluir, ausência, avaliar, denunciar, transferir) |
| POST | `/api/caronas` | motorista | publica carona |
| GET | `/api/caronas` | motorista | lista as próprias caronas (sem as canceladas) |
| GET | `/api/caronas/{id}/reservas` | motorista | as reservas da carona, como estão na blockchain |
| POST | `/api/caronas/{id}/cancelar` | motorista | cancela a carona (com as desistências assinadas) |
| GET | `/api/itinerarios?origem=&destino=&data=` | passageiro | busca em todas as empresas |
| POST | `/api/reservas` | passageiro | reserva e paga um itinerário |
| GET | `/api/reservas` | passageiro | lista as próprias reservas (sem as canceladas) |
| POST | `/api/reservas/{id}/cancelar` | passageiro | cancela a reserva (com o cancelamento assinado) |
| GET | `/api/avisos` | todos | avisos de cancelamento recebidos |

### Transações assinadas

A chave privada do usuário nasce no cliente (de usuário + senha) e nunca sai de
lá. O endereço do usuário é a chave pública dele (64 caracteres hex). Toda
operação com dinheiro ou reputação é uma transação assinada pelo cliente:

```json
{"tipo": "cancelar", "dados": {"codigo": "4b0e..."}, "autor": "<endereco>",
 "unico": "<16 hex aleatorios>", "assinatura": "<128 hex>"}
```

A assinatura (Ed25519) cobre `tipo`, `dados`, `autor` e `unico`: mudou qualquer
coisa no caminho, ela não confere mais. O hash desses quatro campos identifica a
transação; mandar a mesma transação de novo não tem efeito (conta uma vez só).

As recusas da blockchain voltam como `409 {"erro": "a blockchain recusou: <motivo>"}`,
com o motivo da regra (por exemplo `saldo insuficiente`). Se nenhum nó
responder: `503`.

### POST /api/login

```json
{"usuario": "ana", "senha": "<sha256 de login:ana:senha>", "endereco": "8b69...",
 "documento": "123.456.789-00", "assinatura": "..."}
```

- `senha`: o cliente manda só um resumo da senha. Com a senha de verdade, o
  servidor poderia recriar a chave do usuário.
- `documento` e `assinatura` só são exigidos no primeiro acesso a esta empresa.
  `assinatura` é o texto `VaiJunto: cadastro de ana` assinado com a chave: prova
  que quem se cadastra tem a chave. A empresa registra na blockchain o hash do
  documento ligado ao endereço. Um documento só pode ter uma chave: quem já tem
  histórico não consegue recomeçar com outra conta.

| Código | Quando | Corpo |
|---|---|---|
| 200 | entrou | `{"token", "usuario", "empresa", "endereco"}` |
| 400 | falta campo, ou é o primeiro acesso e falta documento (ou ele já é de outra chave) | `{"erro": "...", "primeiro_acesso": true}` |
| 401 | senha errada, ou o endereço não é o deste usuário | `{"erro": "..."}` |

### GET /api/carteira

```json
{"endereco": "8b69...", "saldo": 110.0,
 "reputacao": {"endereco": "8b69...", "media": 4.5, "avaliacoes": 2, "ausencias": 0,
               "cancelamentos_tardios": 1, "denuncias": 0,
               "ocorrencias": [{"tipo": "avaliacao", "autor": "...", "reserva": "...",
                                "nota": 5, "texto": "pontual", "horario": 1796000000}]}}
```

Saldo em reais (1 crédito = R$ 0,01). `GET /api/reputacao/{endereco}` devolve
só o objeto `reputacao`.

### POST /api/recarga

`{"valor": 100}` (de R$ 0,01 a R$ 1000). A empresa emite os créditos na
blockchain para o usuário. `200 {"saldo": 210.0}`.

### POST /api/caronas

```json
{"rota": ["Salvador", "Feira de Santana"], "data": "10/12/2026",
 "horario": "08:00", "assentos": 3, "precos": [20.0]}
```

`201 {"id": "...", "empresa": "vaijunto"}`. `400` com o motivo se algo for
inválido (rota com menos de 2 cidades, data inexistente, preços que não batem
com os trechos). O pagamento de cada trecho vai para o endereço do motorista.

### GET /api/itinerarios

`200`:

```json
{
  "itinerarios": [
    {"trechos": [{"empresa": "vaijunto", "id_carona": "...", "posicao": 0,
                  "origem": "Salvador", "destino": "Feira de Santana",
                  "data": "10/12/2026", "horario": "08:00", "preco": 20.0, "livres": 3,
                  "endereco_motorista": "ad3f...",
                  "reputacao_motorista": {"media": 4.8, "avaliacoes": 12, "ausencias": 0,
                                          "cancelamentos_tardios": 0, "denuncias": 0}}],
     "preco_total": 20.0, "conexoes": 1}
  ],
  "empresas_fora_do_ar": []
}
```

Mais curtos primeiro, depois mais baratos. Uma empresa que não responde em 2,5 s
é deixada de fora e listada em `empresas_fora_do_ar`; a busca segue com as demais.

### POST /api/reservas

```json
{"trechos": [
  {"empresa": "vaijunto", "id_carona": "...", "posicao": 0},
  {"empresa": "empresab", "id_carona": "...", "posicao": 0}
 ],
 "pagamento": {"codigo": "<32 hex>", "transacao": {<transacao "travar">}}}
```

`pagamento.transacao` é a transação `travar` assinada pelo passageiro, com
`dados = {codigo, motoristas, valores, partida, trechos}`, em que `trechos` é a lista
`[{empresa, origem, destino}]` do itinerário: tira o valor do saldo dele e deixa preso
até o fim da viagem. O itinerário inteiro fica registrado na blockchain.

A coordenadora segura os assentos (fase 1 do 2PC), confere se o pagamento
assinado é para os motoristas certos, com os preços e o horário certos, e
manda para a blockchain. Só se o pagamento entrar num bloco a decisão é COMMIT.
Se a coordenadora cair (ou perder a resposta) depois de mandar o pagamento, ela
manda para a blockchain um `anular(codigo)` assinado pela empresa. Se o
pagamento entrar primeiro, o `anular` é recusado e a decisão é COMMIT; se o
`anular` entrar primeiro, o pagamento passa a ser recusado e a decisão é ABORT.

| Código | Quando | Corpo |
|---|---|---|
| 201 | assentos reservados e valor preso | `{"id", "passageiro", "trechos": [...], "preco_total", "codigo_pagamento", "situacao": "CONFIRMADA"}` |
| 409 | sem vaga, trecho disputado, pagamento que não confere, ou pagamento recusado (ex.: saldo insuficiente); nada foi reservado nem cobrado | `{"erro": "..."}` |
| 503 | alguma empresa do itinerário não respondeu; nada foi reservado | `{"erro": "..."}` |
| 400 | corpo inválido | `{"erro": "..."}` |
| 401 | sem login | `{"erro": "..."}` |

### GET /api/reservas

`200 {"reservas": [{"id", "passageiro", "trechos", "preco_total", "codigo_pagamento",
"situacao", "pagamento"}]}`. `pagamento` é como a reserva está na blockchain:
`TRAVADA` (valor preso), `PAGA` (viagem concluída) ou `CANCELADA`.

### POST /api/reservas/{id}/cancelar

`{"transacao": <"cancelar" com dados {codigo}, assinada pelo passageiro>}`

Primeiro a blockchain devolve o dinheiro, depois os assentos voltam a ficar
livres e cada motorista recebe um aviso. Com 24 h ou mais de antecedência,
volta tudo. Com menos, metade fica com os motoristas (na proporção de cada
trecho) e um cancelamento tardio entra na reputação do passageiro.

| Código | Quando | Corpo |
|---|---|---|
| 200 | cancelada | `{"mensagem": "..."}` |
| 409 | a reserva não é deste passageiro, já foi cancelada, a viagem já foi paga, ou a transação não é o cancelamento desta reserva | `{"erro": "..."}` |

### GET /api/caronas/{id}/reservas

```json
{"reservas": [{"id_reserva": "...", "codigo": "...", "passageiro": "...",
               "total": 9500, "partida": 1796900400, "situacao": "TRAVADA",
               "motoristas": [{"endereco": "...", "valor": 2000, "concluiu": false,
                               "empresa": "vaijunto", "origem": "Salvador",
                               "destino": "Feira de Santana"}]}]}
```

Valores em créditos. `404` se a carona não for deste motorista.

### POST /api/caronas/{id}/cancelar

`{"desistencias": [<"desistir" com dados {codigo}, assinada pelo motorista>, ...]}`, uma para cada reserva
`TRAVADA` da carona (veja a rota acima). Cada passageiro recebe tudo de volta.
Com menos de 24 h para a partida, um cancelamento tardio entra na reputação do
motorista. Depois, a carona some da busca e cada reserva que a usava é
cancelada inteira, com aviso ao passageiro e aos outros motoristas.

| Código | Quando | Corpo |
|---|---|---|
| 200 | cancelada | `{"mensagem": "..."}` |
| 409 | a carona não é deste motorista, falta a desistência de alguma reserva, ou tem reserva em andamento | `{"erro": "..."}` |

### POST /api/blockchain/transacao

`{"transacao": {...}}`. Para o que não mexe em assentos:

- `concluir {codigo}`: o motorista confirma que levou o passageiro. O valor sai da
  custódia quando todos os motoristas do itinerário concluem, para todos de uma vez.
  Depois que algum motorista concluiu, a reserva não pode mais ser cancelada.
- `registrar_ausencia {codigo}`: o passageiro não apareceu. Conta como
  concluído (o motorista recebe) e fica uma ausência na reputação do passageiro.
- `avaliar {codigo, avaliado, nota, comentario}`: depois da viagem paga, quem
  viajou junto dá uma nota de 1 a 5, uma vez por pessoa por viagem.
- `denunciar {codigo, acusado, texto}`: entre participantes da viagem.
- `transferir {para, valor}`: créditos entre usuários.

| Código | Quando | Corpo |
|---|---|---|
| 200 | entrou num bloco | `{"mensagem": "registrado na blockchain", "bloco": 812}` |
| 400 | transação ilegível, ou de uma função que tem rota própria | `{"erro": "..."}` |
| 403 | a transação não foi assinada pelo usuário logado | `{"erro": "..."}` |
| 409 | o contrato recusou (o motivo vem no erro) | `{"erro": "..."}` |

### GET /api/avisos

`200 {"avisos": ["um passageiro cancelou Salvador -> Feira de Santana em 10/12/2026 as 08:00. vagas livres: 3 de 3"]}`

---

## Códigos de retorno, em resumo

| Código | Significado |
|---|---|
| 200 | operação feita |
| 201 | carona publicada ou reserva confirmada |
| 400 | requisição mal formada |
| 401 | sem login ou senha errada |
| 403 | transação assinada por outra pessoa |
| 409 | conflito: sem vaga, trecho disputado, reserva já abortada/confirmada, recusa da blockchain |
| 503 | uma empresa necessária está fora do ar, ou nenhum nó da blockchain respondeu |

## Prazos

| Prazo | Valor padrão | Variável |
|---|---|---|
| Espera na fila de um trecho disputado, no dono do trecho | 2 s por pedido a uma empresa | `ESPERA_MAX` |
| Assento segurado sem decisão: depois disso, a empresa pergunta | 8 s | `PRAZO_RETENCAO` |
| Aviso a uma empresa (decisão ou cancelamento) | 2 s, repetido a cada 0,5 s até chegar | |
| Pergunta à coordenadora sobre a decisão | 2 s | |
| Resposta de uma empresa na busca | 2,5 s | |
| Espera por um bloco com a transação | 20 s | |

---

## API do nó da blockchain (porta 7001)

Cada empresa roda um nó (`python -m blockchain.no`). Qualquer um pode usar esta
API: as empresas, os clientes ou um auditor.

| Método | Recurso | Para quê |
|---|---|---|
| POST | `/transacoes` | entrega uma transação assinada |
| GET | `/transacoes/{hash}` | `incluida` (com o bloco), `pendente`, `recusada` (com o motivo) ou `desconhecida` |
| GET | `/pendentes` | transações que ainda não entraram em bloco |
| GET | `/blocos?desde=N` | até 200 blocos a partir do N |
| GET | `/estado` | altura, hash do último bloco e pendentes |
| GET | `/usuario/{endereco}` | documento (hash), saldo, reputação e reservas |
| GET | `/reserva/{codigo}` | a reserva (`TRAVADA`, `PAGA`, `CANCELADA`, `ANULADA` ou `INEXISTENTE`) |
| POST | `/consenso/pedido` | entre nós: fase 1 da votação de um bloco |
| POST | `/consenso/proposta` | entre nós: fase 2; quem aceita devolve a assinatura do hash |
| POST | `/consenso/fechado` | entre nós: bloco com a assinatura da maioria |

`POST /transacoes` responde `202 {"hash", "situacao": "pendente"}` ou
`409 {"erro": "<motivo>"}` se a transação já não passa nas regras (contando as
pendentes: um gasto duplo é recusado aqui). O nó repassa a transação aos outros.

Um bloco:

```json
{"altura": 12, "anterior": "<hash do bloco 11>", "horario": 1796900400,
 "proponente": "empresab", "transacoes": [...], "hash": "<sha256 do resto>",
 "assinaturas": {"vaijunto": "...", "empresab": "..."}}
```

Um nó só aceita um bloco que aponta para o último que ele tem, cujo hash bate com o
conteúdo, que tem a assinatura da maioria das empresas (2 de 3) e cujas transações
passam todas nas regras.
